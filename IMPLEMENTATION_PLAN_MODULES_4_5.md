# Implementation plan — Module 4 Anna, Module 5 Home Ministry

## What exists already (inspected 2026-11-04)

- Python stdlib only, no external dependencies, no database, no containers, no real processes.
- `homecard/core.py`: in-memory `Registry` (agents, tasks), append-only JSONL `AuditLog`, publishing gate, message gate.
- `homecard/departments.py`: 32 agents — Victor 11, Sara 10, Carlo 11.
- `homecard/demo.py`: simulated daily workflow, conflict, customer messages. Real Instagram publishing, DMs and analytics are deliberately simulated only.

## Ponytail decision (smallest complete change)

- Do not rewrite Modules 1-3, do not add a web framework, a message broker, or containers.
- Reuse `Registry` and `AuditLog`. Add one shared supervisor layer (`supervisor.py`, stdlib SQLite for durable state) and two thin department modules (`anna.py`, `home_ministry.py`) that register their bots into the same registry.
- A dashboard is a generated HTML/JSON report from actual runtime state, not a live web app.

## Phases

1. Shared core (`supervisor.py`): triple instances for every agent, heartbeat + multi-signal failure confirmation, exclusive leases with fencing tokens, SQLite task queue with checkpoints, idempotency for external actions, dead-letter queue, retry limits with backoff, alerts with deduplication, performance scoring, tamper-evident audit log for Module 5.
2. Module 4 Anna: 11 supervisor bots, failover sequence, background self-revival, safe failback, forbidden-action enforcement, operational reports, dashboard data.
3. Module 5 Home Ministry: 12 audit bots on a *separate* controller and *separate* SQLite/audit storage, independent of Module 4, 12-step audit workflow, cross-verification against Module 4 reports, classifications (never INSUFFICIENT_EVIDENCE -> VERIFIED).
4. Tests (`test_supervisor.py`): failure injection covering Module 4's 18 tests and Module 5's 20 tests (mapped, see test file header). Each result records expected, actual, task loss, duplicate execution, data integrity, final status.
5. Reports: `reports/supervisor_bundle.json`, `reports/dashboard.html`, `reports/audit_dashboard.html`, `reports/test_supervisor.json`.

## What this implementation is, honestly

- Implemented and tested in code: instance registry, failover, revival, failback, lease/fencing, checkpoint recovery, idempotency, DLQ, independent Module 5 storage and controller, cross-verification, dashboards from real test state.
- Simulated, not real infrastructure: agent "processes" are in-process instance objects, not OS processes or containers. Heartbeats are calls in the test/demo, not network heartbeats from separate machines.
- Still pending (needs infrastructure decisions, not code alone): real process/container supervision (systemd/Docker/Kubernetes), real Instagram API with provider confirmations, a live dashboard server, real alert delivery (email/SMS), and a human-admin approval UI. Those are listed in README, not claimed as done.

## Acceptance mapping

- Every bot exactly 1 Primary + 2 backups: enforced by `provision_instances()` for all 55 agents (32 old + 11 Anna + 12 Home Ministry = 165 instances).
- No task silently dropped: failed tasks stay queued or go to DLQ, never marked done without evidence.
- Module 4 cannot edit Module 5: separate controller, separate DB, separate audit log, and a forbidden-action check that raises on interference attempts.
- Human remains ultimate authority: CRITICAL_FAILURE and unresolved incidents escalate, they are not auto-resolved.
