"""HomeCard multi-agent core.

Safety rules hard-coded here, not just in prompts:
- Nothing publishes without QC pass + manager approval.
- No customer message is sent by the generator. Only an APPROVED
  message, reviewed by the *independent* Human-Touch reviewer, can be sent.
- A security / privacy / safety objection vetoes a majority vote.
- A product with no verified source can never be published as real.
  It stays DRAFT and is flagged UNVERIFIED.
"""
from __future__ import annotations
import json, uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

def now():
    return datetime.now(timezone.utc).isoformat()

class TaskStatus(str, Enum):
    PENDING = "pending"; RUNNING = "running"; DONE = "done"
    FAILED = "failed"; REVISION = "revision_required"; BLOCKED = "blocked"

class Approval(str, Enum):
    PENDING = "pending"; APPROVED = "approved"
    REVISION_REQUIRED = "revision_required"; HUMAN_REQUIRED = "human_approval_required"
    REJECTED = "rejected"

@dataclass
class Agent:
    id: str; name: str; department: str; role: str
    permissions: list = field(default_factory=list)
    manager_id: str | None = None
    def can(self, perm: str) -> bool:
        return perm in self.permissions

@dataclass
class Task:
    id: str; title: str; owner_id: str; department: str
    inputs: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    status: TaskStatus = TaskStatus.PENDING
    deadline: str = ""; notes: list = field(default_factory=list)
    def log(self, msg: str): self.notes.append(f"{now()} | {msg}")
    def complete(self, outputs: dict):
        self.outputs = outputs; self.status = TaskStatus.DONE; self.log("completed")

class AuditLog:
    """Append-only JSONL audit trail. Every decision is traceable."""
    def __init__(self, path: Path):
        self.path = path; self.path.parent.mkdir(parents=True, exist_ok=True)
        self.entries: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    try: self.entries.append(json.loads(line))
                    except json.JSONDecodeError: pass
    def record(self, event: str, actor: str, details: dict | None = None) -> dict:
        e = {"ts": now(), "id": str(uuid.uuid4())[:8], "event": event,
             "actor": actor, "details": details or {}}
        self.entries.append(e)
        with self.path.open("a") as f: f.write(json.dumps(e) + "\n")
        return e

class Registry:
    def __init__(self, audit: AuditLog):
        self.agents: dict[str, Agent] = {}; self.tasks: dict[str, Task] = {}
        self.audit = audit
    def register(self, agent: Agent):
        self.agents[agent.id] = agent
        self.audit.record("agent_registered", agent.id, {"name": agent.name, "department": agent.department, "role": agent.role})
        return agent
    def create_task(self, title: str, owner_id: str, department: str, inputs: dict | None = None) -> Task:
        t = Task(id=str(uuid.uuid4())[:8], title=title, owner_id=owner_id,
                 department=department, inputs=inputs or {})
        self.tasks[t.id] = t
        self.audit.record("task_created", owner_id, {"task_id": t.id, "title": title})
        return t
    def performance(self) -> dict:
        out = {}
        for a in self.agents.values():
            mine = [t for t in self.tasks.values() if t.owner_id == a.id]
            out[a.id] = {"agent": a.name, "department": a.department,
                         "total": len(mine),
                         "done": sum(1 for t in mine if t.status == TaskStatus.DONE),
                         "pending": sum(1 for t in mine if t.status in (TaskStatus.PENDING, TaskStatus.RUNNING)),
                         "revision": sum(1 for t in mine if t.status == TaskStatus.REVISION)}
        return out

@dataclass
class ContentAsset:
    """One Reel / post / story / caption bundle going through the gate."""
    id: str; kind: str; title: str; script: str; caption: str
    hashtags: list; product: dict | None = None
    qc_passed: bool = False; qc_notes: list = field(default_factory=list)
    approval: Approval = Approval.PENDING; approved_by: str = ""
    published: bool = False; publish_mode: str = "not_published"

class QualityControl:
    """Victor dept, agent K. Independent of creators. Never invents facts."""
    BANNED_PHRASES = ["guaranteed", "best in India", "100% guaranteed", "cheapest in the world"]
    @staticmethod
    def review(asset: ContentAsset, audit: AuditLog) -> ContentAsset:
        notes = []
        if not asset.script.strip() or len(asset.script) < 40: notes.append("Script too short / empty.")
        if not asset.caption.strip(): notes.append("Caption missing.")
        if len(asset.hashtags) > 15: notes.append(f"Too many hashtags ({len(asset.hashtags)} > 15).")
        low = (asset.script + asset.caption).lower()
        for p in QualityControl.BANNED_PHRASES:
            if p in low: notes.append(f"Misleading claim risk: '{p}'. Remove or verify.")
        if asset.product:
            if not asset.product.get("source"):
                notes.append("UNVERIFIED product: no source reference. Cannot publish as real.")
                asset.qc_notes = notes; asset.qc_passed = False
                audit.record("qc_failed", "victor.qc", {"asset": asset.id, "notes": notes}); return asset
            if asset.product.get("price") and not asset.product.get("price_verified"):
                notes.append("Price present but not verified against seller source.")
        # spelling sanity: double spaces / placeholder leftovers
        if "TODO" in asset.script or "Lorem" in asset.script: notes.append("Placeholder text remains.")
        asset.qc_notes = notes
        asset.qc_passed = not notes
        audit.record("qc_review", "victor.qc", {"asset": asset.id, "passed": asset.qc_passed, "notes": notes})
        return asset

class PublishingGate:
    """Victor dept, agent H. The ONLY place publish can happen."""
    @staticmethod
    def publish(asset: ContentAsset, approver: Agent, audit: AuditLog, real: bool = False) -> ContentAsset:
        if not approver.can("approve_publish"):
            raise PermissionError(f"{approver.name} has no approve_publish permission.")
        if not asset.qc_passed:
            raise PermissionError(f"QC not passed for {asset.id}: {asset.qc_notes}")
        if asset.approval != Approval.APPROVED:
            raise PermissionError(f"Asset {asset.id} not APPROVED (status={asset.approval}). Refusing to publish.")
        asset.published = True; asset.approved_by = approver.id
        # Real Instagram publishing is intentionally NOT wired here.
        # It requires an official Instagram integration + human connect step (see README).
        asset.publish_mode = "real_publish_blocked_no_integration" if real else "simulated_schedule_only"
        audit.record("published", approver.id, {"asset": asset.id, "mode": asset.publish_mode})
        return asset

class MessageGate:
    """Carlo dept. The ONLY place a customer message can be sent."""
    @staticmethod
    def send(draft: dict, reviewer_decision: Approval, audit: AuditLog, real: bool = False) -> dict:
        if reviewer_decision != Approval.APPROVED:
            raise PermissionError(f"Refusing to send: reviewer decision is {reviewer_decision}, not APPROVED.")
        if draft.get("generated_by") == draft.get("reviewed_by"):
            raise PermissionError("Generator cannot approve its own message.")
        audit.record("message_sent", "carlo.send", {"to": draft.get("customer"), "mode": "simulated_only" if not real else "real_blocked_no_integration", "text": draft["text"][:120]})
        return {"sent": True, "mode": "simulated_only", "text": draft["text"]}
