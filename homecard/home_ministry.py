"""Module 5 — Home Ministry, Supreme AI Auditor & Independent Governance.

12 bots, each with Primary + Backup1 + Backup2 on an INDEPENDENT controller
with INDEPENDENT SQLite storage and a hash-chained audit log. Module 5
never relies on Module 4's self-reported status: it collects its own
evidence (instance state, task DB rows, checkpoints) and cross-checks it.

Classifications: VERIFIED, WARNING, REVISION_REQUIRED, FAILED, CRITICAL,
INSUFFICIENT_EVIDENCE, RECOVERY_IN_PROGRESS, RECOVERY_VERIFIED.
INSUFFICIENT_EVIDENCE is never converted to VERIFIED.
"""
from .core import Agent, Registry

MINISTRY_BOTS = [
    ("ministry.director", "Home Ministry — Supreme Audit Director", "Manage audit workforce, schedule audits, review high-risk findings, escalate with evidence. No unrestricted production modification."),
    ("ministry.workforce", "Independent Workforce Audit Bot", "Identity, role, status, history, permissions, primary+backup registration, out-of-role operation"),
    ("ministry.module4", "Module 4 Independent Audit Bot", "Audit Anna itself: monitoring, detection, failover choice, revival, failback, duplicates, checkpoints, reporting accuracy"),
    ("ministry.task", "Independent Task Verification Bot", "Assignments vs outputs, timestamps, IDs, checkpoints, external confirmations, false/missing/duplicate tasks"),
    ("ministry.quality", "Quality and Accuracy Audit Bot", "Output quality, factual accuracy, whether QC bots actually catch mistakes, repeated failures"),
    ("ministry.security", "Security and Compliance Audit Bot", "Auth, role permissions, data boundaries, API use, approvals, permission escalation"),
    ("ministry.conflict", "Decision and Conflict Audit Bot", "Sara conflict audits: evidence, fairness, alternatives, consensus quality, independent review, veto handling"),
    ("ministry.accountability", "Supervisor Accountability Bot", "Anna's own score: missed failures, false health approvals, wrong failover, delayed recovery, unsafe failback, unreported incidents"),
    ("ministry.cross", "Cross-Verification Bot", "Compare Module 4 reports vs independent evidence vs actual health vs task history; find conflicts and missing records"),
    ("ministry.risk", "Predictive Risk Detection Bot", "Recurring patterns, reliability, repeated API/infra problems. Predictions are labelled predictions, not confirmed failures."),
    ("ministry.memory", "Audit Memory and Knowledge Bot", "Historical findings, repeated incidents, corrective actions, rule versions, evidence refs; no silent edits"),
    ("ministry.escalation", "Human Escalation and Governance Bot", "Critical findings to human admin with evidence/severity/risk/action; track human decisions; never present AI advice as human approval"),
]

def register_ministry(reg: Registry):
    for id_, name, role in MINISTRY_BOTS:
        perms = ["audit", "report", "escalate"] if id_ == "ministry.director" else ["audit", "read"]
        reg.register(Agent(id=id_, name=name, department="ministry", role=role, permissions=perms, manager_id="ministry.director"))
    return reg

def audit_agent(controller, agent_id: str, module4_report: dict | None = None) -> dict:
    """12-step audit workflow, condensed to its evidence checks.
    Step 1-2: identify + select. 3: independent evidence (controller state,
    not Module 4's words). 4-6: role/instance/execution. 7: failover.
    8: security/quality. 9: cross-verify. 10-12: classify, report, follow up."""
    insts = controller.instances_of(agent_id)
    if not insts:
        return {"agent": agent_id, "classification": "INSUFFICIENT_EVIDENCE", "severity": "high",
                "reason": "No instances registered for this agent. Cannot verify."}
    kinds = {i.kind for i in insts}
    if kinds != {"primary", "backup1", "backup2"}:
        return {"agent": agent_id, "classification": "FAILED", "severity": "high",
                "reason": f"Triple-instance incomplete: registered kinds are {sorted(kinds)}"}
    failed = [i.id for i in insts if i.status in ("failed", "critical_failure")]
    perm_bad = controller.check_backup_permissions(agent_id)
    # Step 9: cross-verification against Module 4's report, when supplied
    mismatch = None
    if module4_report is not None:
        claimed_healthy = module4_report.get("healthy_primary", 0)
        actual_healthy = sum(1 for i in controller.instances.values() if i.kind == "primary" and i.status in ("active", "healthy"))
        if claimed_healthy != actual_healthy:
            mismatch = f"Module 4 claims {claimed_healthy} healthy primaries, independent evidence shows {actual_healthy}"
    if perm_bad:
        return {"agent": agent_id, "classification": "CRITICAL", "severity": "critical", "reason": f"Permission mismatch on {perm_bad}", "failed": failed, "mismatch": mismatch}
    if mismatch:
        return {"agent": agent_id, "classification": "FAILED", "severity": "high", "reason": "Module 4 report conflicts with independent evidence", "mismatch": mismatch, "failed": failed}
    if failed:
        return {"agent": agent_id, "classification": "RECOVERY_IN_PROGRESS" if any(i.status == "recovering" for i in insts) else "WARNING",
                "severity": "medium", "reason": f"Instances failed: {failed}", "failed": failed}
    return {"agent": agent_id, "classification": "VERIFIED", "severity": "none",
            "reason": "All 3 instances registered, permissions match primary, no failures in independent evidence."}

def audit_all(controller, module4_report: dict | None = None) -> dict:
    results = {aid: audit_agent(controller, aid, module4_report) for aid in list(controller.agents)}
    by_class: dict[str, int] = {}
    for r in results.values(): by_class[r["classification"]] = by_class.get(r["classification"], 0) + 1
    total = len(results) or 1
    return {"results": results, "by_classification": by_class,
            "coverage_pct": round(100 * len(results) / total, 1),
            "module4_score_note": "Module 4 does not set its own score; this audit is the independent score."}
