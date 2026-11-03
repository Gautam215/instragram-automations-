"""Module 3 — Carlo: customer workflow, steps 1-11.
CRITICAL: Response Generation NEVER sends. Only Human-Touch Review APPROVED
messages go through MessageGate, and generator != reviewer."""
from .core import TaskStatus, Approval, MessageGate

def _review_text(text: str, customer_msg: str) -> tuple[Approval, list[str]]:
    """Independent reviewer checks: natural, personal, accurate, language.
    This is a rule-based first pass; a human still handles HUMAN_REQUIRED cases."""
    notes = []
    low = text.lower()
    robotic = ["dear valued customer", "as an ai language model", "we regret to inform you that"]
    for p in robotic:
        if p in low: notes.append(f"Robotic phrase: '{p}'")
    if "refund" in customer_msg.lower() and "refund" in low and "human" not in low and "team" not in low:
        notes.append("Refund/complaint language needs human routing, not a promise.")
        return Approval.HUMAN_REQUIRED, notes
    if any(w in customer_msg.lower() for w in ["refund", "payment failed", "privacy", "account hacked", "unsafe"]):
        return Approval.HUMAN_REQUIRED, ["Sensitive topic: route to human support, do not promise a solution."]
    if len(text) < 20: notes.append("Too short / not helpful.")
    if "TODO" in text or "Lorem" in text: notes.append("Placeholder text remains.")
    if notes: return Approval.REVISION_REQUIRED, notes
    return Approval.APPROVED, ["Natural, personal, accurate, no invented promise."]

def handle_message(reg, audit, customer: str, text_in: str, language: str = "English", context: dict | None = None) -> dict:
    def task(title, owner, inputs=None):
        t = reg.create_task(title, owner, "carlo", inputs); t.status = TaskStatus.RUNNING; return t

    # 1-2 Monitoring
    t = task("Message monitoring", "carlo.monitor", {"customer": customer}); t.complete({"detected": True, "channel": "Instagram DM (simulated in demo)"})
    # 3 Understanding — no assumptions
    t = task("Intent detection", "carlo.understand", {"message": text_in})
    intent = "product_info" if "product" in text_in.lower() else "general_info"
    if any(w in text_in.lower() for w in ["refund", "complaint", "problem"]): intent = "complaint"
    t.complete({"intent": intent, "note": "If intent is unclear, the reply must ask — never assume."})
    # 4 Personalization (authorized context only)
    t = task("Personalization", "carlo.personalize", {"context": context or {}})
    t.complete({"context_used": list((context or {}).keys())})
    # 5 Knowledge verification — demo KB has no real product prices, so none are stated
    t = task("Knowledge verification", "carlo.generate")
    t.complete({"verified_facts": "HomeCard = local product discovery. No price/availability stated unless from verified seller data."})
    # 6 Generation
    t = task("Response generation", "carlo.generate")
    if intent == "product_info":
        draft_text = ("Hey! Thanks for checking out HomeCard. We're building a space to discover "
                      "amazing products from local sellers and small businesses. Is there a particular "
                      "type of product you're looking for? I'd love to help you find something interesting!")
    elif intent == "complaint":
        draft_text = ("I'm really sorry you're facing this — thank you for telling us. "
                      "Let me pass this to our support team right away so a real person can look into it properly.")
    else:
        draft_text = "Hey! Thanks for reaching out to HomeCard. How can I help you today?"
    draft = {"customer": customer, "text": draft_text, "language": language,
             "generated_by": "carlo.generate", "reviewed_by": "carlo.review"}
    t.complete({"draft": draft_text})
    # 7-8 Independent review
    t = task("Human-touch review (independent)", "carlo.review")
    decision, notes = _review_text(draft_text, text_in)
    t.complete({"decision": decision.value, "notes": notes})
    audit.record("message_reviewed", "carlo.review", {"customer": customer, "decision": decision.value, "notes": notes})

    sent = None
    if decision == Approval.APPROVED:
        # 9 Sending — only via the gate
        try:
            sent = MessageGate.send(draft, decision, audit, real=False)
        except PermissionError as e:
            sent = {"sent": False, "reason": str(e)}
    elif decision == Approval.REVISION_REQUIRED:
        t = task("Revision", "carlo.revise"); t.complete({"note": "Returned with reviewer feedback; must be re-reviewed before any send."})
    else:  # HUMAN_REQUIRED
        t = task("Human escalation", "carlo.escalate")
        t.complete({"note": "Waiting for authorized human. Nothing sent, nothing promised."})

    # 11 Audit
    t = task("Conversation quality audit", "carlo.audit")
    result = {"customer": customer, "intent": intent, "draft": draft_text,
              "review": decision.value, "review_notes": notes, "sent": sent,
              "rule": "Generator never sends directly. Only APPROVED messages proceed."}
    t.complete(result)
    return result
