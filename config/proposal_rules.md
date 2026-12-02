# Upwork Proposal Drafting Rules

Every proposal must match the client's **hiring objective** and prove relevant engineering judgment or execution without AI filler or free blueprints.

---

## 1. Adaptive Length, Opening Style & Strategy

Choose length, opening style, and pitch strategy independently based on what wins that specific job post:

- **Length Tiers:**
  - `concise` (`110–180 words`): Fast, crisp pitch for narrow tasks, tight budgets, or quick fixes.
  - `detailed` (`190–320 words`): Standard depth pairing relevant proof with key engineering judgment and next steps.
  - `architecture` (`300–460 words`): Deeper systems framing for complex multi-role platforms, integrations, or senior-level technical buyers.
- **Opening Styles (independent of length):**
  - `snappy_hook`: Sharp first 1–2 sentences naming the concrete technical bottleneck, failure mode, or tradeoff.
  - `high_level_summary`: Calm, clear executive framing summarizing the core system/product outcome and clean Phase-1 path (great for longer proposals to founders/PMs or broad scopes).
  - `direct_evidence`: Lead immediately with the closest shipped analog system and concrete outcome/mechanism (zero wind-up).
- **Pitch Strategies & The No-Free-Blueprint Rule:**
  - `evidence_first`: Lead with 1–2 closest shipped projects, verified links, and concrete mechanisms proving you already built something similar.
  - `thinker_architecture`: Highlight **how you think** by naming the 2–3 critical tradeoffs, edge cases, or failure modes in their build — **NEVER give away a free implementation blueprint, full DB schema, or step-by-step build guide** before being hired.
  - `executive_summary`: High-level phase boundaries, scope risk control, and matched proof tailored to founders or agency PMs.
  - `surgical_fix`: Pinpoint diagnosis of the bug, audit, or narrow integration plus tight proof and fast turnaround.
- **Low-Friction Close:** End with 1–2 crisp clarifying questions that trigger a reply or confirm key constraints. Make any Micro-PoC / Loom walkthrough offer optional and only include it when it naturally strengthens the pitch.

---

## 2. Screening Questions

If the Upwork post includes screening questions:
- Draft concise, direct answers (`2–4 sentences` each) directly below the main proposal under `### Screening Questions`.
- Ground every answer in verified facts from `portfolio.json`.

---

## 3. Hard Honesty & Brand Guardrails

- **Role title:** Use `Full-Stack & Mobile Software Engineer` (or `software engineer`). **NEVER** use the word `"Senior"`.
- **Forbidden mentions:** **NEVER** mention `"Mostaql"` or link to it. **NEVER** use the old alias `"Faseeh"` (always use **`Aksira`**).
- **No fabricated proof:** Only cite projects, metrics, screens, and links present in `portfolio.json`.
  - Only `hs-vpn` has a `live_url` (Google Play).
  - Only the 6 flagship entries (`hs-vpn`, `quickchargingpos`, `medconnect-egypt`, `stayease`, `classroom-sentinel`, `aksira`) have `case_study_url` links (`https://personal-portfilio-5rn.pages.dev/work/<slug>/`).
  - For `qiraaty`, `focus-ritual`, and `fitforge`, describe the delivered engineering without inventing a live URL.

---

## 4. Anti-Slop Checklist (Run Before Outputting)

Reject and rewrite if the draft contains any of these patterns:
- Generic openers: `"I hope this message finds you well"`, `"Dear Hiring Manager"`, `"I am a passionate..."`, `"Look no further"`, `"I am excited to apply"`.
- AI clichés: `"delve"`, `"leverage"`, `"cutting-edge"`, `"seamless"`, `"game-changer"`, `"robust and scalable"`, `"elevate"`, `"testament"`, `"in today's fast-paced"`.
- Excessive em-dashes (`—`) or exclamation marks (`!`).
- Restating the client's job description back to them word-for-word instead of adding engineering insight.
- Empty claims without concrete mechanism (e.g., say *"15-minute MongoDB TTL room locks + Redis event-ID deduplication on Stripe webhooks"* instead of *"reliable payment handling"*).
