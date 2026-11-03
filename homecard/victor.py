"""Module 1 — Victor: daily social workflow, steps 1-12 from the spec."""
from .core import TaskStatus, Approval, ContentAsset, QualityControl, PublishingGate

BRAND = "Discover Your Local. Support Your Local."

def run_daily(reg, audit, products: list[dict]) -> dict:
    """products: ONLY verified entries (each with source). Unverified ones are
    reported, never published. Returns the daily deliverables bundle."""
    def task(title, owner, inputs=None):
        t = reg.create_task(title, owner, "victor", inputs); t.status = TaskStatus.RUNNING; return t

    # 1. Research (placeholder trends until Instagram Insights / API is connected;
    #    the code never claims these are live API numbers)
    t = task("Daily trend research", "victor.research")
    trends = {"formats": ["short storytelling Reels (30-45s)", "before/after maker process", "local market walkthrough"],
              "note": "Live trend data requires Instagram Insights connection. Until then these are editorial starting points, not measured trends."}
    t.complete({"trends": trends})

    # 2. Discovery — verified only
    t = task("Local product discovery", "victor.discovery", {"candidates": len(products)})
    verified = [p for p in products if p.get("source")]
    unverified = [p for p in products if not p.get("source")]
    t.complete({"verified": verified, "unverified_rejected": unverified})

    # 3. Strategy
    t = task("Content strategy + calendar", "victor.strategy")
    featured = verified[:3]
    calendar = [{"day": d, "slot": "evening", "format": "Reel", "product": p["name"]}
                for d, p in zip(["Mon", "Wed", "Fri"], featured)]
    t.complete({"calendar": calendar, "mix": ["educational", "storytelling", "promotional"]})

    # 4-6. Reels, captions, design briefs
    assets: list[ContentAsset] = []
    for i, p in enumerate(featured, 1):
        tr = task(f"Reel concept {i}", "victor.reels"); tr.complete({"concept": p["name"]})
        tc = task(f"Caption + hashtags {i}", "victor.caption")
        caption = f"{p['name']} — made locally, with a story behind it. {BRAND} Tell us: would you try this?"
        hashtags = ["#HomeCard", "#SupportLocal", "#LocalProducts", "#DiscoverYourLocal"]
        tc.complete({"caption": caption, "hashtags": hashtags})
        td = task(f"Design brief {i}", "victor.design")
        td.complete({"brief": f"Warm, premium, product-first. Hero shot of {p['name']}, clean type, HomeCard colours."})
        assets.append(ContentAsset(id=f"reel-{i}", kind="Reel", title=p["name"],
            script=f"Hook (0-3s): You have probably never seen this made this way. "
                   f"Story: meet the maker behind {p['name']} from {p.get('region','a local maker')}. "
                   f"Close: {BRAND}",
            caption=caption, hashtags=hashtags, product=p))

    # 7. QC, 8. Manager approval, 9. Publishing (simulated schedule only)
    publish_report = []
    for a in assets:
        QualityControl.review(a, audit)
        if a.qc_passed:
            a.approval = Approval.APPROVED
            audit.record("manager_approved", "victor.manager", {"asset": a.id})
            try:
                PublishingGate.publish(a, reg.agents["victor.manager"], audit, real=False)
                publish_report.append({"asset": a.id, "status": "scheduled_simulated", "mode": a.publish_mode})
            except PermissionError as e:
                publish_report.append({"asset": a.id, "status": "blocked", "reason": str(e)})
        else:
            a.approval = Approval.REVISION_REQUIRED
            publish_report.append({"asset": a.id, "status": "sent_back_for_revision", "qc_notes": a.qc_notes})

    # 10-11. Engagement + analytics (zeros until real Insights connected — never invented)
    te = task("Audience engagement scan", "victor.engage")
    te.complete({"note": "Live comments require Instagram integration. No engagement invented."})
    ta = task("Analytics", "victor.analytics")
    analytics = {"followers_today": None, "target_per_day": 300,
                 "note": "Target is 300/day, NOT a guarantee. Real numbers only after Instagram Insights is connected; this demo reports null, not fake growth."}
    ta.complete(analytics)

    # 12. Manager daily report
    report = {
        "department": "Victor — Social Media Growth", "brand": BRAND,
        "trend_report": trends, "discovery": {"verified_count": len(verified), "unverified_rejected": len(unverified)},
        "reels": [{"id": a.id, "title": a.title, "qc_passed": a.qc_passed, "approval": a.approval.value, "published": a.published} for a in assets],
        "calendar": calendar, "publishing": publish_report,
        "analytics": analytics, "next_day": "Feature next verified products; re-run QC on any revised assets; do not repeat rejected hooks.",
    }
    tm = task("Daily report", "victor.manager"); tm.complete(report)
    audit.record("daily_report", "victor.manager", {"assets": len(assets), "published_simulated": sum(1 for a in assets if a.published)})
    return report
