---
name: homecard
description: Run HomeCard with Victor (social growth), Sara (team management and conflict resolution), Carlo (customer communication), Anna (operational supervision) and Home Ministry (independent audit), using the Python engine in this repository. Use when the user asks about HomeCard, local products, social content, customer messages, failover, or auditing this codebase.
---

# HomeCard AI Departments

HomeCard is a local product discovery platform for local sellers, small businesses, regional products and unique products. Brand line: Discover Your Local. Support Your Local.

This is a Claude Code adapter for the HomeCard engine in this repository. It does not replace the engine. Read `README.md` and `AGENTS.md` in this repository first, then reuse the code below instead of rebuilding it.

## Installation and how to use it in Claude Code

- Clone this repository to your computer, or copy this whole project folder into your Claude Code project. No pip install is needed.
- This file already lives at `.claude/skills/homecard/SKILL.md`, so Claude Code discovers it as a skill in this project. If you copy the project elsewhere, keep that exact path.
- Open Claude Code in the repository root and ask for HomeCard work in plain words, for example: "Run the HomeCard demo", "Plan tomorrow's Reels with Victor", or "Audit the agents with Home Ministry".
- Claude Code will read this skill, then run the Python engine with commands like `python3 homecard/demo.py` and `python3 homecard/test_supervisor.py`. You do not need to run those commands yourself unless you want to check the output directly.
- If Claude Code does not pick the skill up on its own, mention it by name in your first message, for example: "Use the homecard skill and run the demo".
- This skill is project-only. It does not install itself into every project on your computer. To use it in another project, copy the `.claude/skills/homecard/` folder into that project too.

## Reuse the existing engine first

- Reuse `homecard/core.py` for gates and audit, `homecard/departments.py` for the first agents, `homecard/victor.py`, `homecard/sara.py` and `homecard/carlo.py` for the first three departments, `homecard/anna.py` for Module 4 supervision, `homecard/home_ministry.py` for Module 5 independent audit, and `homecard/supervisor.py` for triple instances, leases, checkpoints and idempotency.
- Add no new agent framework, queue, database or dashboard unless the user asks for it.
- Verify a change with `python3 homecard/demo.py`, then `python3 homecard/test_supervisor.py` and `python3 homecard/dashboard.py` from the repository root.

## Victor, Sara, Carlo, Anna, Home Ministry

- Victor: research, verified product discovery, strategy and calendar, 2 to 3 Reel concepts and scripts per day, captions and hashtags, design briefs, quality control, manager approval, publishing, engagement, analytics, daily report. 300 genuine followers per day is a target, never a guarantee. Report follower numbers as null until Instagram Insights is connected.
- Sara: collect evidence before discussing a disagreement, generate alternatives, score them, and never let a security, privacy, legal or customer-safety objection be outvoted. Block duplicate tasks and record every decision in the audit log.
- Carlo: monitor, understand intent, personalise from authorised context only, verify facts, generate, independent Human-Touch Review, revise or escalate, send, monitor, audit. The generator never sends directly. Only an independently APPROVED message goes through the message gate, and complaints, refunds, payments, privacy and safety issues go to a human.
- Anna: every agent gets exactly one Primary and two backups. Confirm a failure with two signals, preserve the checkpoint, issue a higher fencing token to the backup, and resume only eligible tasks from checkpoints. Revive a Primary in the background and fail back only through an atomic lease transition.
- Home Ministry: its own controller, SQLite file and hash-chained audit log, independent of Anna. Never let Module 4 edit, delete or hide its findings, and never turn INSUFFICIENT_EVIDENCE into VERIFIED.

## Hard gates, never cut

- Publish nothing without quality-control pass and manager approval.
- Send no customer message without independent Human-Touch Review approval, with generator and reviewer as different agents.
- Reject any product without a verified source. Never invent a product, seller, price or claim. State a price only when `price_verified` is true.
- Real Instagram publishing, real DMs and real analytics are simulated in this code until the official Instagram integration is connected. Never present a simulated schedule or send as a live post or message.
- Make the smallest change that fully solves the request, keep validation, security and error handling intact, and leave one small test behind new non-trivial logic. End your reply with what you skipped or did not check, and any risk the user must know.
