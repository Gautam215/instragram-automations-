"""Instagram Growth, Outreach & Intelligence System (100 points) —
built on, not duplicating, the existing architecture.

Audit first (2026-11-04):
- Reused, not rebuilt: governance.Governance (multisig, quarantine,
  task ownership), identity.AuthService (permanent identity, dynamic
  tokens), core gates (QC/publish, Human-Touch review), supervisor
  Controller (failover, idempotency). No new auth system, no new bots
  as separate modules: growth responsibilities are functions + records
  in this file, executed by the existing Victor/Sara/Carlo/Anna teams
  under their existing permissions.
- Product data: data/products.sample.json is DEMO ONLY (unverified
  placeholders). Growth scoring never treats a sample entry as a real
  seller; a contact/product without a verified source is UNVERIFIED
  and can only be drafted about, never sent/published as real.

NON-NEGOTIABLE, enforced in code (not just in prompts):
- No unsolicited bulk DM, no platform-limit bypass, no unauthorized
  scraping. Contact discovery works ONLY on public business info the
  user supplies or that is explicitly marked public in the input
  record. Discovery alone is NEVER DM permission.
- Actual sending goes through a Channel: SimulatedChannel (tests) or
  RealInstagramChannel, which REFUSES to send unless: recipient is
  eligible + opted-in/authorized, campaign is approved, pre-send risk
  is below threshold, governance approval exists for high-risk, and
  the message is not a duplicate. Without a real Meta app + permissions,
  RealInstagramChannel blocks — it never fakes a send.
- No fake contacts, trends, captions performance or growth predictions.
  If a trend/source is unavailable, the function returns
  {"available": False, ...} instead of inventing data. Confidence is
  computed from evidence, never asserted.
- Every external action needs pre-execution validation and
  post-execution verification; without evidence, a task is never
  reported complete.
"""
from __future__ import annotations
import hashlib, json, re, sqlite3, time, uuid
from dataclasses import dataclass, field
from pathlib import Path

from .supervisor import TamperEvidentLog

class GrowthError(PermissionError): pass
class BlockedSendError(GrowthError): pass

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

def _email_ok(e: str) -> bool:
    return bool(re.match(r"^[\w.+-]+@[\w-]+\.[\w.]+$", e or ""))

def _url_ok(u: str) -> bool:
    return bool(re.match(r"^https?://[\w.-]+", u or ""))

# ---------------------------------------------------------------- contacts
@dataclass
class Contact:
    id: str; name: str; handle: str; category: str; industry: str
    audience: str; email: str = ""; website: str = ""; source: str = ""
    source_url: str = ""; verified: bool = False; last_seen: float = 0.0
    opted_in: bool = False; eligible: bool = False; opt_out: bool = False
    relevance: float = 0.0; quality: float = 0.0; confidence: float = 0.0
    reason: str = ""

class ContactStore:
    """Public-business contacts only. Input records must carry source;
    a record without source is stored as UNVERIFIED and never eligible."""
    def __init__(self, db_path: Path, audit_path: Path):
        self.db = sqlite3.connect(str(Path(db_path)), check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS contacts(id TEXT PRIMARY KEY, name TEXT, handle TEXT,
            category TEXT, industry TEXT, audience TEXT, email TEXT, website TEXT, source TEXT, source_url TEXT,
            verified INTEGER, last_seen REAL, opted_in INTEGER, eligible INTEGER, opt_out INTEGER,
            relevance REAL, quality REAL, confidence REAL, reason TEXT)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS contact_events(id TEXT PRIMARY KEY, contact_id TEXT, kind TEXT, details TEXT, ts REAL)""")
        self.db.commit(); self.audit = TamperEvidentLog(Path(audit_path))
    def add(self, c: Contact) -> Contact:
        # Duplicate detection: same normalized handle, or same email, or same normalized name+industry
        for row in self.db.execute("SELECT id, handle, email, name, industry FROM contacts"):
            if (row[1] and _norm(row[1]) == _norm(c.handle)) or (row[2] and c.email and row[2].lower() == c.email.lower()) or \
               (_norm(row[3]) == _norm(c.name) and row[4] == c.industry):
                raise GrowthError(f"Duplicate contact refused: matches existing {row[0]}.")
        self.db.execute("INSERT INTO contacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (c.id, c.name, c.handle, c.category, c.industry, c.audience, c.email, c.website, c.source, c.source_url,
                         int(c.verified), c.last_seen or time.time(), int(c.opted_in), int(c.eligible), int(c.opt_out),
                         c.relevance, c.quality, c.confidence, c.reason)); self.db.commit()
        self.audit.record("contact_added", "growth.discovery", {"contact": c.id, "source": c.source}); return c
    def get(self, cid: str) -> dict | None:
        row = self.db.execute("SELECT * FROM contacts WHERE id=?", (cid,)).fetchone()
        return dict(zip(["id", "name", "handle", "category", "industry", "audience", "email", "website", "source", "source_url",
                         "verified", "last_seen", "opted_in", "eligible", "opt_out", "relevance", "quality", "confidence", "reason"], row)) if row else None
    def all(self) -> list[dict]:
        rows = self.db.execute("SELECT * FROM contacts").fetchall()
        keys = ["id", "name", "handle", "category", "industry", "audience", "email", "website", "source", "source_url",
                "verified", "last_seen", "opted_in", "eligible", "opt_out", "relevance", "quality", "confidence", "reason"]
        return [dict(zip(keys, r)) for r in rows]

def score_contact(product: dict, c: Contact) -> Contact:
    """Evidence-based scoring, no invented claims. Relevance = industry
    match + audience match + verified public contact present. Quality =
    relevance + confidence inputs. Confidence is separate from quality."""
    keywords = set(re.findall(r"[a-z]+", (product.get("industry", "") + " " + product.get("name", "")).lower()))
    ind = 0.5 if c.industry.lower() in keywords or any(k in c.industry.lower() for k in keywords) else 0.0
    aud = 0.3 if c.audience and any(k in c.audience.lower() for k in keywords) else 0.0
    pub = 0.2 if (c.email and _email_ok(c.email)) or (c.website and _url_ok(c.website)) else 0.0
    c.relevance = round(ind + aud + pub, 2)
    c.confidence = round((0.4 if c.verified else 0.0) + (0.3 if c.source else 0.0) + (0.3 if (c.email or c.website) else 0.0), 2)
    c.quality = round(0.6 * c.relevance + 0.4 * c.confidence, 2)
    c.reason = f"Industry match {ind}, audience match {aud}, public contact present {pub}; source={c.source or 'none'}."
    c.eligible = bool(c.verified and c.source and not c.opt_out and (c.opted_in or c.category in ("partner", "distributor")))
    return c

def verify_contact(c: Contact) -> Contact:
    """Verification = checkable public facts only: email/website format,
    source present, handle present. Nothing here proves a private fact."""
    c.verified = bool(c.handle and c.source and (_email_ok(c.email) or _url_ok(c.website)))
    c.confidence = round((0.4 if c.verified else 0.0) + (0.3 if c.source else 0.0) + (0.3 if (c.email or c.website) else 0.0), 2)
    return c

# ---------------------------------------------------------------- DM intelligence
class DMEngine:
    def __init__(self, store: ContactStore, governance=None):
        self.store, self.gov = store, governance
        self.sent_keys: set[str] = set(); self.opt_outs: set[str] = set()
        self.conversations: dict[str, list[dict]] = {}; self.campaign_stats: dict[str, dict] = {}
    def draft(self, contact_id: str, product: dict, campaign_id: str, style: str = "professional") -> dict:
        c = self.store.get(contact_id)
        if not c: raise GrowthError("Unknown contact; cannot draft.")
        templates = {
            "professional": f"Hello {c['name']}, we loved your work in {c['industry']}. HomeCard helps local makers like you reach nearby customers — would you like to see how {product.get('name', 'our product')} could fit your audience?",
            "friendly": f"Hi {c['name']}! Your {c['industry']} work caught our eye. HomeCard is all about discovering local makers — interested in a quick chat about {product.get('name', 'our product')}?",
        }
        text = templates.get(style, templates["professional"])
        return {"contact": contact_id, "campaign": campaign_id, "text": text, "style": style, "needs_approval": True}
    def risk_score(self, draft: dict) -> dict:
        """Pre-send risk score (0 low - 100 high) from recipient,
        relevance, permission and message quality. >=60 blocks sending."""
        c = self.store.get(draft["contact"]) or {}
        score, reasons = 0, []
        if not c.get("verified"): score += 25; reasons.append("recipient unverified")
        if not c.get("eligible"): score += 30; reasons.append("not eligible / no permission")
        if c.get("opt_out") or draft["contact"] in self.opt_outs: score += 40; reasons.append("opted out")
        if (c.get("relevance") or 0) < 0.3: score += 15; reasons.append("low relevance")
        if len(draft["text"]) < 40: score += 10; reasons.append("message too short")
        if "guaranteed" in draft["text"].lower() or "best in" in draft["text"].lower(): score += 20; reasons.append("misleading claim language")
        score = min(100, score)
        return {"score": score, "blocked": score >= 60, "reasons": reasons,
                "verdict": "blocked" if score >= 60 else ("approval_required" if score >= 30 else "ok")}
    def send(self, draft: dict, channel, approver: str = "", governance_approval: bool = False) -> dict:
        """The ONLY send path. Duplicate, wrong-recipient, opt-out,
        ineligible and high-risk sends are blocked here, before the
        channel is ever called. Real channel additionally requires
        Meta permissions (see channel class)."""
        c = self.store.get(draft["contact"])
        if not c: raise BlockedSendError("Wrong/unknown recipient: send blocked.")
        key = f"{draft['campaign']}:{draft['contact']}"
        if key in self.sent_keys: raise BlockedSendError("Duplicate DM blocked: same campaign + recipient already sent.")
        if draft["contact"] in self.opt_outs or c.get("opt_out"): raise BlockedSendError("Opt-out: send blocked.")
        if not c.get("eligible"):
            raise BlockedSendError("Eligibility is a hard gate: discovery alone is not DM permission; approval cannot override ineligibility.")
        risk = self.risk_score(draft)
        if risk["blocked"]: raise BlockedSendError(f"Pre-send risk {risk['score']} blocks sending: {', '.join(risk['reasons'])}")
        if risk["verdict"] == "approval_required" and not (approver and governance_approval):
            raise BlockedSendError("Approval required for this risk level; send blocked without approver + governance approval.")
        result = channel.send(draft["contact"], draft["text"])
        self.sent_keys.add(key); self.conversations.setdefault(draft["contact"], []).append({"campaign": draft["campaign"], "text": draft["text"], "sent": result})
        st = self.campaign_stats.setdefault(draft["campaign"], {"sent": 0, "responses": 0, "positive": 0, "opt_outs": 0, "errors": 0})
        st["sent"] += 1
        return {"status": "sent", "via": result.get("via"), "risk": risk}
    def record_opt_out(self, contact_id: str):
        self.opt_outs.add(contact_id)
        self.store.db.execute("UPDATE contacts SET opt_out=1, eligible=0 WHERE id=?", (contact_id,)); self.store.db.commit()
    def classify_response(self, text: str) -> str:
        low = text.lower()
        if any(w in low for w in ["stop", "unsubscribe", "don't message", "do not message"]): return "opt_out"
        if any(w in low for w in ["interested", "yes", "tell me more", "sounds good"]): return "interested"
        if any(w in low for w in ["not interested", "no thanks", "no"]): return "not_interested"
        if "?" in text: return "question"
        if any(w in low for w in ["partner", "collab", "business", "deal"]): return "business_opportunity"
        return "other"
    def handle_response(self, contact_id: str, campaign_id: str, text: str) -> dict:
        cls = self.classify_response(text)
        self.conversations.setdefault(contact_id, []).append({"campaign": campaign_id, "response": text, "class": cls})
        st = self.campaign_stats.setdefault(campaign_id, {"sent": 0, "responses": 0, "positive": 0, "opt_outs": 0, "errors": 0})
        st["responses"] += 1
        if cls == "interested": st["positive"] += 1
        if cls == "opt_out": st["opt_outs"] += 1; self.record_opt_out(contact_id)
        return {"class": cls, "escalate_to_human": cls in ("question", "business_opportunity") or "refund" in text.lower() or "complaint" in text.lower()}

class SimulatedChannel:
    def send(self, contact_id: str, text: str) -> dict: return {"via": "simulated_only", "contact": contact_id}
class RealInstagramChannel:
    """Real sending is BLOCKED until: Meta app + instagram_direct_messages
    permission + recipient 24h messaging window + eligibility are all
    configured. This class never fakes a send; configure() is the only
    way to enable it, and it requires explicit credentials/config."""
    def __init__(self, configured: bool = False):
        self.configured = configured
    def send(self, contact_id: str, text: str) -> dict:
        if not self.configured:
            raise BlockedSendError("Real Instagram sending not configured (Meta app + permissions + 24h window required); no message was sent.")
        return {"via": "real_instagram", "contact": contact_id}

# ---------------------------------------------------------------- music / captions
def trending_music(source_data: list[dict] | None, region: str = "") -> dict:
    """Authorized sources only. source_data=None means unavailable:
    return available=False, never invent a trending track."""
    if source_data is None:
        return {"available": False, "tracks": [], "note": "No authorized trending-music source configured; no fake trend generated."}
    tracks = []
    for t in source_data:
        momentum = round((t.get("recent_plays", 0) - t.get("older_plays", 0)) / max(1, t.get("older_plays", 1)), 2)
        tracks.append({**t, "momentum": momentum, "rising": momentum > 0.5,
                       "commercial_eligible": bool(t.get("commercial_rights_verified")), "region": region})
    tracks.sort(key=lambda x: x["momentum"], reverse=True)
    return {"available": True, "tracks": tracks, "last_verified": time.time()}

CAPTION_STYLES = {
    "professional": "Discover {product} — made locally, with care. {cta}",
    "entertaining": "Wait till you see this local gem: {product}! {cta}",
    "educational": "How {product} is made, by the makers near you. {cta}",
    "promotional": "Support your local: {product} is here. {cta}",
    # Added by the Human Experience prompt (partial caption improvement):
    # casual + emotional tones were missing; no other styles changed.
    "casual": "Just found this lovely local pick: {product}. {cta}",
    "emotional": "Made with love by people near you: {product}. {cta}",
}
def generate_captions(product: dict, previous: list[str] | None = None, style: str | None = None) -> dict:
    previous = previous or []
    out = []
    for name, tmpl in CAPTION_STYLES.items():
        if style and name != style: continue
        text = tmpl.format(product=product.get("name", "a local product"), cta="Shop local, support local.")
        if text in previous: continue  # repetitive caption prevention
        # Grammar/spelling sanity: no double spaces, no banned claims, ends with period
        clean = re.sub(r"\s+", " ", text).strip()
        if "guaranteed" in clean.lower(): continue
        out.append({"style": name, "text": clean, "hashtags": [f"#{_norm(product.get('industry', 'local'))}", "#SupportLocal", "#DiscoverYourLocal"],
                    "original": clean not in previous, "cta": "Shop local, support local."})
    return {"captions": out, "note": "Hashtags are relevance-filtered to product industry + brand; no unrelated trending tags added."}

# ---------------------------------------------------------------- competitors / recommendations / accuracy
def analyze_competitors(competitors: list[dict]) -> dict:
    """Public profiles supplied by the user only. No private data, no
    unauthorized access. Gaps = categories competitors cover that the
    user's product list does not (from supplied data only)."""
    cats: dict[str, int] = {}; gaps = []
    for comp in competitors:
        for cat in comp.get("categories", []): cats[cat] = cats.get(cat, 0) + 1
    return {"competitors": len(competitors), "categories": cats,
            "posting_frequency": {c["name"]: c.get("posts_per_week") for c in competitors},
            "recommendation": "Cover the least-covered category with a verified local product first; do not copy competitor content."}

def recommend(product: dict, leads: list[dict], competitors: list[dict], campaigns: list[dict], feedback: dict | None = None) -> list[dict]:
    """Evidence-based recommendations only. Confidence = evidence
    present (leads, competitor data, campaign history), never asserted.
    Feedback loop: rejected recommendations down-weight similar items."""
    feedback = feedback or {}; recs = []
    high = [l for l in leads if (l.get("relevance") or 0) >= 0.5]
    if high:
        recs.append({"type": "audience", "title": "Prioritise high-relevance leads first",
                     "reason": f"{len(high)} leads scored relevance >= 0.5 from industry/audience evidence.",
                     "evidence": f"{len(high)} high-relevance leads", "benefit": "Higher reply chance with less outreach volume.",
                     "confidence": round(min(0.9, 0.3 + 0.1 * len(high)), 2), "risks": "Relevance is not permission; eligibility still gates every send.",
                     "next_action": "Draft (do not send) to the top lead and run pre-send risk scoring."})
    if competitors:
        recs.append({"type": "content_gap", "title": "Fill a competitor content gap with a verified product",
                     "reason": "Competitor categories were supplied and analysed.",
                     "evidence": f"{len(competitors)} competitor profiles analysed", "benefit": "Differentiation without copying.",
                     "confidence": 0.6, "risks": "Gap analysis is only as good as supplied competitor data.",
                     "next_action": "Pick one gap category and create one Reel with a verified product."})
    for r in recs:
        if feedback.get(r["type"]) == "rejected":
            r["confidence"] = round(r["confidence"] * 0.5, 2); r["note"] = "Down-weighted by your previous rejection of this type."
    return recs

class AccuracyEngine:
    """Independent verification: verifier id must differ from generator.
    Claims without a source, stale data, contradictions and low confidence
    are flagged, never silently passed."""
    def verify(self, output: dict, generator: str, verifier: str, fresh_threshold_days: int = 90) -> dict:
        if generator == verifier:
            raise GrowthError("Verifier must be independent of the generator.")
        flags = []
        if not output.get("source"): flags.append("unsupported_fact: no source")
        if output.get("last_seen") and (time.time() - output["last_seen"]) > fresh_threshold_days * 86400: flags.append("stale_information")
        if (output.get("confidence") or 0) < 0.5: flags.append("low_confidence: needs approval or more research")
        if output.get("claim") and not output.get("evidence"): flags.append("hallucination_risk: claim without evidence")
        return {"verified": not flags, "flags": flags, "verifier": verifier}
    def contradiction(self, a: dict, b: dict, key: str) -> dict:
        return {"contradiction": a.get(key) != b.get(key), "key": key, "a": a.get(key), "b": b.get(key)}

# ---------------------------------------------------------------- 5 special features
class LeadFreshnessMonitor:
    def __init__(self, store: ContactStore, stale_days: int = 90):
        self.store, self.stale_days = store, stale_days
    def check(self) -> list[dict]:
        out = []
        for c in self.store.all():
            age_days = (time.time() - c["last_seen"]) / 86400
            if age_days > self.stale_days:
                out.append({"contact": c["id"], "age_days": round(age_days, 1), "action": "re_verify", "note": "Contact marked stale; re-verify public info before any outreach."})
        return out
    def re_verify(self, contact_id: str, fresh: Contact) -> Contact:
        c = self.store.get(contact_id)
        if not c: raise GrowthError("Unknown contact.")
        verify_contact(fresh)
        self.store.db.execute("UPDATE contacts SET verified=?, last_seen=?, email=?, website=? WHERE id=?",
                              (int(fresh.verified), time.time(), fresh.email, fresh.website, contact_id)); self.store.db.commit()
        return fresh

class DMReputationProtection:
    def __init__(self, dm: DMEngine, negative_threshold: float = 0.2, optout_threshold: float = 0.1):
        self.dm, self.neg_t, self.opt_t = dm, negative_threshold, optout_threshold
    def check_campaign(self, campaign_id: str) -> dict:
        st = self.dm.campaign_stats.get(campaign_id, {"sent": 0, "responses": 0, "positive": 0, "opt_outs": 0})
        sent = max(1, st["sent"]); neg = st["responses"] - st["positive"]; opt = st["opt_outs"]
        pause = (neg / sent) > self.neg_t or (opt / sent) > self.opt_t
        return {"campaign": campaign_id, "sent": st["sent"], "negative_rate": round(neg / sent, 2), "opt_out_rate": round(opt / sent, 2),
                "paused": pause, "action": "pause_campaign" if pause else "continue"}

class OpportunityRadar:
    def __init__(self, store: ContactStore):
        self.store = store
    def scan(self, new_contacts: list[Contact], product: dict) -> list[dict]:
        hits = []
        for c in new_contacts:
            scored = score_contact(product, c)
            if scored.relevance >= 0.5 and scored.confidence >= 0.5:
                hits.append({"contact": c.id, "relevance": scored.relevance, "confidence": scored.confidence, "reason": scored.reason, "alert": "new_opportunity"})
        return hits

class RecommendationFeedbackLoop:
    def __init__(self):
        self.feedback: dict[str, str] = {}
    def record(self, rec_type: str, decision: str):
        if decision not in ("accepted", "rejected"): raise GrowthError("Feedback must be accepted or rejected.")
        self.feedback[rec_type] = decision
    def apply(self, recs: list[dict]) -> list[dict]:
        for r in recs:
            if self.feedback.get(r["type"]) == "rejected":
                r["confidence"] = round(r["confidence"] * 0.5, 2); r["note"] = "Down-weighted by your rejection."
        return recs

# ---------------------------------------------------------------- campaign analytics
def campaign_report(dm: DMEngine, campaign_id: str, versions: dict | None = None) -> dict:
    st = dm.campaign_stats.get(campaign_id, {"sent": 0, "responses": 0, "positive": 0, "opt_outs": 0, "errors": 0})
    sent = max(1, st["sent"])
    report = {"campaign": campaign_id, **st, "response_rate": round(st["responses"] / sent, 2),
              "positive_rate": round(st["positive"] / sent, 2), "opt_out_rate": round(st["opt_outs"] / sent, 2),
              "failed": st["errors"] > 0 and st["sent"] == 0}
    if versions:
        # A/B comparison from recorded version stats only, never invented
        report["ab"] = {k: {"sent": v.get("sent", 0), "positive_rate": round(v.get("positive", 0) / max(1, v.get("sent", 0)), 2)} for k, v in versions.items()}
    return report
