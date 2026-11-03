"""End-to-end demo: runs Victor daily workflow, a Sara conflict, and two Carlo
conversations, then writes JSON reports + audit log. No real Instagram post,
no real DM, no fake follower numbers are produced."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.core import AuditLog, Registry
from homecard.departments import build_registry
from homecard import victor, sara, carlo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports"

def main():
    OUT.mkdir(exist_ok=True)
    audit = AuditLog(OUT / "audit.jsonl")
    reg = build_registry(Registry(audit))
    products = json.loads((ROOT / "data" / "products.sample.json").read_text())

    print("== Victor: daily workflow ==")
    v = victor.run_daily(reg, audit, products)
    print(json.dumps(v, indent=2, default=str)[:2000])

    print("\n== Sara: Reel A vs Reel B conflict ==")
    c = sara.resolve_conflict(reg, audit, "Publish Reel A (maker story) vs Reel B (market walkthrough)",
        options=[
            {"id": "reel-A", "proposer": "victor.manager", "summary": "Maker story Reel",
             "scores": {k: 4 for k in sara.CRITERIA}, "risk_penalty": 0,
             "evidence": "Past storytelling Reels held attention in internal notes."},
            {"id": "reel-B", "proposer": "victor.strategy", "summary": "Market walkthrough Reel",
             "scores": {k: 3 for k in sara.CRITERIA}, "risk_penalty": 0,
             "evidence": "No performance data supplied for this format yet."},
        ],
        objections=[{"by": "victor.qc", "kind": "quality", "detail": "Reel B script repeats last week's hook.", "resolved": False}])
    print(json.dumps(c["decision"], indent=2))

    print("\n== Sara: veto test (security objection must win over majority) ==")
    veto = sara.resolve_conflict(reg, audit, "Auto-reply with customer phone numbers?",
        options=[{"id": "auto-share", "proposer": "x", "summary": "Share numbers automatically",
                  "scores": {k: 5 for k in sara.CRITERIA}, "risk_penalty": 0, "evidence": "Faster replies."}],
        objections=[{"by": "sara.review", "kind": "privacy", "detail": "Sharing private numbers without consent.", "resolved": False}])
    print(json.dumps(veto["decision"], indent=2))
    assert veto["decision"]["status"] == "blocked_by_veto", "Veto rule broken!"

    print("\n== Carlo: normal + complaint conversations ==")
    m1 = carlo.handle_message(reg, audit, "demo_customer_1",
        "Hi, I saw your page. Can you tell me more about the products available on HomeCard?")
    m2 = carlo.handle_message(reg, audit, "demo_customer_2",
        "I have a payment problem and want a refund, please help.")
    print(json.dumps({"m1_review": m1["review"], "m1_sent": bool(m1["sent"] and m1["sent"].get("sent")),
                      "m2_review": m2["review"], "m2_sent": m2["sent"]}, indent=2, default=str))
    assert m2["review"] == "human_approval_required" and not (m2["sent"] or {}).get("sent"), "Complaint must go to human, not auto-sent!"

    # Duplicate-task guard
    dup1 = sara.allocate(reg, audit, "Prepare weekly calendar", "victor")
    dup2 = sara.allocate(reg, audit, "Prepare weekly calendar", "victor")
    assert dup2["status"] == "duplicate_blocked", "Duplicate guard broken!"

    bundle = {"victor_daily": v, "sara_conflict": c, "sara_veto_test": veto["decision"],
              "carlo": [m1, m2], "duplicate_guard": [dup1, dup2],
              "performance": reg.performance(), "agents_total": len(reg.agents)}
    (OUT / "daily_bundle.json").write_text(json.dumps(bundle, indent=2, default=str))
    print(f"\nOK. Agents: {len(reg.agents)} | Audit entries: {len(audit.entries)}")
    print(f"Reports: {OUT / 'daily_bundle.json'} and {OUT / 'audit.jsonl'}")
    print("NOTE: publishing/sending in this demo is SIMULATED only. Real Instagram needs official integration + your connect step.")

if __name__ == "__main__":
    main()
