"""Agent registry for all three departments. Names fixed by Gautam:
Victor = Social Media Growth, Sara = Team Management / Conflict, Carlo = Customer.
"""
from .core import Agent, Registry

def _a(id_, name, dept, role, perms, manager=None):
    return Agent(id=id_, name=name, department=dept, role=role, permissions=perms, manager_id=manager)

def build_registry(reg: Registry):
    # ---- MODULE 1 : VICTOR ----
    reg.register(_a("victor.manager", "Victor — Social Media Manager", "victor",
        "Department head: coordinates all Victor bots, approves final plan, daily/weekly reports",
        ["approve_publish", "assign_task", "report"]))
    victor_bots = [
        ("victor.research", "Market Research Bot", "Daily Instagram trends, formats, audio, hashtags, competitors, local trends"),
        ("victor.discovery", "Local Product Discovery Bot", "Find regional/handmade/unique products + sellers, verified sources only"),
        ("victor.strategy", "Content Strategy Bot", "Turn research into weekly/monthly calendar, formats, schedules"),
        ("victor.reels", "Reels Creation Bot", "2-3 original Reel concepts + full scripts, hooks, shots, transitions daily"),
        ("victor.caption", "Caption & Hashtag Bot", "Captions, CTAs, discoverability, brand voice, no hashtag spam"),
        ("victor.design", "Creative Design Bot", "Briefs for posts/carousels/stories, visual identity, typography/layout"),
        ("victor.publish", "Publishing Bot", "Calendar, scheduling, pre-publish verification, publishing history"),
        ("victor.engage", "Audience Engagement Bot", "Public comments, questions, UGC/collab leads; private support -> Carlo"),
        ("victor.analytics", "Analytics Bot", "Followers, reach, impressions, engagement, shares, saves, profile visits"),
        ("victor.qc", "Quality Control Bot", "Factual accuracy, spelling, branding, duplicates, copyright, misleading claims"),
    ]
    for id_, name, role in victor_bots:
        reg.register(_a(id_, name, "victor", role, ["read", "draft"], manager="victor.manager"))

    # ---- MODULE 2 : SARA ----
    reg.register(_a("sara.orchestrator", "Sara — Chief AI Orchestrator", "sara",
        "Coordinates all departments, deduplicates work, deadlines, bottlenecks, escalates to admin",
        ["assign_task", "escalate", "report"]))
    sara_bots = [
        ("sara.alloc", "Task Allocation Bot", "Route tasks, break into subtasks, priorities, deadlines, reassign"),
        ("sara.comm", "Inter-Agent Communication Bot", "Context sharing, history, prevent conflicting instructions"),
        ("sara.detect", "Conflict Detection Bot", "Detect disagreements, separate fact vs strategy, structured report"),
        ("sara.debate", "Discussion & Debate Bot", "Structured discussion, evidence, common ground, no repetition loops"),
        ("sara.alts", "Alternative Solution Bot", "Combine / create alternatives, compare cost/quality/risk/objectives"),
        ("sara.consensus", "Consensus & Decision Bot", "Strongest defensible support, not bare majority; record decision"),
        ("sara.review", "Decision Review Bot", "Independent risk check: security/privacy/financial/operational/policy"),
        ("sara.perf", "Performance Monitoring Bot", "Accuracy, efficiency, repeated mistakes, collaboration quality"),
        ("sara.audit", "Audit & Documentation Bot", "Histories, reasons accepted/rejected, versions, escalations, traceability"),
    ]
    for id_, name, role in sara_bots:
        reg.register(_a(id_, name, "sara", role, ["read", "draft"], manager="sara.orchestrator"))

    # ---- MODULE 3 : CARLO ----
    reg.register(_a("carlo.manager", "Carlo — Customer Communication Manager", "carlo",
        "Heads customer comms, quality, satisfaction, escalations, daily reports",
        ["approve_send", "assign_task", "escalate", "report"]))
    carlo_bots = [
        ("carlo.research", "Communication Research & Training Bot", "Premium-brand principles (not copy), empathy, Instagram DM best practice, guidelines KB"),
        ("carlo.monitor", "Message Monitoring Bot", "Detect new/unanswered/urgent DMs & comments, priority, no duplicate replies"),
        ("carlo.understand", "Customer Understanding Bot", "Intent, context, emotion, urgency, missing info — never assume requirements"),
        ("carlo.personalize", "Customer Personalization Bot", "Authorized context only, continuity, no intrusive personalization"),
        ("carlo.generate", "Response Generation Bot", "Natural English/Hinglish per customer, premium voice, verified facts only"),
        ("carlo.review", "Human-Touch Review Bot", "INDEPENDENT reviewer: natural, personal, premium, accurate, language — APPROVED / REVISION / HUMAN"),
        ("carlo.revise", "Response Revision Bot", "Rewrite from reviewer feedback, resubmit for independent re-review"),
        ("carlo.escalate", "Complaint & Escalation Bot", "Complaints, refunds/payments/privacy/safety -> human, never invent compensation"),
        ("carlo.sentiment", "Feedback & Sentiment Bot", "Recurring issues, sentiment, satisfaction, weekly/monthly reports"),
        ("carlo.audit", "Conversation Quality Audit Bot", "Audit sent messages, duplicates, missed questions, approval/rejection rates"),
    ]
    for id_, name, role in carlo_bots:
        reg.register(_a(id_, name, "carlo", role, ["read", "draft"], manager="carlo.manager"))
    return reg
