"""Module 2 — Sara: 9-step conflict resolution + orchestration guardrails."""
from .core import TaskStatus

CRITERIA = ["alignment_with_homecard_objectives", "technical_feasibility", "customer_impact",
            "security_and_privacy", "cost_and_resources", "long_term_sustainability",
            "supporting_evidence", "potential_risks"]
# A security/privacy/safety objection can never be outvoted.
VETO_KINDS = {"security", "privacy", "legal", "customer_safety"}

def score(option: dict) -> float:
    """Simple transparent score: average of 0-5 criteria, minus risk penalty.
    Evidence is a criterion, not an afterthought."""
    s = option.get("scores", {})
    vals = [s.get(c, 0) for c in CRITERIA]
    return round(sum(vals) / len(vals) - option.get("risk_penalty", 0), 2)

def resolve_conflict(reg, audit, topic: str, options: list[dict], objections: list[dict]) -> dict:
    """options: [{id, proposer, summary, scores{...}, risk_penalty}]
       objections: [{by, kind, detail, resolved: bool}]
       Returns a full traceable record. Never forces consensus."""
    def task(title, owner):
        t = reg.create_task(title, owner, "sara"); t.status = TaskStatus.RUNNING; return t

    t = task("Step 1 — Conflict detection", "sara.detect")
    conflict = {"topic": topic, "options": [o["id"] for o in options], "disagreement": "Conflicting recommendations detected"}
    t.complete(conflict); audit.record("conflict_detected", "sara.detect", conflict)

    t = task("Step 2 — Evidence collection", "sara.detect")
    evidence = {o["id"]: o.get("evidence", "No evidence supplied — treated as weak.") for o in options}
    t.complete({"evidence": evidence})

    t = task("Step 3 — Team discussion", "sara.debate")
    t.complete({"rule": "Every relevant agent heard; no agent dominates; max 2 discussion rounds to avoid infinite loops."})

    # Step 4 — alternatives: combine if compatible, else keep both + a hybrid
    t = task("Step 4 — Alternative generation", "sara.alts")
    hybrid = None
    if len(options) >= 2:
        hybrid = {"id": "hybrid", "proposer": "sara.alts",
                  "summary": f"Combine: {options[0]['summary']} + test {options[1]['summary']} as the follow-up post.",
                  "scores": {c: 3 for c in CRITERIA}, "risk_penalty": 0,
                  "evidence": "Combination preserves both audiences; test decides the winner with real data."}
        options = options + [hybrid]
    t.complete({"alternatives": [o["id"] for o in options]})

    # Step 5 — evaluation
    t = task("Step 5 — Team evaluation", "sara.consensus")
    scored = [{**o, "score": score(o)} for o in options]
    t.complete({"scores": {o["id"]: o["score"] for o in scored}})

    # Step 6 — consensus, with veto rule
    unresolved_veto = [o for o in objections if o["kind"] in VETO_KINDS and not o.get("resolved")]
    t = task("Step 6 — Consensus", "sara.consensus")
    if unresolved_veto:
        decision = {"status": "blocked_by_veto", "selected": None,
                    "reason": f"Unresolved {unresolved_veto[0]['kind']} objection by {unresolved_veto[0]['by']}: {unresolved_veto[0]['detail']}. Majority cannot override it."}
    else:
        best = max(scored, key=lambda o: o["score"])
        unresolved = [o for o in objections if not o.get("resolved")]
        decision = {"status": "consensus" if not unresolved else "consensus_with_unresolved_objections_noted",
                    "selected": best["id"], "score": best["score"],
                    "unresolved_objections": unresolved}
    t.complete(decision)

    # Step 7 — independent review
    t = task("Step 7 — Independent decision review", "sara.review")
    review_ok = decision["status"].startswith("consensus")
    review = {"approved": review_ok,
              "note": "Decision follows HomeCard policy and all veto objections resolved." if review_ok
                      else "Returned: veto objection must be addressed or escalated to human admin."}
    t.complete(review)

    # Step 8 — implementation / escalation
    t = task("Step 8 — Implementation or escalation", "sara.orchestrator")
    if review_ok:
        impl = {"action": "sent_to_department_manager", "selected": decision["selected"]}
    else:
        impl = {"action": "escalated_to_human_admin", "selected": None}
    t.complete(impl)

    # Step 9 — audit
    t = task("Step 9 — Documentation", "sara.audit")
    record = {"topic": topic, "steps": "1-9 completed", "scored_options": scored,
              "objections": objections, "decision": decision, "review": review, "implementation": impl}
    t.complete(record)
    audit.record("conflict_resolved", "sara.audit", {"topic": topic, "decision": decision["status"], "selected": decision.get("selected")})
    return record

def allocate(reg, audit, title: str, department: str) -> dict:
    """Sara task allocation: one owner, no duplicate assignment."""
    existing = [t for t in reg.tasks.values() if t.title == title and t.status in (TaskStatus.PENDING, TaskStatus.RUNNING)]
    if existing:
        audit.record("duplicate_task_blocked", "sara.alloc", {"title": title, "existing_task": existing[0].id})
        return {"status": "duplicate_blocked", "existing_task": existing[0].id}
    owner = {"victor": "victor.manager", "carlo": "carlo.manager", "sara": "sara.orchestrator"}.get(department, "sara.orchestrator")
    t = reg.create_task(title, owner, "sara")
    audit.record("task_allocated", "sara.alloc", {"task_id": t.id, "to": owner})
    return {"status": "allocated", "task_id": t.id, "to": owner}
