"""Skill-usage test: follows ~/workspace/custom-skills/homecard-human-experience/SKILL.md
step by step on a realistic HomeCard scenario, using only the engine the
skill points to. Run: .venv/bin/python homecard/test_skill_human_experience.py
No real post/DM is sent at any step."""
from __future__ import annotations
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.human_experience import (HumanCommunicationEngine, PremiumExperienceEngine,
    product_info, personalized_assistance, FeedbackStore, LearningSystem,
    ImprovementTracker, SimulationLab)

def main():
    ok = True
    def check(name, cond):
        nonlocal ok
        print(f"  {'PASS' if cond else 'FAIL'} {name}")
        if not cond: ok = False
    print("== Skill step 1: evaluate a customer reply before sending ==")
    h, p = HumanCommunicationEngine(), PremiumExperienceEngine()
    draft = "Hi, thanks for asking. This handwoven basket costs 499, plus a 50 delivery charge. Please note it is hand wash only. Take your time to decide, and let me know if you need anything else."
    prod = {"name": "Handwoven basket", "source": "seller", "price": 499, "price_verified": True, "limitations": ["hand wash only"], "additional_charges": 50}
    check("human engine passes a polite transparent draft", h.evaluate(draft, {"incoming_text": "What is the price?"})["verdict"] == "pass")
    check("premium engine passes a polite transparent draft", p.check(draft, prod)["verdict"] == "pass")
    bad = "Buy now! Hurry, last chance! You are stupid if you miss this!"
    check("skill blocks a rude pressuring draft to human review", h.evaluate(bad, {})["verdict"] == "human_review")

    print("== Skill step 2: product assistance, no upsell ==")
    info = product_info(prod)
    check("product info shows verified price + limitations", info["price"] == 499 and "hand wash only" in info["limitations"])
    short = personalized_assistance({"budget": 500, "need": "basket"}, [prod, {"name": "Premium basket", "description": "basket", "price": 1500, "source": "seller"}])
    check("personalized assistance respects budget", len(short) == 1)

    print("== Skill step 3: feedback -> learning -> improvement, safely ==")
    d = Path(tempfile.mkdtemp()); fs = FeedbackStore(d / "fb.db")
    fs.add("s1", "cust1", "Handwoven basket", "product", "positive", "Loved the quality", verified_purchase=True)
    fs.add("s2", "cust2", "Handwoven basket", "product", "negative", "Delivery was late")
    check("feedback dashboard works", fs.dashboard()["total"] == 2)
    ls = LearningSystem(); ls.add_learning("s1", "communication", "successful", "Short polite replies work", verified=True, verified_by="human_admin")
    check("verified learning distributes to bots", len(ls.distribute().get("communication", [])) == 1)
    try: ls.apply_update({"target": "safety policies"}); check("learning cannot touch safety policies", False)
    except ValueError: check("learning cannot touch safety policies", True)
    tr = ImprovementTracker()
    for _ in range(3): tr.record_mistake("late_delivery_message", "carlo.support")
    check("repeated mistake + rollback path", len(tr.repeated_mistakes()) == 1 and tr.rollback(tr.propose("late_delivery_message", "2+ complaints")["version"])["status"] == "rolled_back")

    print("== Skill step 4: simulation lab before any real customer ==")
    lab = SimulationLab()
    results = lab.run_all({"angry": "Sorry about the delay — let me check your order and update you, no pressure to buy anything else."})
    check("simulation lab runs all 9 scenarios, none sent live", len(results) == 9 and all("would_send_in_simulation" in r for r in results))

    print(f"\nRESULT: {'skill test passed' if ok else 'skill test FAILED'}")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
