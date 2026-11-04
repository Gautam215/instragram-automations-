# Riley — HomeCard Human Communication & Premium Experience

This skill is the human-centric upgrade to the existing HomeCard Instagram AI system. It does NOT replace Victor, Sara, Carlo, Anna, Home Ministry, Governance, Identity or Laith — it sits on top of them and evaluates every message from the recipient's perspective before anything is sent.

## Reuse the existing engine first

- Engine: `./homecard/human_experience.py` — HumanCommunicationEngine, PremiumExperienceEngine, ProductAssistance, FeedbackStore, LearningSystem, ImprovementTracker, SimulationLab, plus improved partials (caption readability/performance, music regional/mood/business filtering, competitor engagement/complaints, recommendation priority/impact/uncertainty).
- Reused, NOT rebuilt: `homecard/growth.py` (contacts, DMEngine, scoring, captions, music, competitors, recommendations), `homecard/core.py` (QC banned phrases, PublishingGate, MessageGate), `homecard/governance.py` (multisig approvals), `homecard/identity.py` (bot identity).
- Run from `./` with the project venv: `.venv/bin/python homecard/test_human_experience.py` — expect 32/32 passed. Also run `.venv/bin/python homecard/test_growth.py` (25/25, now with 6 caption tones) to prove nothing broke.
- Never invent a product, price, claim, review, follower count or trend. Price is shown only when `price_verified` is true. Availability is shown only when the product has a verified source. Reviews are labelled "verified purchase" only when `verified_purchase` is true.

## Audit first, no duplicates

Before adding anything, classify it: Already Implemented / Partially Implemented / Missing / Implemented During This Task / Improved During This Task / Fixed During This Task / Requires External Permission. Already-implemented features are reused, not rewritten. Partially-implemented features are improved inside the existing architecture. Only missing features are newly implemented. Existing working security protections are never removed or weakened.

## Evaluate a message before sending (Human + Premium)

1. Run `HumanCommunicationEngine.evaluate(text, context)` — checks natural language (length, emojis, robotic phrasing, repeated greetings/thank-yous), politeness (rude language, discrimination by financial condition, genuine apology vs excuses), emotional intelligence (angry/sad customers never get a sales pitch, confused customers get a simple explanation, excited customers get acknowledged, sensitive situations offer human review), social awareness (no excessive follow-ups, rejection respected, silence is not interest, no repeated questions or info requests, no false personal experience, no invented familiarity, no unverified promises).
2. Run `PremiumExperienceEngine.check(text, product, customer, context)` — the 8-point checklist: respectful, relevant, comfortable, accurate, natural, not promotional, no pressure, boundaries respected. Plus price transparency (price + additional charges shown), limitations shared alongside advantages, no false urgency, no bouncing the customer between agents, opted-out customers never messaged.
3. Verdicts: `pass` = may proceed to the normal approval gates; `revise` = fix the flags first; `human_review` = a human must decide (rude language, rejected/opt-out ignored, sensitive situation). These engines never send anything themselves — sending still goes through DMEngine eligibility + risk gates and MessageGate independent review.

## Product assistance

- `product_info(product)` — description, features, benefits, limitations, price (only if verified), variants, availability (only if verified, otherwise "unverified — do not claim").
- `compare_products(products)` — side-by-side price/features/limitations from supplied fields only.
- `personalized_assistance(requirements, products)` — shortlists by requirement and budget, never upsells above budget, gives a reason and limitations for every suggestion, no purchase pressure.

## Feedback, learning and self-improvement

- `FeedbackStore` — SQLite store for feedback and reviews. Sentiment must be positive/negative/mixed. Duplicates (same customer + same text) are blocked. `dashboard()` gives totals, by-sentiment, by-product, common complaints, most-requested improvements and improvement suggestions.
- `feedback_request_draft(customer, days_since_purchase, asked_before)` — returns None if feedback was already asked in this conversation or timing is wrong (under 1 day or over 30 days). Drafts are single-question, polite, with no pressure for a positive review and no reward for one.
- `LearningSystem` — only verified learnings are distributed to bots (communication/product/support/lead/caption). Unverified feedback stays non-authoritative. `anonymize()` strips emails and phone numbers. `apply_update()` REFUSES any update touching governance, identity, permissions, safety or authorization rules, and audits the refusal. No direct live model training: only knowledge-base updates, approved examples, retrieval data and evaluation datasets; fine-tuning datasets only with approval.
- `ImprovementTracker` — records bot performance and mistakes, flags repeated mistakes (3+), compares bots, detects degradation (drop over 0.2), proposes versioned improvements with priority and expected impact, and rolls back failed improvements. Every step is audited.

## Simulation lab (test before real customers)

- `SimulationLab` with 9 scenarios: angry, confused, first_time, disappointed, excited, complaint, question, opt_out, product_info.
- `run_scenario(name, draft)` evaluates the draft with both engines and reports `would_send_in_simulation`. Simulations use no real channel — nothing is ever sent to a real customer from a simulation. A draft that fails simulation must be revised or sent to human review, never sent live.

## What is still external (not faked)

- Real Instagram posting, DM sending and analytics need the official Instagram integration + the user's Meta app / connector connection. The browser session signed in as yoma.n6810 is a browser session, not the connector. Until that connection exists, the real channel blocks and simulations are the only safe test.
- Hardware HSM/TPM: SoftHSM software HSM is available in this VM; hardware HSM/TPM is not.
- 3-node Vault HA: now running (node1 leader + node2/node3 voters, failover tested) — see the Vault section of the HomeCard README.
