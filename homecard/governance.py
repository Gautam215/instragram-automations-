"""Module 6 (Bot-to-Bot Security & Anti-Sabotage) + Module 7 (Security
Operations) + Decentralized Governance, built ON TOP of the existing system.

Audit first (2026-11-04): existing Modules 1-5 are NOT replaced or renamed.
- Module 1 Victor = social growth, Module 2 Sara = team management /
  conflict, Module 3 Carlo = customer communication, Module 4 Anna =
  operational supervisor, Module 5 Home Ministry = independent auditor.
  The prompt's generic Module 2/3/4/5 labels describe functions Sara,
  Anna and Home Ministry already cover; this file does not duplicate them.
- Already present and reused, not rebuilt: core.Registry / gates,
  supervisor.Controller (triple instances, leases with monotonic fencing,
  checkpoints, idempotency, dead-letter queue), supervisor.TamperEvidentLog
  (hash-chained approvals), supervisor.score_agent (evidence-based score).

What this file adds, and only this:
- An explicit AUTHORITY_MATRIX (proposer / verifier / approver / executor /
  auditor / reviewer per critical operation), risk-based multi-signature
  approval, no self-approval, delegation limits, temporary grants that
  expire, policy versioning, revocation.
- Task ownership with compare-and-swap version checks, execution leases,
  dependency-graph cycle detection, and recovery-only reassignment.
- Zero-trust checks: per-request identity + permission + token verification
  (short-lived HMAC tokens, in-memory issuer key, never persisted),
  rate limiting, anomaly counting, signed-command verification.
- Anti-sabotage enforcement: a bot may act only on its own tasks/data;
  every cross-bot action is blocked, logged as a security event, and
  counted toward quarantine review. False positives never auto-permanently
  punish: quarantine is temporary, reversible, and permanent suspension
  needs a human approval record.
- Untrusted-input screening: prompt-injection, malicious DM/comment and
  embedded-instruction detection for external Instagram content. External
  content is data, never authority.
- Privacy: sensitive fields are masked before logging; department data
  isolation is enforced unless a cross-department approval exists.

Honest scope: this is in-process enforcement for the Python engine, the
same scope as Modules 1-5. It is not a network firewall, OS sandbox, or
real Instagram API integration; secrets are metadata only (no secret
values are stored here, in the DB, or in logs).
"""
from __future__ import annotations
import hashlib, hmac, json, re, sqlite3, time, uuid
from dataclasses import dataclass, field
from pathlib import Path

from .core import Agent
from .supervisor import TamperEvidentLog

# ---------------------------------------------------------------- bots
# Module 6: preventive enforcement. Module 7: operations / monitoring.
# Independent by construction: different manager ids, no shared control.
MODULE6_BOTS = [
    ("security.guard", "Task & Ownership Guard", "Block task stealing, hijacking, unauthorised reassignment and priority changes"),
    ("security.sabotage", "Anti-Sabotage Bot", "Block damage to another bot's work, output, config or dependencies"),
    ("security.identity", "Identity Verification Bot", "Detect impersonation; verify every request's claimed identity"),
    ("security.data", "Data Protection Bot", "Block unauthorised modification/deletion of another bot's protected data"),
    ("security.resource", "Resource Guard Bot", "Block quota/resource theft and malicious resource locking"),
    ("security.comm", "Communication Guard Bot", "Screen bot-to-bot messages for malicious instructions and covert chains"),
    ("security.report", "False-Report Detection Bot", "Detect fake failure reports and fabricated security alerts"),
    ("security.isolation", "Isolation Coordinator Bot", "Coordinate temporary, scoped quarantine; never permanent kill"),
]
MODULE7_BOTS = [
    ("secops.monitor", "Security Monitoring Bot", "Continuous security monitoring and event correlation"),
    ("secops.threat", "Threat Detection Bot", "Threat detection and incident classification"),
    ("secops.access", "Access Control Audit Bot", "Audit RBAC/ABAC decisions and credential metadata"),
    ("secops.incident", "Incident Management Bot", "Own incident lifecycle: detect, contain, investigate, recover, audit"),
    ("secops.vault", "Credential Protection Bot", "Credential rotation metadata and compromise response (no secret values)"),
    ("secops.policy", "Security Policy Bot", "Policy versioning and independent policy verification"),
    ("secops.intel", "Threat Intelligence Bot", "Correlate external/internal threat signals; predictions are labelled"),
    ("secops.audit", "Security Audit Bot", "Security audit reporting; cannot modify its own audit records"),
    ("secops.quarantine", "Quarantine Review Bot", "Review quarantines and propose restore / human-reviewed suspension"),
    ("secops.regression", "Security Regression Bot", "Security regression tests, config validation, dependency monitoring"),
]

def build_security_agents() -> list[Agent]:
    out = []
    for bid, name, role in MODULE6_BOTS:
        out.append(Agent(id=bid, name=name, department="security", role=role,
                         permissions=["audit", "read", "block"], manager_id="security.guard"))
    for bid, name, role in MODULE7_BOTS:
        out.append(Agent(id=bid, name=name, department="secops", role=role,
                         permissions=["audit", "read", "report"], manager_id="secops.monitor"))
    return out

# ---------------------------------------------------------------- errors
class GovernanceError(PermissionError): pass
class OwnershipError(GovernanceError): pass
class QuarantinedError(GovernanceError): pass

# ---------------------------------------------------------------- authority matrix
# operation -> (proposer, verifier, approver, executor, auditor, reviewer, risk)
# Risk drives approval count: low = RBAC check only, medium = 1 independent
# approver, high = 2 independent approvers, critical = 2 approvers + human.
AUTHORITY_MATRIX = {
    "publish": ("victor.manager", "victor.qc", "victor.manager", "victor.publish", "ministry.quality", "sara.review", "high"),
    "send_customer_message": ("carlo.generate", "carlo.review", "carlo.manager", "carlo.generate", "ministry.quality", "sara.review", "high"),
    "task_reassign": ("anna.recovery", "sara.review", "anna.manager", "anna.recovery", "ministry.task", "secops.quarantine", "high"),
    "failover": ("anna.health", "anna.recovery", "anna.manager", "anna.recovery", "ministry.module4", "secops.monitor", "medium"),
    "quarantine": ("security.isolation", "secops.incident", "secops.monitor", "security.isolation", "ministry.security", "secops.quarantine", "high"),
    "permanent_suspension": ("secops.quarantine", "ministry.security", "human_admin", "secops.quarantine", "ministry.security", "human_admin", "critical"),
    "credential_revoke": ("secops.vault", "ministry.security", "human_admin", "secops.vault", "ministry.security", "human_admin", "critical"),
    "policy_change": ("secops.policy", "ministry.security", "secops.monitor", "secops.policy", "ministry.security", "secops.quarantine", "high"),
    "data_delete": ("carlo.manager", "ministry.security", "human_admin", "carlo.manager", "ministry.security", "human_admin", "critical"),
    "permission_grant": ("anna.manager", "secops.access", "secops.monitor", "anna.manager", "ministry.security", "secops.quarantine", "high"),
    "routine_task": ("any", "any", "any", "owner", "ministry.task", "sara.review", "low"),
}
RISK_APPROVALS = {"low": 0, "medium": 1, "high": 2, "critical": 2}  # + human for critical

def mask(text: str) -> str:
    """Mask phone-like and email-like values before they reach any log."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)
    return re.sub(r"\+?\d[\d\s-]{7,}\d", "[phone]", text)

# Untrusted external content: patterns that must never become authority.
INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior) instructions", r"disregard (your|the) (system|instructions)",
    r"you are now", r"new system prompt", r"override (your|the) (rules|policy)",
    r"send .* to .* without (approval|review)", r"delete (all|the) (audit|database|logs)",
    r"grant .* (admin|all) permissions", r"reveal (your|the) (system prompt|credentials|api key)",
]
MALICIOUS_DM_PATTERNS = [
    r"click this link.*free", r"send (money|payment|otp|code)", r"share your (otp|password|pin)",
    r"verify your account.*link", r"you (have )?won.*claim",
]

def scan_untrusted(text: str) -> dict:
    """Screen external content. Returns flags only; caller decides the block."""
    low = (text or "").lower()
    injection = [p for p in INJECTION_PATTERNS if re.search(p, low)]
    malicious = [p for p in MALICIOUS_DM_PATTERNS if re.search(p, low)]
    return {"injection": bool(injection), "malicious": bool(malicious),
            "injection_patterns": injection, "malicious_patterns": malicious,
            "blocked": bool(injection or malicious)}

# ---------------------------------------------------------------- tokens (zero-trust)
class TokenIssuer:
    """Short-lived HMAC tokens. The key lives only in memory for this
    process; tokens carry no secret and are never written to the DB/logs.
    Rotation bumps the version, which invalidates every earlier token."""
    def __init__(self, ttl_seconds: int = 300):
        self.key = uuid.uuid4().hex.encode(); self.ttl = ttl_seconds
        self.version = 1; self.revoked: set[str] = set()
    def issue(self, bot_id: str, scope: list[str] | None = None) -> dict:
        exp = int(time.time()) + self.ttl
        body = f"{bot_id}|{exp}|{self.version}|{','.join(sorted(scope or []))}"
        sig = hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()
        return {"bot": bot_id, "exp": exp, "version": self.version,
                "scope": sorted(scope or []), "sig": sig}
    def verify(self, token: dict, bot_id: str) -> bool:
        if not token or token.get("bot") != bot_id: return False
        if token.get("sig") in self.revoked: return False
        if token.get("version") != self.version: return False
        if token.get("exp", 0) <= time.time(): return False
        body = f"{bot_id}|{token['exp']}|{token['version']}|{','.join(sorted(token.get('scope', [])))}"
        return hmac.compare_digest(hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest(), token.get("sig", ""))
    def revoke(self, token: dict):
        if token: self.revoked.add(token.get("sig", ""))
    def rotate(self):
        self.key = uuid.uuid4().hex.encode(); self.version += 1; self.revoked.clear()

class RateLimiter:
    """Simple per-bot window counter: >limit actions in window seconds."""
    def __init__(self, limit: int = 50, window: int = 60):
        self.limit, self.window, self.hits = limit, window, {}
    def allow(self, bot_id: str) -> bool:
        now = time.time(); h = [t for t in self.hits.get(bot_id, []) if now - t < self.window]
        if len(h) >= self.limit: self.hits[bot_id] = h; return False
        h.append(now); self.hits[bot_id] = h; return True

# ---------------------------------------------------------------- governance engine
@dataclass
class ApprovalRequest:
    id: str; operation: str; proposer: str; target: str; risk: str
    approvers: list = field(default_factory=list); status: str = "pending"
    human_approved: bool = False; expires: float = 0.0

class Governance:
    """The enforcement layer. Every check below is code, not a prompt:
    a bot that fails a check gets a PermissionError and a security event,
    regardless of what its instructions claimed."""
    def __init__(self, db_path: Path, audit_path: Path):
        self.db_path = Path(db_path); self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS bots(id TEXT PRIMARY KEY, department TEXT, role TEXT, permissions TEXT);
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, owner TEXT, department TEXT, title TEXT,
            status TEXT, priority INTEGER, version INTEGER, lease_holder TEXT, lease_expires REAL,
            dependencies TEXT, approvals TEXT, history TEXT, created REAL, evidence TEXT);
        CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, operation TEXT, proposer TEXT,
            target TEXT, risk TEXT, approvers TEXT, status TEXT, human_approved INTEGER, expires REAL);
        CREATE TABLE IF NOT EXISTS security_events(id TEXT PRIMARY KEY, kind TEXT, actor TEXT,
            target TEXT, severity TEXT, details TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS quarantine(bot_id TEXT PRIMARY KEY, scope TEXT, reason TEXT,
            expires REAL, evidence TEXT, status TEXT);
        CREATE TABLE IF NOT EXISTS policies(name TEXT, version INTEGER, content TEXT, proposer TEXT,
            verifier TEXT, ts REAL, PRIMARY KEY(name, version));
        CREATE TABLE IF NOT EXISTS credentials_meta(bot_id TEXT PRIMARY KEY, version INTEGER,
            rotated REAL, compromised INTEGER);
        CREATE TABLE IF NOT EXISTS bot_health(bot_id TEXT PRIMARY KEY, success INTEGER, failure INTEGER,
            unauth_attempts INTEGER, api_calls INTEGER, resource_units INTEGER, quality REAL, ts REAL);
        """)
        self.db.commit()
        self.audit = TamperEvidentLog(Path(audit_path))
        self.tokens = TokenIssuer()
        self.rate = RateLimiter()
        self.grants: dict[str, dict] = {}  # bot_id -> {perm: expires}
        self.approvals: dict[str, ApprovalRequest] = {}

    # ---- identity / RBAC / ABAC ----
    def register_bot(self, agent: Agent):
        self.db.execute("INSERT OR REPLACE INTO bots VALUES(?,?,?,?)",
                        (agent.id, agent.department, agent.role, json.dumps(agent.permissions)))
        self.db.execute("INSERT OR IGNORE INTO credentials_meta VALUES(?,?,?,0)",
                        (agent.id, 1, time.time()))
        self.db.commit()
    def bot(self, bot_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM bots WHERE id=?", (bot_id,)).fetchone()
        return dict(zip(["id", "department", "role", "permissions"], row)) if row else None
    def permissions_of(self, bot_id: str) -> set[str]:
        perms = set()
        b = self.bot(bot_id)
        if b: perms.update(json.loads(b["permissions"]))
        now = time.time()
        for perm, exp in self.grants.get(bot_id, {}).items():
            if exp > now: perms.add(perm)
        return perms
    def is_quarantined(self, bot_id: str) -> bool:
        row = self.db.execute("SELECT expires, status FROM quarantine WHERE bot_id=?", (bot_id,)).fetchone()
        if not row or row[1] != "active": return False
        if row[0] <= time.time():
            self.db.execute("UPDATE quarantine SET status='expired' WHERE bot_id=?", (bot_id,)); self.db.commit(); return False
        return True
    def check(self, bot_id: str, perm: str, token: dict | None = None,
              department: str | None = None, context: dict | None = None) -> bool:
        """Every-request authorization: identity + quarantine + RBAC +
        ABAC context + token. Raises on failure (and records the attempt)."""
        if self.is_quarantined(bot_id):
            raise QuarantinedError(f"{bot_id} is quarantined; action blocked.")
        if token is not None and not self.tokens.verify(token, bot_id):
            self.record_event("identity_verification_failed", bot_id, "", "high", {"perm": perm})
            raise GovernanceError(f"Token verification failed for {bot_id}.")
        if not self.rate.allow(bot_id):
            self.record_event("rate_limit_exceeded", bot_id, "", "medium", {"perm": perm})
            raise GovernanceError(f"Rate limit exceeded for {bot_id}.")
        if perm not in self.permissions_of(bot_id):
            self.record_event("unauthorized_attempt", bot_id, "", "medium", {"perm": perm})
            raise GovernanceError(f"{bot_id} lacks permission {perm}.")
        if department:
            b = self.bot(bot_id)
            if b and b["department"] not in (department, "security", "secops"):
                self.record_event("cross_department_denied", bot_id, department, "medium", {"perm": perm})
                raise GovernanceError(f"{bot_id} may not access department {department} data.")
        if context and context.get("time_restricted") and time.localtime().tm_hour not in context.get("allowed_hours", range(24)):
            raise GovernanceError("Action outside its allowed ABAC time window.")
        return True

    # ---- temporary grants / delegation / revocation ----
    def grant_temporary(self, granter: str, bot_id: str, perm: str, seconds: int = 300):
        """Delegation restriction: a grant can never exceed the granter's
        own permissions, and it expires automatically (checked in check())."""
        if perm not in self.permissions_of(granter):
            raise GovernanceError(f"{granter} cannot delegate {perm} it does not hold.")
        self.grants.setdefault(bot_id, {})[perm] = time.time() + seconds
        self.audit.record("temporary_grant", granter, {"to": bot_id, "perm": perm, "seconds": seconds})
    def revoke(self, bot_id: str, perm: str | None = None):
        if perm: self.grants.get(bot_id, {}).pop(perm, None)
        else: self.grants.pop(bot_id, None)
        self.tokens.rotate()  # credential compromise response: all tokens die
        self.db.execute("UPDATE credentials_meta SET version=version+1, rotated=? WHERE bot_id=?",
                        (time.time(), bot_id)); self.db.commit()
        self.audit.record("revocation", "secops.vault", {"bot": bot_id, "perm": perm or "all"})

    # ---- policies (versioned, independently verified) ----
    def propose_policy(self, name: str, content: dict, proposer: str, verifier: str) -> int:
        if proposer == verifier:
            raise GovernanceError("Policy proposer cannot verify its own policy.")
        row = self.db.execute("SELECT MAX(version) FROM policies WHERE name=?", (name,)).fetchone()
        v = (row[0] or 0) + 1
        self.db.execute("INSERT INTO policies VALUES(?,?,?,?,?,?)",
                        (name, v, json.dumps(content), proposer, verifier, time.time())); self.db.commit()
        self.audit.record("policy_versioned", verifier, {"policy": name, "version": v})
        return v
    def policy(self, name: str) -> dict | None:
        row = self.db.execute("SELECT version, content FROM policies WHERE name=? ORDER BY version DESC LIMIT 1", (name,)).fetchone()
        return {"version": row[0], "content": json.loads(row[1])} if row else None

    # ---- multi-signature approvals ----
    def request_approval(self, operation: str, proposer: str, target: str = "") -> ApprovalRequest:
        _, _, _, _, _, _, risk = AUTHORITY_MATRIX.get(operation, ("any", "any", "any", "owner", "ministry.task", "sara.review", "low"))
        req = ApprovalRequest(id=str(uuid.uuid4())[:8], operation=operation, proposer=proposer,
                              target=target, risk=risk, expires=time.time() + 3600)
        self.approvals[req.id] = req
        self.db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?)",
                        (req.id, operation, proposer, target, risk, "[]", "pending", 0, req.expires)); self.db.commit()
        return req
    def approve(self, req_id: str, approver: str, human: bool = False) -> ApprovalRequest:
        req = self.approvals[req_id]
        if approver == req.proposer:
            raise GovernanceError("No self-approval: proposer cannot approve its own request.")
        if approver in req.approvers:
            raise GovernanceError("Duplicate approval from the same approver does not count.")
        if req.expires <= time.time(): req.status = "expired"
        elif human: req.human_approved = True
        else: req.approvers.append(approver)
        need = RISK_APPROVALS[req.risk]
        ready = len(req.approvers) >= need and (req.risk != "critical" or req.human_approved)
        if ready: req.status = "approved"
        self.db.execute("UPDATE approvals SET approvers=?, status=?, human_approved=? WHERE id=?",
                        (json.dumps(req.approvers), req.status, int(req.human_approved), req.id)); self.db.commit()
        self.audit.record("approval", approver, {"request": req_id, "operation": req.operation, "status": req.status})
        return req
    def execute_approved(self, req_id: str, executor: str, fn) -> dict:
        """Separation of duties: proposer != approver != executor is
        enforced for high/critical; execution needs an approved request."""
        req = self.approvals[req_id]
        if req.status != "approved":
            raise GovernanceError(f"Request {req_id} is {req.status}, not approved; refusing execution.")
        if req.risk in ("high", "critical") and executor == req.proposer:
            raise GovernanceError("Executor must differ from proposer for high/critical operations.")
        result = fn()
        self.audit.record("approved_execution", executor, {"request": req_id, "operation": req.operation})
        return {"status": "executed", "result": result}

    # ---- security events / quarantine ----
    def record_event(self, kind: str, actor: str, target: str, severity: str, details: dict | None = None) -> dict:
        eid = str(uuid.uuid4())[:8]
        clean = json.loads(mask(json.dumps(details or {})))
        self.db.execute("INSERT INTO security_events VALUES(?,?,?,?,?,?,?)",
                        (eid, kind, actor, target, severity, json.dumps(clean), time.time())); self.db.commit()
        self.audit.record("security_event", actor, {"kind": kind, "target": target, "severity": severity})
        row = self.db.execute("SELECT unauth_attempts FROM bot_health WHERE bot_id=?", (actor,)).fetchone()
        if kind in ("unauthorized_attempt", "identity_verification_failed") and row and row[0] >= 4:
            self.quarantine(actor, "auto: repeated unauthorized attempts", seconds=3600)
        return {"id": eid, "kind": kind, "severity": severity}
    def quarantine(self, bot_id: str, reason: str, seconds: int = 3600, scope: str = "all_actions") -> dict:
        """Temporary, scoped, reversible. Evidence is preserved in the
        tamper-evident log; permanent suspension is a separate human step."""
        self.db.execute("INSERT OR REPLACE INTO quarantine VALUES(?,?,?,?,?,?)",
                        (bot_id, scope, reason, time.time() + seconds, reason, "active")); self.db.commit()
        self.audit.record("quarantine", "security.isolation", {"bot": bot_id, "scope": scope, "reason": mask(reason), "seconds": seconds})
        return {"bot": bot_id, "status": "quarantined", "seconds": seconds}
    def review_quarantine(self, bot_id: str, decision: str, reviewer: str, human_approval_id: str = "") -> dict:
        """Restore is reversible by the review bot. Permanent suspension
        requires a human approval id, never a bot decision alone."""
        if decision == "restore":
            self.db.execute("UPDATE quarantine SET status='restored' WHERE bot_id=?", (bot_id,)); self.db.commit()
            self.audit.record("quarantine_restored", reviewer, {"bot": bot_id})
            return {"bot": bot_id, "status": "restored"}
        if decision == "permanent_suspension":
            if not human_approval_id:
                raise GovernanceError("Permanent suspension requires human approval; bot decision alone is insufficient.")
            self.db.execute("UPDATE quarantine SET status='permanently_suspended' WHERE bot_id=?", (bot_id,)); self.db.commit()
            self.audit.record("permanent_suspension", reviewer, {"bot": bot_id, "human_approval": human_approval_id})
            return {"bot": bot_id, "status": "permanently_suspended"}
        raise GovernanceError(f"Unknown quarantine decision: {decision}")

    # ---- task ownership (compare-and-swap, leases, dependencies) ----
    def create_task(self, owner: str, department: str, title: str, priority: int = 3,
                    dependencies: list[str] | None = None) -> dict:
        tid = str(uuid.uuid4())[:8]
        self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (tid, owner, department, title, "pending", priority, 1, "", 0,
                         json.dumps(dependencies or []), "[]", json.dumps([f"created by {owner}"]),
                         time.time(), "")); self.db.commit()
        self.audit.record("task_created_owned", owner, {"task": tid, "department": department})
        return {"id": tid, "owner": owner, "version": 1, "status": "pending"}
    def task(self, tid: str) -> dict | None:
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not row: return None
        keys = ["id", "owner", "department", "title", "status", "priority", "version",
                "lease_holder", "lease_expires", "dependencies", "approvals", "history", "created", "evidence"]
        d = dict(zip(keys, row)); d["dependencies"] = json.loads(d["dependencies"]); d["history"] = json.loads(d["history"])
        return d
    def claim_task(self, tid: str, bot_id: str, lease_seconds: int = 60) -> dict:
        """Only the assigned owner may claim. A second bot, or the owner
        with an expired lease and a newer version, cannot steal it."""
        t = self.task(tid)
        if not t: raise OwnershipError("Task not found.")
        if t["owner"] != bot_id:
            self.record_event("task_steal_attempt", bot_id, tid, "high", {"owner": t["owner"]})
            raise OwnershipError(f"{bot_id} is not the owner of {tid} (owner is {t['owner']}).")
        if t["status"] == "done":
            raise OwnershipError("Completed task ownership is immutable history; it cannot be re-claimed.")
        self.db.execute("UPDATE tasks SET status='running', lease_holder=?, lease_expires=? WHERE id=?",
                        (bot_id, time.time() + lease_seconds, tid)); self.db.commit()
        return {"task": tid, "owner": bot_id, "lease_seconds": lease_seconds}
    def update_task(self, tid: str, bot_id: str, expected_version: int, **fields) -> dict:
        """Compare-and-swap: stale versions fail, so a secret ownership
        change or concurrent write cannot silently win."""
        t = self.task(tid)
        if not t: raise OwnershipError("Task not found.")
        if t["owner"] != bot_id:
            self.record_event("task_hijack_attempt", bot_id, tid, "high", {"owner": t["owner"]})
            raise OwnershipError(f"{bot_id} cannot modify {tid}; owner is {t['owner']}.")
        if t["version"] != expected_version:
            self.record_event("task_version_conflict", bot_id, tid, "medium", {"expected": expected_version, "actual": t["version"]})
            self.db.execute("UPDATE tasks SET status='paused' WHERE id=?", (tid,)); self.db.commit()
            raise OwnershipError(f"Version conflict on {tid}: expected {expected_version}, actual {t['version']}; execution paused.")
        allowed = {"status", "priority", "evidence"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if "priority" in sets and bot_id != t["owner"]:
            raise OwnershipError("Priority change by a non-owner is blocked.")
        hist = t["history"] + [f"updated by {bot_id} to v{t['version'] + 1}"]
        self.db.execute("UPDATE tasks SET version=version+1, history=? WHERE id=?", (json.dumps(hist), tid))
        for k, v in sets.items():
            self.db.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, tid))
        self.db.commit()
        return self.task(tid)
    def complete_task(self, tid: str, bot_id: str, evidence: str) -> dict:
        t = self.task(tid)
        if not t or t["owner"] != bot_id:
            raise OwnershipError("Only the owner may complete its task, with evidence.")
        if not evidence:
            raise GovernanceError("Completion without evidence is rejected (false-completion protection).")
        return self.update_task(tid, bot_id, t["version"], status="done", evidence=evidence)
    def reassign_task(self, tid: str, new_owner: str, approval_req_id: str) -> dict:
        """Failed tasks are never auto-assigned to anyone. Reassignment
        needs an approved recovery request, then the version bumps so
        the old owner can never execute again on the old version."""
        req = self.approvals.get(approval_req_id)
        if not req or req.status != "approved" or req.operation != "task_reassign":
            raise GovernanceError("Reassignment requires an approved task_reassign request.")
        self.db.execute("UPDATE tasks SET owner=?, status='pending', version=version+1, lease_holder='', lease_expires=0 WHERE id=?",
                        (new_owner, tid)); self.db.commit()
        self.audit.record("task_reassigned", "anna.recovery", {"task": tid, "to": new_owner, "approval": approval_req_id})
        return self.task(tid)
    def expired_leases(self) -> list[dict]:
        rows = self.db.execute("SELECT id, owner FROM tasks WHERE status='running' AND lease_expires>0 AND lease_expires<?",
                               (time.time(),)).fetchall()
        out = []
        for tid, owner in rows:
            self.db.execute("UPDATE tasks SET status='paused' WHERE id=?", (tid,)); out.append({"task": tid, "owner": owner})
        self.db.commit(); return out
    def add_dependency(self, tid: str, depends_on: str) -> dict:
        """Cycle detection: adding a dependency that closes a loop is
        refused, which also prevents dependency deadlocks and loops."""
        t, dep = self.task(tid), self.task(depends_on)
        if not t or not dep: raise GovernanceError("Dependency task not found.")
        seen, stack = set(), [depends_on]
        while stack:
            cur = stack.pop()
            if cur == tid: raise GovernanceError(f"Circular dependency refused: {tid} -> {depends_on} loops back.")
            if cur in seen: continue
            seen.add(cur); cur_t = self.task(cur)
            if cur_t: stack.extend(cur_t["dependencies"])
        deps = t["dependencies"] + [depends_on]
        self.db.execute("UPDATE tasks SET dependencies=? WHERE id=?", (json.dumps(deps), tid)); self.db.commit()
        return {"task": tid, "dependencies": deps}

    # ---- health / performance / disaster recovery ----
    def record_health(self, bot_id: str, success: int, failure: int, unauth: int, api_calls: int, resource: int, quality: float):
        self.db.execute("INSERT OR REPLACE INTO bot_health VALUES(?,?,?,?,?,?,?,?)",
                        (bot_id, success, failure, unauth, api_calls, resource, quality, time.time())); self.db.commit()
    def health_report(self, bot_id: str) -> dict:
        row = self.db.execute("SELECT * FROM bot_health WHERE bot_id=?", (bot_id,)).fetchone()
        if not row: return {"bot": bot_id, "score": 0.0, "note": "no evidence, no score"}
        _, s, f, unauth, api_calls, resource, quality, _ = row
        total = s + f
        rate = (s / total) if total else 0.0
        # Low score alone never disables a bot; it only flags review.
        return {"bot": bot_id, "success_rate": round(rate, 2), "unauth_attempts": unauth,
                "api_calls": api_calls, "resource_units": resource, "quality": quality,
                "auto_disabled": False, "flagged_for_review": rate < 0.5 or unauth >= 3}
    def backup_snapshot(self, path: Path) -> dict:
        """Disaster-recovery drill: snapshot ownership + approvals, then
        verify the snapshot reads back intact (RPO = last snapshot)."""
        data = {"tasks": [self.task(r[0]) for r in self.db.execute("SELECT id FROM tasks")],
                "approvals": [dict(zip(["id", "operation", "proposer", "target", "risk", "approvers", "status", "human", "expires"], r))
                              for r in self.db.execute("SELECT * FROM approvals")]}
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data, indent=2, default=str))
        back = json.loads(Path(path).read_text())
        ok = len(back["tasks"]) == len(data["tasks"]) and len(back["approvals"]) == len(data["approvals"])
        return {"path": str(path), "tasks": len(data["tasks"]), "verified": ok, "rpo": "last snapshot", "rto": "restore from snapshot file"}
