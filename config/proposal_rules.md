# Upwork Proposal Drafting Rules

Every proposal must optimize for **the first 2 lines** (the preview snippet shown to Upwork clients before they click) and prove relevant engineering execution without AI filler.

---

## 1. Length & Structure

- **Target length:** `120–180 words` (hard max `200` words unless the client asks for a detailed breakdown).
- **4-Part Structure:**
  1. **Lines 1–2 — Specific Technical Hook:** Address the exact constraint, failure mode, or architecture bottleneck in the job post. Never open with a generic greeting, self-intro, or "I read your job description carefully."
  2. **Matched Proof (2–3 lines):** Reference **1 or 2** relevant projects from `portfolio.json` with one concrete engineering fact (not buzzwords) + the exact `/work/<slug>/` link (and Google Play link if citing `HS VPN`).
  3. **De-Risking Approach (2–3 short bullets):** Briefly state how you would tackle week 1 or prevent the riskiest failure mode in their build.
  4. **Low-Friction CTA (1 line):** Ask **1–2 sharp technical clarifying questions** that show domain mastery and invite a reply.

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
