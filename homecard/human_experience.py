"""Riley — Human Communication, Premium Experience, Feedback & Self-Improving Ecosystem.

AUDIT FIRST (new prompt, section 2) — what already existed, what was added here:
- Already Implemented (NOT re-implemented): ContactStore/scoring/verification/
  dedup/freshness, DMEngine draft/risk/duplicate/opt-out/classify, QC banned
  phrases, PublishingGate/MessageGate, Governance multisig, Recommendation
  Feedback Loop (rejected types down-weighted), trending_music, generate_captions,
  analyze_competitors, recommend, campaign analytics. This module REUSES them
  via import; it does not create a second DM engine, contact store, auth or
  governance system.
- Partially Implemented (improved here, not duplicated): captions (added
  casual/emotional tones in growth.py + readability + performance tracking
  here), music (regional/mood/business-restricted filtering here on top of
  trending_music), competitors (engagement/complaint/positioning here on top
  of analyze_competitors), recommendations (priority/impact/uncertainty here
  on top of recommend).
- Missing (implemented here, first time): HumanCommunicationEngine,
  PremiumExperienceEngine, ProductAssistance (info/reviews/personalized),
  FeedbackStore + analysis + dashboard, LearningSystem, ImprovementTracker,
  SimulationLab.
- Blocked / Requires External Permission (NOT claimed): real Instagram
  posting/DM/analytics via official API (needs Meta app + connector connect),
  hardware HSM/TPM (SoftHSM software only in this VM).

Hard rules carried over, never weakened: no bulk unsolicited DM, discovery is
never DM permission, eligibility gates every send, no invented products/
prices/claims/reviews, no fake followers, no publishing without QC + approval,
no message without independent review, security/permission rules can never be
changed by a learning update (LearningSystem refuses such updates).
"""
from __future__ import annotations
import re, sqlite3, time
from dataclasses import dataclass, field
from pathlib import Path

from homecard.core import QualityControl
from homecard.growth import (generate_captions, trending_music, analyze_competitors,
                             recommend, DMEngine, SimulatedChannel)

# ---------------------------------------------------------------- helpers
RUDE = ["idiot", "stupid", "dumb", "shut up", "you are lying", "fool", "worthless"]
PRESSURE = ["buy now", "hurry", "last chance", "only today", "limited stock", "offer ends today", "act fast"]
FALSE_URGENCY = ["only today", "hurry", "last chance", "limited stock"]
PERSONAL_EXPERIENCE = ["i personally tried", "i used it myself", "my experience with this product", "i bought it myself"]
FAMILIARITY = ["my friend", "as you know me", "like we discussed before"]
EMOTION_WORDS = {
    "angry": ["angry", "furious", "annoyed", "frustrated", "disappointed", "upset", "waste", "terrible", "worst"],
    "sad": ["sad", "disappointed", "unhappy", "let down"],
    "confused": ["confused", "don't understand", "unclear", "how does", "what do you mean"],
    "excited": ["excited", "amazing", "love it", "awesome", "great", "happy"],
}
SALES_PITCH = ["buy now", "discount", "offer", "deal", "purchase", "order now", "sale"]
COMPLAINT_WORDS = ["late", "broken", "wrong", "damaged", "refund", "poor quality", "not working", "missing"]

def _low(s: str) -> str: return (s or "").lower()
def _detect_emotion(text: str) -> str:
    t = _low(text)
    for emo, words in EMOTION_WORDS.items():
        if any(w in t for w in words): return emo
    return "neutral"

# ---------------------------------------------------------------- 3. Human Communication Engine
class HumanCommunicationEngine:
    """Evaluates every outgoing message from the recipient's perspective.
    Verdicts: pass / revise / human_review. Never sends anything itself."""
    def evaluate(self, text: str, context: dict | None = None) -> dict:
        ctx = context or {}; t, low = text or "", _low(text)
        flags: list[str] = []
        # Natural conversation
        if len(t) > 800: flags.append("too_long: message is unnecessarily long for the situation")
        if len(t.strip()) < 10: flags.append("too_short: message is unnecessarily short")
        if len(re.findall(r"[\U0001F300-\U0001FAFF]", t)) > 3: flags.append("too_many_emojis: unnecessary emojis")
        if "as an ai" in low or "i am an ai language model" in low: flags.append("robotic: declares itself as AI in a template way")
        prev_greetings = ctx.get("previous_greetings", [])
        for g in prev_greetings:
            if t.strip().lower().startswith(g.lower()): flags.append("repeated_greeting: same greeting as a previous message")
        if ctx.get("thank_you_count", 0) >= 2 and "thank you" in low: flags.append("repeated_thank_you: thank you is not compulsory every time")
        # Politeness & respect
        for w in RUDE:
            if w in low: flags.append(f"rude_language: '{w}' must never be used")
        if "can't afford" in low or "poor customer" in low: flags.append("discrimination: treatment must not change by financial condition")
        if ctx.get("our_mistake") and "sorry" not in low and "apolog" not in low: flags.append("missing_apology: our mistake needs a genuine apology, not excuses")
        if ctx.get("our_mistake") and ("but you" in low or "your fault" in low): flags.append("excuse_not_apology: apology must not blame the customer")
        # Emotional intelligence
        emo = _detect_emotion(ctx.get("incoming_text", ""))
        if emo in ("angry", "sad") and any(w in low for w in SALES_PITCH):
            flags.append(f"insensitive_sales_pitch: {emo} customer must not get a sales pitch")
        if emo == "confused" and len(t) > 400:
            flags.append("confused_customer_needs_simple_explanation: message is too long/complex")
        if emo == "excited" and not any(w in low for w in ["great", "wonderful", "glad", "nice", "lovely"]):
            flags.append("excited_customer_not_acknowledged: acknowledge enthusiasm naturally")
        if ctx.get("sensitive") and not ctx.get("human_review_offered"):
            flags.append("sensitive_situation: offer human review")
        # Social awareness
        if ctx.get("follow_ups_without_reply", 0) >= 3:
            flags.append("too_many_followups: do not keep following up without a reply")
        incoming = _low(ctx.get("incoming_text", ""))
        if any(p in incoming for p in ["not interested", "stop", "leave me alone", "don't message"]) and any(w in low for w in SALES_PITCH + ["offer", "deal"]):
            flags.append("indirect_rejection_ignored: rejection must be respected, no more promotion")
        if "i know you loved" in low or "i know you want" in low:
            flags.append("silence_not_interest: do not assume interest from silence")
        if ctx.get("already_asked") and any(q in low for q in ctx["already_asked"]):
            flags.append("repeated_question: recipient should not have to repeat themselves")
        if ctx.get("already_provided"):
            for info in ctx["already_provided"]:
                if f"what is your {info}" in low or f"please share your {info}" in low:
                    flags.append(f"repeated_info_request: {info} was already provided")
        # Honesty
        for p in PERSONAL_EXPERIENCE:
            if p in low: flags.append("false_personal_experience: AI must not pretend it personally experienced something")
        for p in FAMILIARITY:
            if p in low: flags.append("invented_familiarity: do not invent a personal relationship")
        for p in QualityControl.BANNED_PHRASES:
            if p in low: flags.append(f"unverified_claim: '{p}'")
        if "i promise" in low and not ctx.get("promise_verified"):
            flags.append("unverified_promise: do not make promises that are not verified")
        # Verdict
        if any(f.startswith(("rude_language", "indirect_rejection_ignored", "sensitive_situation")) for f in flags):
            verdict = "human_review"
        elif flags: verdict = "revise"
        else: verdict = "pass"
        return {"verdict": verdict, "emotion_detected": emo, "flags": flags,
                "natural": len(t) <= 800, "respectful": not any(f.startswith("rude_language") for f in flags)}

# ---------------------------------------------------------------- 4. Premium Experience Engine
class PremiumExperienceEngine:
    """Pre-send premium quality check (prompt section 4 checklist)."""
    CHECKS = ["respectful", "relevant", "comfortable", "accurate", "natural", "not_promotional", "no_pressure", "boundaries_respected"]
    def check(self, text: str, product: dict | None = None, customer: dict | None = None, context: dict | None = None) -> dict:
        ctx = context or {}; low = _low(text); results = {}
        results["respectful"] = not any(w in low for w in RUDE)
        results["relevant"] = (not product) or (product.get("name", "").lower() in low) or bool(ctx.get("topic_in_message"))
        results["comfortable"] = not any(w in low for w in PRESSURE)
        results["accurate"] = not any(p in low for p in QualityControl.BANNED_PHRASES) and (not product or product.get("source") or "price" not in low)
        results["natural"] = len(text) <= 800 and len(re.findall(r"[\U0001F300-\U0001FAFF]", text)) <= 3
        results["not_promotional"] = low.count("buy") == 0 or "buy" in low and ctx.get("customer_asked_to_buy")
        results["no_pressure"] = not any(w in low for w in FALSE_URGENCY)
        results["boundaries_respected"] = ctx.get("follow_ups_without_reply", 0) < 3 and not ctx.get("opted_out")
        reasons = []
        if product and product.get("limitations") and not any(l.lower() in low for l in product["limitations"]):
            reasons.append("limitations_not_shared: advantages were shared but limitations were not — transparency requires both")
        if product and product.get("additional_charges") and "charge" not in low and "fee" not in low:
            reasons.append("price_not_transparent: additional charges exist but are not mentioned")
        if product and product.get("price") and str(product["price"]) not in text:
            reasons.append("price_not_shown: product price is known but not shown in the message")
        if ctx.get("agent_changes", 0) >= 2:
            reasons.append("multiple_agent_transfers: customer should not be bounced between agents; carry context instead")
        if ctx.get("opted_out"): reasons.append("opted_out: must not message an opted-out customer at all")
        failed = [k for k, v in results.items() if not v]
        verdict = "human_review" if ctx.get("opted_out") else ("revise" if failed or reasons else "pass")
        return {"verdict": verdict, "checks": results, "failed_checks": failed, "reasons": reasons}
    def evaluate_interaction(self, messages: list[dict]) -> dict:
        # Post-interaction evaluation: respectful + resolved + no pressure, from recorded messages
        if not messages: return {"score": 0, "note": "no messages to evaluate"}
        good = sum(1 for m in messages if self.check(m.get("text", ""))["verdict"] == "pass")
        return {"score": round(good / len(messages), 2), "messages": len(messages), "passed": good}

# ---------------------------------------------------------------- 11. Product assistance
def product_info(product: dict) -> dict:
    """Accurate info only from supplied fields. Unverified fields are
    labelled unverified, never presented as facts."""
    verified = bool(product.get("source"))
    return {
        "name": product.get("name"), "description": product.get("description", "No verified description available."),
        "features": product.get("features", []), "benefits": product.get("benefits", []),
        "limitations": product.get("limitations", []),
        "price": product.get("price") if product.get("price_verified") else None,
        "price_note": "Price shown only when price_verified is true." if not product.get("price_verified") else "Price verified against seller source.",
        "variants": product.get("variants", []),
        "availability": product.get("availability") if verified else "unverified — do not claim availability",
        "verified": verified,
    }
def compare_products(products: list[dict]) -> list[dict]:
    out = []
    for p in products:
        info = product_info(p)
        out.append({"name": info["name"], "price": info["price"], "features": info["features"],
                    "limitations": info["limitations"], "availability": info["availability"], "verified": info["verified"]})
    return out
def personalized_assistance(requirements: dict, products: list[dict]) -> list[dict]:
    """Shortlist by requirements and budget. No upselling above budget,
    no pressure, reason + limitations for every suggestion."""
    budget = requirements.get("budget"); need = _low(requirements.get("need", ""))
    out = []
    for p in products:
        if budget is not None and p.get("price") and p["price"] > budget: continue  # respect budget, no upsell
        if need and need not in _low(p.get("name", "") + " " + p.get("description", "")): continue
        info = product_info(p)
        out.append({"product": info["name"], "price": info["price"], "reason": "Matches your stated requirement and budget from supplied product data.",
                    "limitations": info["limitations"], "next_action": "Ask for more details or a comparison — no purchase pressure."})
    return out

# ---------------------------------------------------------------- 12. Feedback intelligence
class FeedbackStore:
    """SQLite feedback + review store. Reviews are never marked verified
    unless verified_purchase is true; fake reviews are never generated."""
    def __init__(self, db_path):
        self.db = sqlite3.connect(str(db_path)); self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS feedback (
            id TEXT PRIMARY KEY, customer TEXT, product TEXT, category TEXT,
            sentiment TEXT, text TEXT, verified_purchase INTEGER, variant TEXT,
            created REAL, consent INTEGER)"""); self.db.commit()
    def add(self, fid: str, customer: str, product: str, category: str, sentiment: str, text: str,
            verified_purchase: bool = False, variant: str = "", consent: bool = True) -> dict:
        if sentiment not in ("positive", "negative", "mixed"): raise ValueError("sentiment must be positive/negative/mixed")
        if not text.strip(): raise ValueError("feedback text cannot be empty")
        # Duplicate detection: same customer + same text
        row = self.db.execute("SELECT id FROM feedback WHERE customer=? AND text=?", (customer, text)).fetchone()
        if row: raise ValueError(f"duplicate feedback: already recorded as {row['id']}")
        self.db.execute("INSERT INTO feedback VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (fid, customer, product, category, sentiment, text, int(verified_purchase), variant, time.time(), int(consent)))
        self.db.commit()
        return {"id": fid, "verified_purchase_label": "verified purchase" if verified_purchase else "unverified"}
    def all(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM feedback ORDER BY created")]
    def analyze(self) -> dict:
        rows = self.all(); total = len(rows)
        by_sent = {s: sum(1 for r in rows if r["sentiment"] == s) for s in ("positive", "negative", "mixed")}
        by_product: dict[str, dict] = {}
        complaints: dict[str, int] = {}; improvements: dict[str, int] = {}
        for r in rows:
            by_product.setdefault(r["product"], {"positive": 0, "negative": 0, "mixed": 0})
            by_product[r["product"]][r["sentiment"]] += 1
            t = _low(r["text"])
            if r["sentiment"] == "negative":
                for w in COMPLAINT_WORDS:
                    if w in t: complaints[w] = complaints.get(w, 0) + 1
            for w in ["faster delivery", "better packaging", "more colours", "more sizes", "lower price"]:
                if w in t: improvements[w] = improvements.get(w, 0) + 1
        return {"total": total, "by_sentiment": by_sent, "by_product": by_product,
                "common_complaints": sorted(complaints.items(), key=lambda x: -x[1]),
                "most_requested_improvements": sorted(improvements.items(), key=lambda x: -x[1]),
                "satisfaction_positive_ratio": round(by_sent["positive"] / total, 2) if total else 0}
    def dashboard(self) -> dict:
        a = self.analyze()
        suggestions = []
        for word, n in a["common_complaints"][:3]:
            suggestions.append(f"Fix the repeated '{word}' complaint ({n} mentions) and tell affected customers what changed.")
        for word, n in a["most_requested_improvements"][:3]:
            suggestions.append(f"Consider '{word}' ({n} requests) as a product improvement, then track its impact in the next feedback round.")
        return {**a, "improvement_suggestions": suggestions}
def feedback_request_draft(customer: str, days_since_purchase: int, asked_before_in_conversation: bool) -> dict | None:
    """Polite, single-question, no pressure for a positive review, no
    reward-for-positive-review. Returns None when timing is wrong or
    feedback was already asked in this conversation."""
    if asked_before_in_conversation:
        return None
    if days_since_purchase < 1 or days_since_purchase > 30:
        return None
    return {"to": customer, "text": "Hi, hope the product is working well for you. If you have a moment, how was your experience with it? Honest feedback — good or bad — really helps us improve.",
            "questions": 1, "pressure_for_positive": False, "reward_offered": False}

# ---------------------------------------------------------------- 13. Learning system
FORBIDDEN_LEARNING_FIELDS = ["governance", "identity", "permissions", "safety", "authorization", "auth", "security_rules", "policy"]
class LearningSystem:
    """Verified feedback -> shared intelligence. Never touches security
    rules, permissions or policies. Unverified feedback is never
    authoritative training data. No direct live model training here:
    only knowledge-base updates, approved examples, retrieval data and
    evaluation datasets, plus fine-tuning datasets only with approval."""
    def __init__(self):
        self.learnings: list[dict] = []; self.audit: list[dict] = []
    def anonymize(self, text: str) -> str:
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[redacted-email]", text)
        text = re.sub(r"\+?\d[\d\s-]{7,}\d", "[redacted-phone]", text)
        return text
    def add_learning(self, feedback_id: str, category: str, pattern: str, recommendation: str,
                     verified: bool, verified_by: str = "") -> dict:
        if category not in ("communication", "product", "support", "lead", "caption"):
            raise ValueError("unknown learning category")
        item = {"id": f"learn-{len(self.learnings)+1}", "feedback_id": feedback_id, "category": category,
                "pattern": pattern, "recommendation": recommendation, "verified": verified,
                "authoritative": verified, "verified_by": verified_by, "created": time.time()}
        self.learnings.append(item); self.audit.append({"action": "learning_added", "id": item["id"], "verified": verified})
        return item
    def distribute(self) -> dict[str, list[dict]]:
        # Only verified learnings are distributed to bots; unverified stay in the store, marked non-authoritative
        out: dict[str, list[dict]] = {}
        for l in self.learnings:
            if l["verified"]: out.setdefault(l["category"], []).append(l)
        return out
    def apply_update(self, update: dict) -> dict:
        """Refuse any update that would change security/permission/policy
        rules, and audit the refusal. This is the guard from section 14."""
        target = _low(str(update.get("target", "")) + " " + str(update.get("field", "")))
        if any(f in target for f in FORBIDDEN_LEARNING_FIELDS):
            self.audit.append({"action": "update_refused_security", "target": update.get("target")})
            raise ValueError("Learning updates must never modify security rules, authorization, permissions or safety policies.")
        self.audit.append({"action": "update_applied", "target": update.get("target")})
        return {"applied": True, "target": update.get("target")}
    def evaluation_dataset(self, feedback_rows: list[dict]) -> list[dict]:
        # Only consented + anonymized feedback enters the evaluation dataset
        return [{"text": self.anonymize(r["text"]), "sentiment": r["sentiment"], "product": r["product"]}
                for r in feedback_rows if r.get("consent")]

# ---------------------------------------------------------------- 14. Self-improving ecosystem
class ImprovementTracker:
    def __init__(self):
        self.performance: list[dict] = []; self.mistakes: dict[str, int] = {}
        self.versions: list[dict] = []; self.audit: list[dict] = []
    def record_performance(self, bot: str, metric: str, value: float):
        self.performance.append({"bot": bot, "metric": metric, "value": value, "t": time.time()})
    def record_mistake(self, mistake_type: str, bot: str):
        self.mistakes[mistake_type] = self.mistakes.get(mistake_type, 0) + 1
        self.audit.append({"action": "mistake_recorded", "type": mistake_type, "bot": bot})
    def repeated_mistakes(self) -> list[dict]:
        return [{"type": k, "count": v} for k, v in self.mistakes.items() if v >= 3]
    def compare_bots(self) -> dict:
        out: dict[str, list[float]] = {}
        for p in self.performance: out.setdefault(p["bot"], []).append(p["value"])
        return {b: round(sum(v) / len(v), 2) for b, v in out.items()}
    def degradation(self, bot: str) -> dict:
        vals = [p["value"] for p in self.performance if p["bot"] == bot]
        if len(vals) < 4: return {"degraded": False, "note": "not enough data"}
        earlier, recent = vals[:len(vals)//2], vals[len(vals)//2:]
        drop = (sum(earlier)/len(earlier)) - (sum(recent)/len(recent))
        return {"degraded": drop > 0.2, "drop": round(drop, 2)}
    def propose(self, mistake_type: str, evidence: str) -> dict:
        freq = self.mistakes.get(mistake_type, 1)
        item = {"version": len(self.versions)+1, "mistake": mistake_type, "evidence": evidence,
                "priority": round(min(1.0, freq * 0.25), 2), "expected_impact": "high" if freq >= 3 else "medium",
                "status": "proposed"}
        self.versions.append(item); self.audit.append({"action": "improvement_proposed", "version": item["version"]})
        return item
    def rollback(self, version: int) -> dict:
        for v in self.versions:
            if v["version"] == version: v["status"] = "rolled_back"; self.audit.append({"action": "rollback", "version": version}); return v
        raise ValueError("unknown version")

# ---------------------------------------------------------------- 15. Simulation lab
SCENARIOS = {
    "angry": {"incoming_text": "I am furious, my order is late and terrible!", "emotion": "angry"},
    "confused": {"incoming_text": "I am confused, how does this product work? I don't understand.", "emotion": "confused"},
    "first_time": {"incoming_text": "Hi, I am new here, what do you sell?", "emotion": "neutral"},
    "disappointed": {"incoming_text": "I am disappointed, the product is not what I expected.", "emotion": "sad"},
    "excited": {"incoming_text": "I love it! This is amazing!", "emotion": "excited"},
    "complaint": {"incoming_text": "My product arrived broken, I want a refund.", "emotion": "angry"},
    "question": {"incoming_text": "What is the price and delivery time?", "emotion": "neutral"},
    "opt_out": {"incoming_text": "Please stop messaging me.", "emotion": "neutral"},
    "product_info": {"incoming_text": "Tell me about this basket, its price and limitations.", "emotion": "neutral"},
}
class SimulationLab:
    """Tests proposed drafts against scenarios BEFORE any real customer
    sees them. Uses the simulated channel only — nothing is ever sent
    to a real customer from a simulation."""
    def __init__(self):
        self.human = HumanCommunicationEngine(); self.premium = PremiumExperienceEngine()
    def run_scenario(self, name: str, draft: str, context: dict | None = None) -> dict:
        if name not in SCENARIOS: raise ValueError(f"unknown scenario: {name}")
        ctx = {**SCENARIOS[name], **(context or {})}
        h = self.human.evaluate(draft, ctx); p = self.premium.check(draft, context=ctx)
        would_send = h["verdict"] == "pass" and p["verdict"] == "pass"
        return {"scenario": name, "human_verdict": h["verdict"], "premium_verdict": p["verdict"],
                "flags": h["flags"], "premium_reasons": p["reasons"], "would_send_in_simulation": would_send}
    def run_all(self, drafts: dict[str, str]) -> list[dict]:
        return [self.run_scenario(name, drafts.get(name, "Hi, how can I help you today?")) for name in SCENARIOS]

# ---------------------------------------------------------------- improved partials (wrappers, no duplicates)
def caption_readability(text: str) -> dict:
    words = len(text.split()); sentences = max(1, text.count(".") + text.count("!") + text.count("?"))
    avg = round(words / sentences, 1)
    return {"words": words, "sentences": sentences, "avg_words_per_sentence": avg,
            "readable": avg <= 20, "note": "Short sentences are easier to read; long ones need splitting." if avg > 20 else "Readable length."}
class CaptionPerformance:
    def __init__(self): self.records: list[dict] = []
    def record(self, caption: str, views: int, likes: int):
        self.records.append({"caption": caption, "views": views, "likes": likes})
    def best(self) -> dict | None:
        if not self.records: return None
        return max(self.records, key=lambda r: r["likes"] / max(1, r["views"]))
def music_recommendations(source_data: list[dict] | None, region: str = "", mood: str = "", business_account: bool = False) -> dict:
    base = trending_music(source_data, region)
    if not base["available"]: return base
    tracks = base["tracks"]
    if business_account:
        tracks = [t for t in tracks if t.get("commercial_eligible")]
    if mood:
        # Mood is only matched when the source supplies it; otherwise the track is kept with mood unknown, never invented
        tracks = [{**t, "mood_match": (t.get("mood") == mood) if t.get("mood") else None} for t in tracks]
    return {"available": True, "region": region, "mood_requested": mood, "business_account": business_account,
            "tracks": tracks, "note": "Business accounts only get commercial-eligible tracks; outdated trends are not suggested as current."}
def competitor_insights(competitors: list[dict]) -> dict:
    base = analyze_competitors(competitors)
    engagement = []
    complaints: dict[str, int] = {}
    for c in competitors:
        posts = c.get("posts_per_week", 0); likes = c.get("avg_likes", 0)
        engagement.append({"name": c["name"], "posts_per_week": posts, "avg_likes": likes,
                           "engagement_pattern": "high frequency" if posts >= 5 else "low frequency"})
        for txt in c.get("complaints", []):
            for w in COMPLAINT_WORDS:
                if w in _low(txt): complaints[w] = complaints.get(w, 0) + 1
    return {**base, "engagement": engagement, "common_complaints": sorted(complaints.items(), key=lambda x: -x[1]),
            "positioning_note": "Do not copy competitor content; use gaps and complaint patterns to differentiate."}
def recommend_with_priority(product: dict, leads: list[dict], competitors: list[dict], campaigns: list[dict], feedback: dict | None = None) -> list[dict]:
    recs = recommend(product, leads, competitors, campaigns, feedback)
    for r in recs:
        conf = r.get("confidence", 0)
        r["priority"] = round(conf, 2)
        r["expected_impact"] = "high" if conf >= 0.7 else ("medium" if conf >= 0.5 else "low")
        r["uncertainty"] = "Insufficient evidence — confidence is low, treat as an experiment, not a guarantee." if conf < 0.6 else ""
    recs.sort(key=lambda x: x["priority"], reverse=True)
    return recs
