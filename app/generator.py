"""2-stage Google Gemini proposal generation pipeline with auto-repair & prompt-pack fallback."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import types

from app.config import (
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_FALLBACK_MODELS,
    DEFAULT_GEMINI_MODEL,
    PORTFOLIO_JSON_PATH,
    PROPOSAL_RULES_PATH,
    get_gemini_api_key,
)
from app.linter import build_verified_url_allowlist, lint_proposal
from app.retriever import RetrievedProof, select_proof_chunks
from app.schemas import (
    JobDeconstruction,
    JobInput,
    LintReport,
    ProofChunk,
    ProofIndex,
    ProposalDraft,
)

MODE_TARGET_RANGE: dict[str, str] = {
    "concise": "110-180 words",
    "detailed": "190-320 words",
    "architecture": "300-460 words",
}

MODE_GUIDANCE: dict[str, str] = {
    "concise": (
        "Short (110-180 words main body): Fast, punchy proposal focused cleanly on the core signal, "
        "1 sharp proof citation with verified URL, and 1-2 crisp closing questions."
    ),
    "detailed": (
        "Medium (190-320 words main body): Balanced engineering pitch pairing the active opening style "
        "with 1-2 deep grounded proof citations, concrete judgment on key risks/tradeoffs, and 1-2 clarifying questions."
    ),
    "architecture": (
        "Long (300-460 words main body): Thorough systems framing for complex or multi-role builds — "
        "surface system boundaries, failure-mode awareness, 2-3 grounded proof citations with verified URLs, "
        "and 2-3 high-leverage technical questions."
    ),
}

STRATEGY_GUIDANCE: dict[str, str] = {
    "evidence_first": (
        "Evidence-First: Lead with your closest shipped analog project(s) and concrete engineering facts "
        "(mechanisms shipped, verified URLs) to prove you have already solved this class of problem in production."
    ),
    "thinker_architecture": (
        "Systems Thinker (No Free Blueprint): Highlight engineering judgment and pre-thinking — diagnose the "
        "2-3 critical architectural tradeoffs, bottlenecks, or failure modes in their build. "
        "STRICT NO-FREE-BLUEPRINT RULE: show what breaks and which decision forks matter, NEVER hand over "
        "a complete schema, step-by-step build tutorial, or free consulting spec before being hired."
    ),
    "executive_summary": (
        "High-Level Summary: Open with calm, crisp product and delivery framing tailored to founders or PMs — "
        "define a clean Phase-1 scope boundary, show how you prevent rework, and connect 1-2 shipped projects to reliability."
    ),
    "surgical_fix": (
        "Surgical Fix: Zero bloat — pinpoint the root cause or critical path of the bug, audit, or integration, "
        "back it with tight relevant proof, and explain how you isolate and ship the fix cleanly."
    ),
}

OPENER_GUIDANCE: dict[str, str] = {
    "snappy_hook": (
        "Snappy Hook: Open with 1-2 punchy sentences calling out the sharpest technical bottleneck, race condition, "
        "or edge case in their post."
    ),
    "high_level_summary": (
        "High-Level Summary Opener: Open with a clear, natural 1-2 sentence overview of the core system outcome, "
        "Phase-1 priority, or architectural crux — steady and executive, not a forced trick hook."
    ),
    "direct_evidence": (
        "Direct Evidence Opener: Open immediately with the strongest shipped project or verified engineering outcome "
        "that directly matches their core build."
    ),
}

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_MD_STAR_BULLET_RE = re.compile(r"^(\s*)\*\s+", re.MULTILINE)
_MULTI_BLANK_RE = re.compile(r"\n{3,}")


def strip_markdown_for_upwork(text: str) -> str:
    """Normalize LLM text into clean, ready-to-submit Upwork plain text without Markdown syntax."""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n")
    cleaned = _MD_LINK_RE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", cleaned)
    cleaned = _MD_BOLD_RE.sub(lambda m: m.group(1) if m.group(1) is not None else m.group(2), cleaned)
    cleaned = _MD_INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _MD_HEADING_RE.sub("", cleaned)
    cleaned = _MD_STAR_BULLET_RE.sub(r"\1- ", cleaned)
    cleaned = _MULTI_BLANK_RE.sub("\n\n", cleaned)
    return cleaned.strip()


def _sanitize_draft_for_upwork(draft: ProposalDraft) -> ProposalDraft:
    """Strip Markdown artifacts across hook, proposal body, and screening answers."""
    draft.hook = strip_markdown_for_upwork(draft.hook)
    draft.proposal_body = strip_markdown_for_upwork(draft.proposal_body)
    for qa in draft.screening_answers:
        qa.question = strip_markdown_for_upwork(qa.question)
        qa.answer = strip_markdown_for_upwork(qa.answer)
    return draft


@dataclass(slots=True)
class ApproachInsightResult:
    """Bundled strategic approach insight produced by Stage 1 before drafting."""

    deconstruction: JobDeconstruction
    retrieved_proof: list[RetrievedProof]
    model_used: str
    requested_model: str = "auto"
    fallback_used: bool = False


@dataclass(slots=True)
class GenerationResult:
    """Bundled output from the 2-stage Gemini pipeline."""

    deconstruction: JobDeconstruction
    retrieved_proof: list[RetrievedProof]
    draft: ProposalDraft
    lint_report: LintReport
    model_used: str
    repaired: bool = False
    requested_model: str = "auto"
    fallback_used: bool = False
    effective_mode: str = "detailed"
    effective_strategy: str = "evidence_first"
    effective_opener: str = "snappy_hook"


def _format_portfolio_catalog_summary(proof_index: ProofIndex) -> str:
    """Build a compact 1-line-per-project portfolio index so Stage 1 can reason about real proof angles."""
    lines: list[str] = []
    for p in proof_index.projects:
        stack_str = ", ".join(p.stack[:6])
        lines.append(f"- {p.id} | {p.name} | {p.track} | Stack: {stack_str} | {p.one_liner}")
    return "\n".join(lines) if lines else "(No indexed projects)"


def _build_genai_client(
    *,
    api_key_override: str | None = None,
    client_override: Any | None = None,
) -> Any:
    """Return mock client_override or configured Google GenAI client with 90s timeout."""
    if client_override is not None:
        return client_override
    api_key = get_gemini_api_key(api_key_override)
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not set. Add it in .env or paste a session key in the UI, or use Copy Prompt Pack."
        )
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=90_000),
    )


def _format_proof_block(retrieved: list[RetrievedProof]) -> str:
    """Serialize selected ProofChunks with explicit known_limitations warnings."""
    blocks: list[str] = []
    for item in retrieved:
        c: ProofChunk = item.chunk
        urls: list[str] = []
        if c.case_study_url:
            urls.append(f"case_study_url: {c.case_study_url}")
        if c.live_url:
            urls.append(f"live_url: {c.live_url}")
        if not urls:
            urls.append("URLs: NONE (do NOT invent or cite any URL for this project)")

        block = [
            f"Project: {c.name} ({c.id}) | Track: {c.track} | Match score: {item.score}",
            f"- Status: {c.status}",
            f"- Verified Links: {' | '.join(urls)}",
            f"- Stack: {', '.join(c.stack)}",
            f"- Summary: {c.one_liner}",
            "- Hard Problems Solved:\n  - " + "\n  - ".join(c.hard_problems_solved[:5]),
        ]
        if c.architecture:
            block.append(f"- Architecture Notes:\n{c.architecture[:1100]}")
        if c.key_technical_decisions:
            block.append(f"- Key Technical Decisions:\n{c.key_technical_decisions[:900]}")
        if c.known_limitations:
            block.append(
                "- DO NOT OVERCLAIM (Known Limitations / Planned Only):\n  - "
                + "\n  - ".join(c.known_limitations[:5])
            )
        blocks.append("\n".join(block))
    return "\n\n".join(blocks)


def _format_full_proposal_text(draft: ProposalDraft) -> str:
    """Combine proposal_body and screening answers into clean plain text ready to paste on Upwork."""
    parts = [strip_markdown_for_upwork(draft.proposal_body)]
    if draft.screening_answers:
        parts.append("\nScreening Questions:")
        for qa in draft.screening_answers:
            q = strip_markdown_for_upwork(qa.question)
            a = strip_markdown_for_upwork(qa.answer)
            parts.append(f"\nQ: {q}\n{a}")
    return "\n".join(parts).strip()


def _is_transient_unavailable(exc: Exception) -> bool:
    """Return True if exception indicates a temporary 503/504/demand spike."""
    msg = str(exc).upper()
    return "503" in msg or "504" in msg or "UNAVAILABLE" in msg or "DEADLINE_EXCEEDED" in msg


def _generate_structured(
    client: Any,
    prompt: str,
    schema: type[Any],
    primary_model: str,
    fallback_model: str,
    fallback_models: list[str] | None = None,
    temperature: float = 0.35,
) -> tuple[Any, str]:
    """Call Gemini with structured Pydantic JSON schema output, Flash fallback cascade, and 503 retry."""
    candidates = [
        m
        for m in dict.fromkeys(
            [
                primary_model,
                fallback_model,
                *(fallback_models if fallback_models is not None else DEFAULT_GEMINI_FALLBACK_MODELS),
            ]
        )
        if m
    ]

    def _attempt(models_to_try: list[str]) -> tuple[Any | None, str | None, Exception | None, bool]:
        last_exc: Exception | None = None
        saw_transient = False
        for model_name in models_to_try:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=temperature,
                    ),
                )
                if getattr(response, "parsed", None) is not None:
                    return response.parsed, model_name, None, saw_transient
                raw_text = (getattr(response, "text", None) or "").strip()
                return schema.model_validate_json(raw_text), model_name, None, saw_transient
            except Exception as exc:  # pragma: no cover - network/SDK errors
                last_exc = exc
                if _is_transient_unavailable(exc):
                    saw_transient = True
                continue
        return None, None, last_exc, saw_transient

    parsed, used_model, last_exc, saw_transient = _attempt(candidates)
    if parsed is not None and used_model is not None:
        return parsed, used_model

    if saw_transient and candidates:
        time.sleep(1.5)
        parsed, used_model, retry_exc, _ = _attempt(candidates[:2])
        if parsed is not None and used_model is not None:
            return parsed, used_model
        if retry_exc is not None:
            last_exc = retry_exc

    assert last_exc is not None
    raise last_exc


def build_prompt_pack(
    job: JobInput,
    proof_index: ProofIndex,
    deconstruction: JobDeconstruction | None = None,
) -> str:
    """Build a complete self-contained plain-text prompt pack usable offline without an API key."""
    retrieved = select_proof_chunks(proof_index, job, deconstruction=deconstruction, top_k=3)
    rules_text = (
        PROPOSAL_RULES_PATH.read_text(encoding="utf-8")
        if PROPOSAL_RULES_PATH.exists()
        else ""
    )
    portfolio = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    allowed_urls = sorted(build_verified_url_allowlist(portfolio))
    questions_block = (
        "\n".join(f"- {q}" for q in job.screening_questions)
        if job.screening_questions
        else "(None provided - extract any questions embedded inside the job description.)"
    )

    decon_block = (
        deconstruction.model_dump_json(indent=2)
        if deconstruction is not None
        else "(Not yet run - extract core goal, requirements, technical risks, and questions directly from the post.)"
    )

    resolved_mode = (
        deconstruction.recommended_mode
        if deconstruction is not None and job.mode == "auto"
        else ("detailed" if job.mode == "auto" else job.mode)
    )
    resolved_strategy = (
        deconstruction.hiring_objective
        if deconstruction is not None and job.strategy == "auto"
        else ("evidence_first" if job.strategy == "auto" else job.strategy)
    )
    resolved_opener = (
        deconstruction.recommended_opener
        if deconstruction is not None and job.opener_style == "auto"
        else ("snappy_hook" if job.opener_style == "auto" else job.opener_style)
    )

    return (
        "GROUNDED UPWORK PROPOSAL PROMPT PACK\n\n"
        "You are drafting an Upwork proposal for Mahmoud Attia (Full-Stack & Mobile Software Engineer, Cairo UTC+2).\n\n"
        "ADAPTIVE STRATEGY & OPENING FRAMEWORK:\n"
        f"- Active Pitch Strategy ({resolved_strategy}): {STRATEGY_GUIDANCE.get(resolved_strategy, STRATEGY_GUIDANCE['evidence_first'])}\n"
        f"- Active Opening Style ({resolved_opener}): {OPENER_GUIDANCE.get(resolved_opener, OPENER_GUIDANCE['snappy_hook'])}\n"
        f"- Active Length Tier ({resolved_mode}): {MODE_GUIDANCE.get(resolved_mode, MODE_GUIDANCE['detailed'])}\n"
        "- No Free Blueprint: Show architectural judgment by calling out key tradeoffs or failure modes, never give a free full spec/schema.\n"
        "- Include 1-2 grounded proof analogs from VERIFIED ENGINEERING PROOF with bare verified URLs.\n"
        "- Close with 1-2 crisp technical questions tailored to trigger a reply.\n\n"
        "OUTPUT FORMAT (CRITICAL):\n"
        "- Output clean, ready-to-submit Upwork PLAIN TEXT.\n"
        "- NO Markdown bold (**), NO # headings, NO backticks (`), NO [label](url) links.\n"
        "- Use clear short paragraphs, plain '- ' bullets where helpful, and bare URLs like https://...\n\n"
        "HARD HONESTY & BRAND RULES:\n"
        "- NEVER use the word Senior, Mostaql, or Faseeh (always use Aksira).\n"
        "- NEVER invent URLs or metrics. Allowed URLs ONLY:\n  - "
        + "\n  - ".join(allowed_urls)
        + "\n- NEVER claim planned/stubbed features listed under DO NOT OVERCLAIM.\n"
        "- NO generic openers or AI buzzwords.\n\n"
        f"JOB POST:\nTitle: {job.title}\nBudget: {job.budget or 'Not specified'}\n"
        f"URL: {job.upwork_url or 'N/A'}\nTrack: {job.track}\n\n"
        f"Job Description:\n{job.job_description}\n\n"
        f"Screening Questions:\n{questions_block}\n\n"
        f"Job Deconstruction:\n{decon_block}\n\n"
        f"VERIFIED ENGINEERING PROOF (TOP MATCHES):\n{_format_proof_block(retrieved)}\n\n"
        f"DRAFTING RULES REFERENCE:\n{strip_markdown_for_upwork(rules_text)}\n"
    )


def analyze_job_approach(
    job: JobInput,
    proof_index: ProofIndex,
    *,
    api_key_override: str | None = None,
    selected_model: str = "auto",
    primary_model: str = DEFAULT_GEMINI_MODEL,
    fallback_model: str = DEFAULT_GEMINI_FALLBACK_MODEL,
    client_override: Any | None = None,
    job_notes: str = "",
    job_score: float | None = None,
) -> ApproachInsightResult:
    """Run Stage 1 strategic diagnosis across all captured job context and portfolio proof."""
    client = _build_genai_client(
        api_key_override=api_key_override,
        client_override=client_override,
    )
    requested = (selected_model or "auto").strip() or "auto"
    effective_primary = primary_model if requested == "auto" else requested

    questions_text = (
        "\n".join(f"- {q}" for q in job.screening_questions)
        if job.screening_questions
        else "None explicitly separated."
    )
    tracker_meta_lines: list[str] = []
    if job_score is not None:
        tracker_meta_lines.append(f"Scout Fit Score: {job_score:.1f}/10")
    if job_notes.strip():
        tracker_meta_lines.append(f"Captured Scout / Client Notes: {job_notes.strip()}")
    tracker_meta_block = (
        "\n".join(tracker_meta_lines) + "\n" if tracker_meta_lines else ""
    )

    stage1_prompt = (
        "You are a sharp freelance software engineering strategist advising Mahmoud Attia (Full-Stack & Mobile Software Engineer, Cairo UTC+2).\n"
        "Read ALL captured information about this Upwork job and Mahmoud's verified built projects below, then deliver concrete pre-proposal outreach counsel.\n\n"
        "DIAGNOSE DEEPLY:\n"
        "- core_goal, explicit_requirements, implicit_technical_risks (race conditions, webhook idempotency, "
        "offline sync, native OS constraints, security, deployment), detected_stack,\n"
        "- buying_psychology: what is this client ACTUALLY buying or worried about beneath the surface post "
        "(e.g., burned by a previous contractor, unverified fixed-price scope risk, hunting for real domain proof, testing architectural maturity)?\n"
        "- client_persona (`technical_lead`, `non_technical_founder`, `agency_pm`, or `unknown`),\n"
        "- hiring_objective: pick the winning pitch strategy:\n"
        "  * `evidence_first`: lead with closely matched shipped proof & outcomes,\n"
        "  * `thinker_architecture`: lead with systems judgment & critical tradeoffs WITHOUT giving a free blueprint,\n"
        "  * `executive_summary`: calm Phase-1 clarity, scope boundaries & reliability for founders/PMs,\n"
        "  * `surgical_fix`: narrow bug/audit/integration diagnosis & fast turnaround,\n"
        "- recommended_opener: pick `snappy_hook`, `high_level_summary`, or `direct_evidence` independently of length,\n"
        "- recommended_mode: pick `concise` (110-180w), `detailed` (190-320w), or `architecture` (300-460w) based on scope complexity,\n"
        "- strategy_rationale: 2-4 specific sentences explaining WHY this exact strategy, opener, and length tier will win THIS buyer over generic bidders,\n"
        "- what_to_emphasize: 2-3 concrete proof angles, mechanisms, or positioning points grounded in VERIFIED PORTFOLIO CATALOG below,\n"
        "- what_to_hold_back: 1-2 things NOT to give away for free (full schema, step-by-step spec) or positioning traps to avoid on this job,\n"
        "- key_decisions_to_tease: 2-3 high-level architectural decisions, tradeoffs, or failure modes to surface without giving a free blueprint,\n"
        "- preview_hook_angle: sharpest opening angle matched to recommended_opener,\n"
        "- poc_offer: optional low-risk Micro-PoC or Milestone-1 offer ONLY if it naturally fits,\n"
        "- likely_objection, recommended_track (`mobile_native`, `fullstack_transactional`, `ai_python_automation`, or `other`),\n"
        "- screening_questions_detected, and red_flags.\n\n"
        f"CAPTURED JOB CONTEXT:\n"
        f"Title: {job.title}\n"
        f"Budget: {job.budget or 'Not specified'}\n"
        f"Track Hint: {job.track}\n"
        f"URL: {job.upwork_url or 'N/A'}\n"
        f"{tracker_meta_block}"
        f"Screening Questions Provided:\n{questions_text}\n\n"
        f"Job Description:\n{job.job_description}\n\n"
        f"VERIFIED PORTFOLIO CATALOG (GROUNDING ONLY — NEVER INVENT PROJECTS):\n"
        f"{_format_portfolio_catalog_summary(proof_index)}\n"
    )

    deconstruction, stage1_model = _generate_structured(
        client=client,
        prompt=stage1_prompt,
        schema=JobDeconstruction,
        primary_model=effective_primary,
        fallback_model=fallback_model,
        temperature=0.3,
    )

    merged_questions: list[str] = []
    seen_q: set[str] = set()
    for q in job.screening_questions + deconstruction.screening_questions_detected:
        cleaned_q = q.strip()
        if cleaned_q and cleaned_q.lower() not in seen_q:
            seen_q.add(cleaned_q.lower())
            merged_questions.append(cleaned_q)
    deconstruction.screening_questions_detected = merged_questions

    retrieved = select_proof_chunks(proof_index, job, deconstruction=deconstruction, top_k=3)
    fallback_used = requested != "auto" and stage1_model != effective_primary

    return ApproachInsightResult(
        deconstruction=deconstruction,
        retrieved_proof=retrieved,
        model_used=stage1_model,
        requested_model=requested,
        fallback_used=fallback_used,
    )


def generate_proposal_pipeline(
    job: JobInput,
    proof_index: ProofIndex,
    *,
    api_key_override: str | None = None,
    selected_model: str = "auto",
    primary_model: str = DEFAULT_GEMINI_MODEL,
    fallback_model: str = DEFAULT_GEMINI_FALLBACK_MODEL,
    client_override: Any | None = None,
    job_notes: str = "",
    job_score: float | None = None,
) -> GenerationResult:
    """Run Stage 1 Deconstructor -> Retriever -> Stage 2 Proposal Drafter -> Linter & Auto-Repair."""
    client = _build_genai_client(
        api_key_override=api_key_override,
        client_override=client_override,
    )

    requested = (selected_model or "auto").strip() or "auto"
    effective_primary = primary_model if requested == "auto" else requested

    insight = analyze_job_approach(
        job=job,
        proof_index=proof_index,
        selected_model=requested,
        primary_model=primary_model,
        fallback_model=fallback_model,
        client_override=client,
        job_notes=job_notes,
        job_score=job_score,
    )
    deconstruction = insight.deconstruction
    stage1_model = insight.model_used
    retrieved = insight.retrieved_proof

    effective_mode = deconstruction.recommended_mode if job.mode == "auto" else job.mode
    effective_strategy = (
        deconstruction.hiring_objective if job.strategy == "auto" else job.strategy
    )
    effective_opener = (
        deconstruction.recommended_opener if job.opener_style == "auto" else job.opener_style
    )

    portfolio = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    allowed_urls = sorted(build_verified_url_allowlist(portfolio))
    rules_text = (
        PROPOSAL_RULES_PATH.read_text(encoding="utf-8")
        if PROPOSAL_RULES_PATH.exists()
        else ""
    )

    target_word_range = MODE_TARGET_RANGE.get(effective_mode, "190-320 words")
    stage2_prompt = (
        "Draft a tailored, grounded Upwork proposal for Mahmoud Attia (Full-Stack & Mobile Software Engineer).\n"
        "Instead of a rigid cookie-cutter template, build the letter directly around the resolved Strategy, Opening Style, and Length Tier below.\n\n"
        f"ACTIVE PITCH STRATEGY ({effective_strategy}):\n"
        f"{STRATEGY_GUIDANCE.get(effective_strategy, STRATEGY_GUIDANCE['evidence_first'])}\n\n"
        f"ACTIVE OPENING STYLE ({effective_opener}):\n"
        f"{OPENER_GUIDANCE.get(effective_opener, OPENER_GUIDANCE['snappy_hook'])}\n\n"
        f"ACTIVE LENGTH TIER ({effective_mode} — STRICT MAIN BODY TARGET: {target_word_range}):\n"
        f"{MODE_GUIDANCE.get(effective_mode, MODE_GUIDANCE['detailed'])}\n"
        f"IMPORTANT: Write a complete main body (`proposal_body`) squarely inside {target_word_range}. Do NOT stop at ~150 words if Medium or Long is selected.\n\n"
        "ADAPTIVE CRAFT & NO-FREE-BLUEPRINT RULES:\n"
        "- Voice: Write naturally like an experienced software engineer messaging a founder or CTO on Upwork — direct, calm, credible, conversational. Skip greetings, self-intros, third-person resume openings, and textbook statements.\n"
        "- Grounded Evidence: Cite 1-2 matching projects from MATCHED PORTFOLIO PROOF with exact bare URLs and specific production mechanisms, highlighting `what_to_emphasize` from Stage 1.\n"
        "- Thinking Without Free Blueprint: Address `buying_psychology` and surface `key_decisions_to_tease` so the buyer respects how you think, while respecting `what_to_hold_back` (keep full schemas and build recipes for after kickoff).\n"
        "- Persona Calibration: Match `client_persona` — emphasize business outcomes and clean Phase-1 boundaries for `non_technical_founder`/`agency_pm`, and concrete protocols/failure-modes for `technical_lead`.\n"
        "- Optional De-risker: Only include a Micro-PoC, Milestone-1 slice, or Loom walkthrough offer if it genuinely fits this strategy; skip generic Day 1 / Day 3 / Day 7 filler lists.\n"
        "- Close: End with 1-2 low-friction clarifying questions that invite a reply.\n"
        f"- Record `strategy_used='{effective_strategy}'` and `opener_used='{effective_opener}'` in your structured output.\n\n"
        "OUTPUT FORMAT (CRITICAL FOR UPWORK SUBMISSION):\n"
        "- Write proposal_body and screening_answers in clean, ready-to-submit PLAIN TEXT.\n"
        "- NEVER use Markdown formatting: NO **bold**, NO # headings, NO backticks (`), NO [label](url) links.\n"
        "- Use clear short paragraphs, plain '- ' bullets where helpful, and plain bare URLs (e.g., https://...).\n\n"
        "HARD GUARDRAILS (VIOLATION = REJECTION):\n"
        "1. NEVER use the word 'Senior', 'Mostaql', or 'Faseeh' (always write 'Aksira' and 'Full-Stack & Mobile Software Engineer').\n"
        "2. ONLY include URLs from this verified allowlist (copy character-for-character; for projects with NONE, cite the engineering without a URL):\n"
        + "\n".join(f"   - {u}" for u in allowed_urls)
        + "\n3. Respect every 'DO NOT OVERCLAIM' bullet on the matched projects.\n"
        "4. Zero generic pleasantries or AI buzzwords (delve, leverage, cutting-edge, seamless, game-changer, robust and scalable, elevate, testament). Limit em-dashes and exclamation marks.\n"
        "5. Answer EVERY question in screening_questions_detected thoroughly (2-4 grounded sentences each) in screening_answers.\n\n"
        f"JOB INPUT:\nTitle: {job.title}\nBudget: {job.budget or 'Not specified'}\n\n"
        f"Job Description:\n{job.job_description}\n\n"
        f"STAGE 1 DECONSTRUCTION:\n{deconstruction.model_dump_json(indent=2)}\n\n"
        f"MATCHED PORTFOLIO PROOF:\n{_format_proof_block(retrieved)}\n\n"
        f"MAHMOUDS ENGINEERING SIGNATURE:\n{proof_index.engineering_signature[:1800]}\n\n"
        f"WORKING PROCESS:\n{proof_index.working_process[:800]}\n\n"
        f"STYLE RULES REFERENCE:\n{rules_text[:1800]}\n"
    )

    # Prefer explicit user model selection if chosen; otherwise reuse Stage 1 winning model
    stage2_primary = effective_primary if requested != "auto" else (stage1_model or effective_primary)
    draft, stage2_model = _generate_structured(
        client=client,
        prompt=stage2_prompt,
        schema=ProposalDraft,
        primary_model=stage2_primary,
        fallback_model=fallback_model,
        temperature=0.65,
    )
    if not draft.strategy_used:
        draft.strategy_used = effective_strategy
    if not draft.opener_used:
        draft.opener_used = effective_opener
    draft = _sanitize_draft_for_upwork(draft)

    combined_text = _format_full_proposal_text(draft)
    lint_report = lint_proposal(combined_text, mode=effective_mode, portfolio=portfolio)
    repaired = False

    actionable_warning_codes = {"generic_opener", "ai_cliche", "word_count_low", "word_count_high"}
    actionable_warnings = [w for w in lint_report.warnings if w.code in actionable_warning_codes]

    if not lint_report.passed or actionable_warnings:
        repair_issues = [e.model_dump() for e in lint_report.errors] + [
            w.model_dump() for w in actionable_warnings
        ]
        repair_prompt = (
            "Revise this proposal draft to resolve ALL errors and style/length warnings below while keeping "
            "natural human tone, Strategy="
            f"{effective_strategy}, Opener={effective_opener}, main-body word count squarely inside {target_word_range}, "
            "and clean plain-text formatting (no **bold**, no # headings, no backticks, no [label](url)).\n"
            "Do NOT start with generic phrasing ('Building a ... requires') or resume bios ('As a Full-Stack & Mobile Software Engineer, I recently built...').\n\n"
            f"ISSUES TO FIX:\n{json.dumps(repair_issues, indent=2)}\n\n"
            "VERIFIED ALLOWED URLs ONLY:\n"
            + "\n".join(f"- {u}" for u in allowed_urls)
            + "\n\nCURRENT DRAFT JSON:\n"
            + draft.model_dump_json(indent=2)
        )
        draft, stage2_model = _generate_structured(
            client=client,
            prompt=repair_prompt,
            schema=ProposalDraft,
            primary_model=stage2_model or stage2_primary,
            fallback_model=fallback_model,
            temperature=0.35,
        )
        if not draft.strategy_used:
            draft.strategy_used = effective_strategy
        if not draft.opener_used:
            draft.opener_used = effective_opener
        draft = _sanitize_draft_for_upwork(draft)
        combined_text = _format_full_proposal_text(draft)
        lint_report = lint_proposal(combined_text, mode=effective_mode, portfolio=portfolio)
        repaired = True

    final_model = stage2_model or stage1_model
    fallback_used = requested != "auto" and final_model != effective_primary

    return GenerationResult(
        deconstruction=deconstruction,
        retrieved_proof=retrieved,
        draft=draft,
        lint_report=lint_report,
        model_used=final_model,
        repaired=repaired,
        requested_model=requested,
        fallback_used=fallback_used,
        effective_mode=effective_mode,
        effective_strategy=effective_strategy,
        effective_opener=effective_opener,
    )
