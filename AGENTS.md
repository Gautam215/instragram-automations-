# HomeCard — agent instructions

This file is for any AI coding agent (Claude Code, Cursor, Codex, and others) working in this repository. Read `README.md` first for the human-friendly setup guide.

## What this is

HomeCard is a local product discovery platform: local sellers, small businesses, regional and unique products. Brand line: Discover Your Local. Support Your Local.

Departments, all in `homecard/`:

- Victor — social media growth
- Sara — team management and conflict resolution
- Carlo — customer communication and premium experience
- Anna — central operational supervisor (Module 4)
- Home Ministry — supreme auditor and independent governance (Module 5)

Total: 55 agents, each with one Primary and two backup instances (165 instances).

## Installation and how to use it

- Installation is just cloning this repository and opening it in your agent. Python 3.10 or newer is the only requirement, and there is nothing to install with pip.
- Claude Code: this project already contains `.claude/skills/homecard/SKILL.md`, so the skill is discovered in this project. Keep that path if you copy the project elsewhere, and mention "homecard skill" in your first message if it is not picked up on its own.
- Cursor: this project already contains `.cursor/rules/homecard.mdc` with `alwaysApply: true`, so the rule applies automatically here. Keep that path if you copy the project elsewhere, and mention the rule file if it is not applied on its own.
- Other coding agents: read this `AGENTS.md` file first, then `README.md`.
- Use it in plain words, naming the department when you know it: Victor for social content, Sara for resolving a disagreement, Carlo for a customer message, Anna for health and failover, Home Ministry for an independent audit.
- Example requests: "Run the HomeCard demo", "Plan 3 Reels for this week", "Draft a customer reply and get it Human-Touch reviewed", "Check agent health and failovers", "Audit the agents independently".
- After any change, run `python3 homecard/demo.py` and `python3 homecard/test_supervisor.py` and show the result before claiming the work is done.

## How to run it

Python 3.10 or newer, standard library only, nothing to install with pip.

```bash
python3 homecard/demo.py
python3 homecard/test_supervisor.py
python3 homecard/dashboard.py
```

Outputs go to `reports/`. The dashboards are generated HTML pages, not a live server.

## Rules you must not break

- Publish nothing without quality-control pass and manager approval (`homecard/core.py`).
- Send no customer message without independent Human-Touch Review approval, with generator and reviewer as different agents.
- Reject any product without a verified source. Never invent a product, seller, price or claim. A price needs `price_verified: true`.
- A security, privacy, legal or customer-safety objection can never be outvoted.
- Failover only through the supervisor controller, never from inside the failed bot. Confirm failure with two signals, preserve checkpoints, use monotonic fencing tokens, and fail back only through an atomic lease transition.
- Module 5 is independent: its own controller, SQLite file and hash-chained audit log. Never let Module 4 edit, delete or hide its findings, and never turn INSUFFICIENT_EVIDENCE into VERIFIED.
- Real Instagram publishing, DMs and analytics are simulated here until the official Instagram integration is connected. Never present a simulated action as live.
- 300 genuine followers per day is a target, not a guarantee. No fake followers, no bought engagement.

## How to change it

Make the smallest change that fully solves the request, reusing existing modules and conventions. Never cut validation, security, error handling or accessibility. Leave one small test behind new non-trivial logic, run the demo and the supervisor tests, and end your reply with what you skipped or did not check, and any risk the user must know.

Agent-specific adapters in this repository:

- Claude Code: `.claude/skills/homecard/SKILL.md`
- Cursor: `.cursor/rules/homecard.mdc`
