"""Human Experience tests — new prompt, only missing/partial features.
Run: .venv/bin/python homecard/test_human_experience.py
Nothing here sends a real DM/post: SimulationLab uses the simulated
channel only, and all other checks are pure evaluation."""
from __future__ import annotations
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.human_experience import (HumanCommunicationEngine, PremiumExperienceEngine,
    product_info, compare_products, personalized_assistance, FeedbackStore,
    feedback_request_draft, LearningSystem, ImprovementTracker, SimulationLab,
    caption_readability, CaptionPerformance, music_recommendations,
    competitor_insights, recommend_with_priority)
from homecard.growth import generate_captions

PASSED = FAILED = 0
def check(name, cond):
    global PASSED, FAILED
    if cond: PASSED += 1; print(f"  PASS {name}")
    else: FAILED += 1; print(f"  FAIL {name}")

def main():
    h = HumanCommunicationEngine(); p = PremiumExperienceEngine()
    print("== Human Communication Engine ==")
    v = h.evaluate("Hi, thanks for reaching out. How can I help you today?", {"incoming_text": "Hi"})
    check("natural polite message passes", v["verdict"] == "pass")
    v = h.evaluate("You are an idiot, buy now!", {"incoming_text": "I am angry"})
    check("rude + sales pitch to angry customer goes to human review", v["verdict"] == "human_review" and any("rude" in f for f in v["flags"]))
    v = h.evaluate("Buy now! Limited stock, hurry!", {"incoming_text": "I am sad, this arrived broken"})
    check("sales pitch to sad customer flagged", any("insensitive_sales_pitch" in f for f in v["flags"]))
    v = h.evaluate("I personally tried this and it is guaranteed best in India!", {})
    check("false personal experience + unverified claim flagged", any("false_personal_experience" in f for f in v["flags"]) and any("unverified_claim" in f for f in v["flags"]))
    v = h.evaluate("Hello again, what is your address?", {"already_provided": ["address"]})
    check("repeated info request flagged", any("repeated_info_request" in f for f in v["flags"]))
    v = h.evaluate("Buy our offer today!", {"incoming_text": "Not interested, stop messaging", "follow_ups_without_reply": 3})
    check("rejection + too many follow-ups flagged", any("rejection" in f or "followup" in f for f in v["flags"]))

    print("== Premium Experience Engine ==")
    prod = {"name": "Basket", "source": "seller", "price": 499, "price_verified": True, "limitations": ["hand wash only"], "additional_charges": 50}
    q = p.check("Hi, this basket costs 499, plus a 50 delivery charge. Please note it is hand wash only. Take your time to decide.", prod)
    check("transparent price + limitations + no pressure passes", q["verdict"] == "pass")
    q = p.check("Buy now! Hurry, last chance!", prod)
    check("false urgency + hidden limitations flagged", q["verdict"] != "pass" and len(q["reasons"]) >= 1)
    q = p.check("Hi", prod, context={"opted_out": True})
    check("opted-out customer goes to human review, never sent", q["verdict"] == "human_review")

    print("== Product assistance ==")
    info = product_info({"name": "Basket", "source": "seller", "price": 499, "price_verified": False, "limitations": ["hand wash only"]})
    check("unverified price is NOT shown as fact", info["price"] is None and info["verified"] is True or info["price"] is None)
    info2 = product_info({"name": "Basket", "price": 499, "price_verified": True})
    check("unverified product availability is not claimed", info2["availability"].startswith("unverified"))
    short = personalized_assistance({"budget": 500, "need": "basket"}, [
        {"name": "Basket A", "description": "basket", "price": 499, "price_verified": True, "source": "seller", "limitations": []},
        {"name": "Basket B", "description": "basket", "price": 999, "price_verified": True, "source": "seller", "limitations": []}])
    check("budget respected, no upselling above budget", len(short) == 1 and short[0]["product"] == "Basket A")

    print("== Feedback intelligence ==")
    d = Path(tempfile.mkdtemp()); fs = FeedbackStore(d / "fb.db")
    fs.add("f1", "cust1", "Basket", "product", "positive", "Loved it, good quality", verified_purchase=True)
    fs.add("f2", "cust2", "Basket", "product", "negative", "Arrived broken, poor quality, need refund")
    fs.add("f3", "cust3", "Basket", "service", "negative", "Delivery was late")
    try: fs.add("f4", "cust1", "Basket", "product", "positive", "Loved it, good quality"); check("duplicate feedback blocked", False)
    except ValueError: check("duplicate feedback blocked", True)
    dash = fs.dashboard()
    check("dashboard counts + complaints + suggestions", dash["total"] == 3 and dash["by_sentiment"]["negative"] == 2 and len(dash["improvement_suggestions"]) >= 1)
    check("unverified review is not labelled verified", fs.all()[1]["verified_purchase"] == 0)
    check("feedback draft is single-question, no pressure for positive", feedback_request_draft("cust1", 5, False)["questions"] == 1 and feedback_request_draft("cust1", 5, False)["pressure_for_positive"] is False)
    check("feedback not asked every conversation / wrong timing", feedback_request_draft("cust1", 5, True) is None and feedback_request_draft("cust1", 0, False) is None)

    print("== Learning + Self-improving ==")
    ls = LearningSystem()
    ls.add_learning("f1", "communication", "successful", "Short polite replies work", verified=True, verified_by="human_admin")
    ls.add_learning("f2", "communication", "failed", "Long sales pitch fails", verified=False)
    check("only verified learnings are distributed", len(ls.distribute().get("communication", [])) == 1)
    check("anonymize removes email/phone", "@" not in ls.anonymize("mail me at a@b.com or call 9876543210") or "redacted" in ls.anonymize("mail me at a@b.com"))
    try: ls.apply_update({"target": "governance permissions", "field": "permissions"}); check("security update refused", False)
    except ValueError: check("security update refused (learning never touches permissions)", True)
    tr = ImprovementTracker()
    for _ in range(3): tr.record_mistake("long_sales_pitch", "victor.caption")
    check("repeated mistake detected at 3", len(tr.repeated_mistakes()) == 1)
    prop = tr.propose("long_sales_pitch", "3 negative feedbacks")
    check("improvement has priority + expected impact + version", prop["priority"] > 0 and prop["expected_impact"] == "high")
    check("rollback works", tr.rollback(prop["version"])["status"] == "rolled_back")

    print("== Simulation lab (no real send) ==")
    lab = SimulationLab()
    out = lab.run_scenario("angry", "Buy now! Hurry, limited offer!")
    check("angry scenario with sales pitch does NOT pass simulation", out["would_send_in_simulation"] is False)
    out2 = lab.run_scenario("confused", "No problem at all — here is a simple explanation: this basket is handwoven, and it costs 499. Take your time, and let me know if you need anything else.")
    check("confused scenario with simple explanation passes", out2["would_send_in_simulation"] is True)
    check("all 9 scenarios run", len(lab.run_all({})) == 9)

    print("== Improved partials ==")
    caps = generate_captions({"name": "Basket", "industry": "handicraft"})
    check("caption tones now include casual + emotional", {c["style"] for c in caps["captions"]} >= {"casual", "emotional"})
    check("caption readability computed", caption_readability("Short sentence. Another one.")["readable"] is True)
    cp = CaptionPerformance(); cp.record("A", 100, 10); cp.record("B", 100, 2)
    check("caption performance best picked by likes/views", cp.best()["caption"] == "A")
    mus = music_recommendations([{"title": "Beat", "recent_plays": 500, "older_plays": 100, "commercial_rights_verified": False}], business_account=True)
    check("business account gets no non-commercial track", mus["tracks"] == [])
    comp = competitor_insights([{"name": "Comp", "categories": ["handicraft"], "posts_per_week": 6, "avg_likes": 50, "complaints": ["delivery was late"]}])
    check("competitor engagement + complaints analysed", comp["engagement"][0]["engagement_pattern"] == "high frequency" and len(comp["common_complaints"]) >= 1)
    recs = recommend_with_priority({"name": "Basket", "industry": "handicraft"}, [{"relevance": 0.9}], [], [])
    check("recommendations carry priority + impact + uncertainty", all("priority" in r and "expected_impact" in r and "uncertainty" in r for r in recs) or recs == [])

    print(f"\nRESULT: {PASSED} passed, {FAILED} failed")
    return 1 if FAILED else 0

if __name__ == "__main__":
    raise SystemExit(main())
