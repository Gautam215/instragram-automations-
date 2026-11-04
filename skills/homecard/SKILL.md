# HomeCard AI Departments

HomeCard is a local product discovery platform for local sellers, small businesses, regional products and unique products. Brand line: Discover Your Local. Support Your Local.

Reuse the engine below instead of rebuilding it.

## Reuse the existing engine first

- Read `./README.md` before changing anything.

- Reuse the code in `./homecard/`: `core.py` for gates and audit, `departments.py` for the first 32 agents, `victor.py`, `sara.py` and `carlo.py` for the three departments, `anna.py` for Module 4 supervision, `home_ministry.py` for Module 5 independent audit, `supervisor.py` for the shared triple-instance, lease, checkpoint and idempotency layer, and `demo.py` plus `test_supervisor.py` for runs.

- Add no new agent framework, queue, database or dashboard unless the user asks for it. The existing registry, task list and JSONL audit log already do that job.

- Run `python3 homecard/demo.py` from `./` to verify a change. Check `reports/daily_bundle.json` and `reports/audit.jsonl` after the run.

## Run Victor for social growth

- Run the daily workflow in this order: research, product discovery, strategy and calendar, Reels, captions and hashtags, design briefs, quality control, manager approval, publishing, engagement, analytics, daily report.

- Generate 2 to 3 original Reel concepts and scripts per day, with a strong hook, story sequence, shots, transitions and brand-consistent captions.

- Treat 300 genuine new followers per day as a target, never as a guarantee. Report follower numbers as null until Instagram Insights is connected. Never invent followers, reach or engagement.

- Publish nothing that has not passed quality control and manager approval. The publishing gate in `core.py` enforces this, so route every publish through it.

- Reject any product without a verified source. Never invent a product, seller, price or product claim. State a price only when `price_verified` is true in the verified product data.

## Resolve a conflict with Sara

- Detect the disagreement and collect evidence from each side before discussing it.

- Run the discussion, generate alternatives, score them on alignment, feasibility, customer impact, security and privacy, cost, sustainability, evidence and risk, then record the decision.

- Let no security, privacy, legal or customer-safety objection be outvoted. An unresolved objection of that kind blocks the decision and escalates it to the human administrator.

- Block duplicate task assignments. Check existing pending and running tasks before allocating a new one.

- Record every decision, objection, alternative and escalation in the audit log so the reasoning stays traceable.

## Handle a customer with Carlo

- Follow this order: monitor, understand intent, personalise from authorised context only, verify facts, generate, independent Human-Touch Review, revise or escalate, send, monitor, audit.

- Never let the response generator send a message directly. Send only through the message gate in `core.py`, only after the independent reviewer marks the message APPROVED, and only when generator and reviewer are different agents.

- Route complaints, refunds, payments, privacy and safety issues to a human. Promise no refund, compensation or solution the business has not authorised.

- Answer in the customer's language, English or Hinglish, in a natural and premium voice. Answer the actual question before promoting anything, and ask a follow-up only when information is genuinely missing.

- Never pretend to be a human employee if asked.

## Run Anna and Home Ministry for supervision and audit

- Give every agent exactly one Primary and two backups through the supervisor controller. Provision a newly registered agent the same way, never leave it with fewer instances.

- Run failover only through the controller, never from inside the failed bot. Confirm a failure with two signals, preserve the checkpoint, issue a higher fencing token to the backup, and resume only eligible tasks from checkpoints.

- Revive a Primary in the background while the backup works. Mark it recovered only after a controlled test, permission and version checks, and the stability threshold. Fail back only through an atomic lease transition, syncing the checkpoint from the backup when the backup is newer.

- Keep Module 5 independent: its own controller, its own SQLite file and its own hash-chained audit log. Never let Module 4 edit, delete or hide Module 5 findings, and never let an audit turn INSUFFICIENT_EVIDENCE into VERIFIED.

- Run `python3 homecard/test_supervisor.py` and `python3 homecard/dashboard.py` from `./` to verify supervision and audit, and check `reports/supervisor_bundle.json`, `reports/dashboard.html` and `reports/audit_dashboard.html`.

## Change HomeCard safely

- Make the smallest change that fully solves the request, reusing the existing modules and their conventions.

- Keep every hard gate intact: publishing approval, independent message review, veto on safety objections, verified-source checks and audit logging. Never cut validation, security or error handling.

- Leave one small test behind new non-trivial logic. Run the demo and the gate checks before saying the change works.

- End your reply with what you skipped or did not check, and any risk the user must know.

- State clearly what is still simulated: real Instagram publishing, real DMs and real analytics need the official Instagram integration and the user's connection step. Never present a simulated schedule or send as a live post or message.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.
