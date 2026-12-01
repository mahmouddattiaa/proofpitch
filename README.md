# ProofPitch

A local **FastAPI + HTMX + Tailwind CSS** workbench powered by Google Gemini (`google-genai`) that turns raw Upwork job posts into proof-grounded, anti-slop, ready-to-paste plain-text proposals backed by a SQLite funnel tracker and synced Markdown ledger.

## Key Capabilities

1. **Deep Proof Indexer (`app/indexer.py`) & Retriever (`app/retriever.py`)**
   - Compiles `config/portfolio.json` (and optional deep engineering context via `COMPLETE_MD_PATH`) into `data/proof_chunks.json`.
   - Deterministically selects the top 2–3 most relevant built projects per job using track, tags, stack, and problem overlap.
   - Tracks `known_limitations` per project as explicit **do-not-overclaim** constraints.

2. **2-Stage Gemini Pipeline (`app/generator.py`)**
   - **Stage 1 (`JobDeconstruction`):** Extracts core goal, explicit deliverables, implicit technical risks, detected stack, red flags, and screening questions using structured Pydantic outputs.
   - **Stage 2 (`ProposalDraft`):** Drafts requirement-mapped proposals in three modes (`Detailed Technical`, `Concise Hook`, `Architecture & Milestones`) with concrete Week-1 plans, verified project links, clarifying questions, and screening-question answers.
   - **Resilience & Plain-Text Formatting:** Uses a configurable Flash model cascade (`GEMINI_MODEL` + `GEMINI_FALLBACK_MODELS`), `25s` HTTP timeouts, `503` retry logic, automatic Markdown stripping (`strip_markdown_for_upwork`), and a 1-click offline **Copy Prompt Pack** fallback.

3. **Anti-Slop & Honesty Gate (`app/linter.py`)**
   - Hard-blocks forbidden terms and unverified URLs outside `config/portfolio.json`.
   - Flags generic openers, AI buzzwords, raw Markdown syntax, excessive punctuation, and mode word-count drift live on edit.

4. **SQLite Tracker & 3-Section Ledger Sync (`app/db.py`, `app/ledger.py`)**
   - Persists jobs, deconstructions, drafts, Connects spent, and funnel statuses (`shortlisted` -> `applied` -> `viewed` -> `replied` -> `interview` -> `hired` / `rejected` / `skipped`).
   - Re-exports `LEDGER.md` automatically on every save or status change.

---

## Quick Start

```bash
uv venv
uv pip install -e ".[dev]"
cp .env.example .env
# Add GEMINI_API_KEY=... in .env (or enter a session key in the UI)
chmod +x run.sh
./run.sh
```

Open the URL printed by `./run.sh` (defaults to `http://127.0.0.1:8765` and auto-selects the next free port if occupied).

## Configuration Overrides (`.env`)

By default, ProofPitch stores `tracker.db`, `LEDGER.md`, and `proof_chunks.json` inside `./data/` and loads proof from `./config/`. You can connect it to an existing tracker DB or external context file via `.env`:

```env
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODELS=gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash
TRACKER_DB_PATH=/path/to/tracker.db
LEDGER_PATH=/path/to/LEDGER.md
COMPLETE_MD_PATH=/path/to/Mahmoud Attia Complete.md
```

## Running Tests

```bash
.venv/bin/pytest -v
```

## Pushing to GitHub

```bash
# After creating an empty private repository named `proofpitch` on GitHub:
git push -u origin main
```
