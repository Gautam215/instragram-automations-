"""Module 4 — Anna, Central AI Operational Supervisor.

11 bots, each with Primary + Backup1 + Backup2 via the shared controller.
Anna is the operational supervisor, NOT the independent auditor — that is
Module 5, which Anna must never interfere with (see controller.forbidden).
"""
from .core import Agent, Registry

ANNA_BOTS = [
    ("anna.manager", "Anna — Central Operational Supervisor Manager", "Direct Module 4, review critical incidents, approve permitted recovery, escalate high-impact failures"),
    ("anna.monitor", "Workforce Monitoring Bot", "Full agent/instance registry, all states, auto-detect new agents and provision their backups"),
    ("anna.verify", "Task Execution Verification Bot", "Verify tasks by IDs, timestamps, checkpoints, outputs and logs; detect false completion"),
    ("anna.quality", "Quality Inspection Bot", "Output accuracy/completeness, role compliance, misleading or policy-violating output"),
    ("anna.workflow", "Workflow Monitoring Bot", "Dependencies, skipped stages, blocked queues, deadlocks, duplicate work, delays"),
    ("anna.health", "Agent Health Monitoring Bot", "Heartbeats, process/container health, DB/API connectivity, CPU/memory/timeouts, all 3 instances"),
    ("anna.security", "Security and Permission Monitoring Bot", "Identity, role access, sensitive data, backups never broader than primary"),
    ("anna.recovery", "Error Detection and Recovery Bot", "Diagnose, start approved self-healing, restart safely, coordinate failover/failback"),
    ("anna.perf", "Agent Performance Evaluation Bot", "Evidence-based scoring: accuracy .30, completion .25, quality .20, reliability .15, compliance .10"),
    ("anna.alert", "Alert and Escalation Bot", "Alerts for failures/recovery, manager + human admin for critical, deduplicated, ack history"),
    ("anna.report", "Operational Reporting Bot", "Daily/weekly/monthly: health, availability, failover, revival, recovery rate, tasks, security, incidents"),
]

def register_anna(reg: Registry):
    for id_, name, role in ANNA_BOTS:
        perms = ["supervise", "failover", "report"] if id_ == "anna.manager" else ["read", "supervise"]
        reg.register(Agent(id=id_, name=name, department="anna", role=role, permissions=perms, manager_id="anna.manager"))
    return reg

def operational_report(controller, period: str = "daily") -> dict:
    """Read-only report from actual controller state — never invented numbers."""
    d = controller.dashboard()
    total_tasks = sum(d["tasks"].values())
    done = d["tasks"].get("done", 0)
    return {"department": "Anna — Module 4", "period": period, "dashboard": d,
            "task_completion_from_db": round(done / total_tasks, 3) if total_tasks else None,
            "note": "Completion counts only tasks with evidence in the durable queue; a bot saying 'done' is not counted."}

def interfere_with_module5(controller):
    """Proves the boundary: Anna attempting a Module 5 action is refused."""
    controller.enforce_allowed("modify_module5_findings")
