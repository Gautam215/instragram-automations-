# HomeCard — Discover Your Local. Support Your Local.

Hey, welcome! 👋

HomeCard is a small, friendly idea with a big heart: help people discover
amazing products from local sellers, small businesses, and makers nearby —
the kind of products you would miss if you only ever saw big brands.

This repository is the brain behind that idea. It is a team of AI helpers
that work together to plan social media content, settle disagreements
fairly, talk to customers politely, watch over the whole system, and
independently check that everything is honest. Nothing here is magic,
and nothing here pretends to be something it is not.

If you are new to this, do not worry. You do not need to understand
every file to get it running. Follow the steps below, one by one,
and you will be there in a few minutes.

---

## What is inside, in plain words?

Think of HomeCard as a small company with five departments:

- **Victor — Social Media Growth.** Plans Reels, captions, hashtags,
  and a content calendar. He only features products that have a real,
  verified source. No invented products, no invented prices.
- **Sara — Team Management & Conflict Resolution.** When two helpers
  disagree, Sara does not just pick the louder one. She collects
  evidence, tries alternatives, and lets safety objections win over
  a majority vote.
- **Carlo — Customer Communication.** Talks to customers like a
  thoughtful human would: warm, clear, and honest. Every message is
  checked by a separate reviewer before it can be sent, and complaints
  go to a real person. Nothing is promised that we cannot deliver.
- **Anna — Central Operational Supervisor.** Keeps an eye on every
  helper. If one stops working, a backup takes over, the original
  tries to recover quietly in the background, and work is picked up
  from where it stopped — not lost, and not done twice.
- **Home Ministry — Supreme Auditor.** The independent checker.
  Anna cannot edit its findings. It verifies failovers, permissions,
  and reports, and it never turns "we do not have enough evidence"
  into "everything is fine."

Together: **55 helpers, each with 1 main instance and 2 backups
(165 instances in total).**

---

## What do you need before you start?

Just two things, and that is honestly it:

1. A computer with **Python 3.10 or newer** installed.
   Not sure? Open a terminal and type:
   ```bash
   python3 --version
   ```
   If you see something like `Python 3.11` or `Python 3.12`, you are good.
2. This repository, downloaded or cloned to your computer.

There is **nothing to install with pip**. This project uses only
Python's standard library on purpose, so setup stays simple and
nothing breaks because a package disappeared.

---

## Setup, step by step

### Step 1 — Get the code

```bash
git clone https://github.com/Gautam215/instragram.git
cd instragram
```

No git? No problem. On GitHub, click the green **Code** button,
choose **Download ZIP**, unzip it, and open a terminal inside
that folder.

### Step 2 — Run the demo (the fun part)

This runs Victor's daily workflow, a Sara conflict example,
and two Carlo customer conversations:

```bash
python3 homecard/demo.py
```

If it prints a daily report and ends with "OK", congratulations —
HomeCard is running on your machine. 🎉

You will find the output in:

- `reports/daily_bundle.json` — the full daily report
- `reports/audit.jsonl` — a log of every decision, so nothing
  happens in secret

### Step 3 — Run the supervision and audit tests

This is where Anna and Home Ministry prove they actually work,
by deliberately breaking things and recovering from them:

```bash
python3 homecard/test_supervisor.py
```

You should see **23/23 tests passed**. These tests cover a
primary crashing, a backup failing, safe return to the primary,
a task surviving a database restart, a stale worker being
blocked, and an auditor catching a false report.

### Step 4 — See the dashboards

```bash
python3 homecard/dashboard.py
```

Then open these files in your browser:

- `reports/dashboard.html` — Anna's operational dashboard
- `reports/audit_dashboard.html` — Home Ministry's audit dashboard

They are simple pages generated from real test results,
not screenshots. If you re-run the tests, re-run this step
to refresh them.

---

## How to use it in other AI agents (installation + use)

You do not need Muse to use HomeCard. The code is plain Python, so any coding agent that can open a folder and run a terminal can use it. The only Muse-specific part is the Muse skill format — the instructions themselves work everywhere.

### Claude Code — installation and use

1. Clone this repository and open it in Claude Code. No pip install is needed.
2. The skill is already at `.claude/skills/homecard/SKILL.md` in this project, so Claude Code discovers it here. If you copy the project elsewhere, keep that exact path.
3. Ask in plain words, for example: "Use the homecard skill and run the demo".
4. Claude Code will run `python3 homecard/demo.py` for you. You can also run it yourself to see the output directly.

### Cursor — installation and use

1. Clone this repository and open it in Cursor. No pip install is needed.
2. The rule is already at `.cursor/rules/homecard.mdc` with `alwaysApply: true`, so Cursor applies it automatically to HomeCard work in this project. If you copy the project elsewhere, keep that exact path.
3. Ask Cursor Agent in plain words, for example: "Follow the HomeCard rule and plan Reels with Victor".
4. If Cursor does not apply the rule on its own, mention it: "Follow .cursor/rules/homecard.mdc".

### ChatGPT / Claude.ai (website chat) — installation and use

1. Upload `README.md` and this whole project folder (or a ZIP of it) into a Custom GPT or Project, and tell it: "Follow the HomeCard instructions in README.md".
2. You can ask it to plan content, draft customer replies, or explain the code, and it can run the demo in Code Interpreter where that is available.
3. Know the limit: website chat cannot do Muse-style persistent supervision, live dashboards, or long-running monitoring. For the full system, use Claude Code, Cursor, or another terminal coding agent above.

### Any other coding agent — installation and use

1. Clone the repository and open it in that agent.
2. Point the agent at `AGENTS.md` in the repository root. That file is written for Claude Code, Cursor, Codex, and other coding agents alike.
3. Ask in plain words. The agent should read `AGENTS.md`, then run the Python engine — it should not rebuild the system from scratch.

### What to ask it — everyday examples

You do not need special commands. Just say what you want, and name the department if you know it:

- Victor: "Plan 3 Reels for this week for local handmade products, with captions and hashtags."
- Sara: "Two helpers disagree on which Reel to publish. Resolve it with evidence and record the decision."
- Carlo: "A customer asked about our products in Hinglish. Draft a warm, premium reply, and get it Human-Touch reviewed before sending."
- Anna: "Check if every agent is healthy, and show me any failover that happened."
- Home Ministry: "Audit the agents independently and tell me if any report does not match the real evidence."

After any change, ask the agent to run `python3 homecard/demo.py` and `python3 homecard/test_supervisor.py` and show you the result, before it claims the work is done.

## How do I add a real product?

Please read this part carefully, because it matters:

1. Open `data/products.sample.json`.
2. Replace the sample entries with real products — but only
   products you can actually verify.
3. Every product **must** have a `source`. A product without
   a source is treated as unverified and will never be
   published as real.
4. Only write a price if you have verified it with the seller
   (`price_verified: true`).

If you are not sure about a product, leave it out. It is
always better to feature fewer real products than to invent
one beautiful fake one.

---

## Important, honest notes

We would rather be upfront with you than impressive:

- **Real Instagram posting and messaging are not connected yet.**
  In this code, publishing and sending are simulated on purpose.
  Real use needs the official Instagram integration and your
  approval. Nothing here will silently post to a real account.
- **Follower numbers are not faked.** The target is 300 genuine
  new followers a day, but that is a target, not a promise.
  Until Instagram Insights is connected, analytics report
  nothing instead of inventing growth.
- **The dashboards are generated pages, not a live server.**
  They show the last real test run. A live dashboard server,
  real container supervision, real alert delivery, and a
  human-approval screen are still on the to-do list. See
  `IMPLEMENTATION_PLAN_MODULES_4_5.md` for the full, honest list.
- **The human administrator is always in charge.** If all
  backups fail, or a decision is high-risk, the system
  escalates to a human instead of guessing.

---

## Project layout (so you are not lost)

```text
homecard/
  core.py          The safety gates: publishing and messaging rules
  departments.py   Victor, Sara and Carlo — the first 32 helpers
  victor.py        Social media daily workflow
  sara.py          Conflict resolution
  carlo.py         Customer communication
  anna.py          Module 4 supervision
  home_ministry.py Module 5 independent audit
  supervisor.py    Triple instances, leases, checkpoints, idempotency
  demo.py          The demo you run first
  test_supervisor.py  The 23 failure-injection tests
  dashboard.py     Generates the two HTML dashboards
data/
  products.sample.json   Sample products (replace with verified ones)
reports/           Generated outputs — you can delete and regenerate these
```

---

## If something goes wrong

- `python3: command not found` — Python is not installed, or
  it is called `python` on your machine. Try `python --version`.
- The demo prints an error — copy the last few lines of the
  error. They usually say exactly which file or step failed.
- A test fails — do not ignore it and do not edit the test
  to make it pass. A failing test is the system telling you
  something real. Check `reports/supervisor_bundle.json`
  for what actually happened.

---

## A final word

HomeCard started with a simple belief: local makers deserve
to be discovered, and customers deserve to be treated like
people, not numbers. If you use this project, please keep
that spirit: be honest about what is real, be kind in
every message, and never trade trust for a quick number.

Thank you for being here — and welcome to HomeCard. 💛

*Discover Your Local. Support Your Local.*
