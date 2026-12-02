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

MODE_GUIDANCE: dict[str, str] = {
    "concise": (
        "Snappy Hook (120-180 words): sharpest <=200-char bottleneck pattern-interrupt hook, "
        "1-2 tight grounded proof citations with verified URLs, a compact Milestone-1/Loom PoC angle, "
        "and 1-2 effortless binary/short technical questions."
    ),
    "detailed": (
        "PoC & Execution (200-310 words): <=200-char bottleneck hook tailored to buyer persona, "
        "1-2 deep grounded proof citations with verified URLs, clear requirement-to-mechanism plan "
        "(neutralizing likely_objection + weaving in the low-risk poc_offer such as a 60-90s Loom or "
        "Day-1 vertical slice), and 2 crisp reply-trigger questions."
    ),
    "architecture": (
        "Deep Architecture (300-450 words): <=200-char technical hook, requirement-by-requirement failure-mode "
        "mitigations, 2-3 grounded proof citations with schema/protocol specifics and verified URLs, "
        "Milestone-1 / Week-1 vertical-slice PoC plan, and 2-3 architectural clarifying questions."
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
                        temperature=0.35,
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

    return (
        "GROUNDED UPWORK PROPOSAL PROMPT PACK\n\n"
        "You are drafting an Upwork proposal for Mahmoud Attia (Full-Stack & Mobile Software Engineer, Cairo UTC+2).\n\n"
        "WINNING CONVERSION FRAMEWORK:\n"
        "- First 200 characters = pattern-interrupt bottleneck hook (clients see ~200 chars before clicking More; ZERO greetings or 'I read your job').\n"
        "- Calibrate vocabulary to the buyer persona (business outcomes + reliability for non-technical founders; exact schema/protocol depth for technical leads).\n"
        "- Include 1-2 grounded proof analogs from VERIFIED ENGINEERING PROOF with bare verified URLs.\n"
        "- Include one concrete low-risk Micro-PoC / Milestone-1 de-risker (e.g., 60-90s Loom walkthrough or Day-1 testable slice) when it fits cleanly.\n"
        "- Close with 1-2 sharp, low-friction technical questions (never push for a 30-min call upfront).\n\n"
        "OUTPUT FORMAT (CRITICAL):\n"
        "- Output clean, ready-to-submit Upwork PLAIN TEXT.\n"
        "- NO Markdown bold (**), NO # headings, NO backticks (`), NO [label](url) links.\n"
        "- Use clear short paragraphs, plain '- ' bullets where helpful, and bare URLs like https://...\n\n"
        "HARD HONESTY & BRAND RULES:\n"
        "- NEVER use the word Senior, Mostaql, or Faseeh (always use Aksira).\n"
        "- NEVER invent URLs or metrics. Allowed URLs ONLY:\n  - "
        + "\n  - ".join(allowed_urls)
        + "\n- NEVER claim planned/stubbed features listed under DO NOT OVERCLAIM.\n"
        "- NO generic openers or AI buzzwords (delve, leverage, cutting-edge, seamless, robust and scalable).\n\n"
        f"SELECTED DEPTH MODE:\n{MODE_GUIDANCE.get(job.mode, MODE_GUIDANCE['detailed'])}\n\n"
        f"JOB POST:\nTitle: {job.title}\nBudget: {job.budget or 'Not specified'}\n"
        f"URL: {job.upwork_url or 'N/A'}\nTrack: {job.track}\n\n"
        f"Job Description:\n{job.job_description}\n\n"
        f"Screening Questions:\n{questions_block}\n\n"
        f"Job Deconstruction:\n{decon_block}\n\n"
        f"VERIFIED ENGINEERING PROOF (TOP MATCHES):\n{_format_proof_block(retrieved)}\n\n"
        f"DRAFTING RULES REFERENCE:\n{strip_markdown_for_upwork(rules_text)}\n"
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
) -> GenerationResult:
    """Run Stage 1 Deconstructor -> Retriever -> Stage 2 Proposal Drafter -> Linter & Auto-Repair."""
    if client_override is not None:
        client = client_override
    else:
        api_key = get_gemini_api_key(api_key_override)
        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY is not set. Add it in .env or paste a session key in the UI, or use Copy Prompt Pack."
            )
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=25_000),
        )

    requested = (selected_model or "auto").strip() or "auto"
    effective_primary = primary_model if requested == "auto" else requested

    questions_text = (
        "\n".join(f"- {q}" for q in job.screening_questions)
        if job.screening_questions
        else "None explicitly separated."
    )

    stage1_prompt = (
        "Analyze this Upwork job posting for Mahmoud Attia (Full-Stack & Mobile Software Engineer).\n"
        "Extract:\n"
        "- core_goal, explicit_requirements, implicit_technical_risks (race conditions, webhook idempotency, "
        "offline sync, native OS constraints, security, deployment), detected_stack,\n"
        "- client_persona (`technical_lead`, `non_technical_founder`, `agency_pm`, or `unknown`),\n"
        "- preview_hook_angle: sharpest <=200-char opening bottleneck insight that forces the client to click More,\n"
        "- poc_offer: a concrete, low-risk Micro-PoC or Milestone-1 offer (e.g. a 60-90s Loom walkthrough of webhook/state flow, "
        "a Day-1 vertical slice, or an offline schema sanity-check),\n"
        "- likely_objection: primary hesitation the client might have (app review risk, legacy stability, deadline),\n"
        "- recommended_track (`mobile_native`, `fullstack_transactional`, `ai_python_automation`, or `other`),\n"
        "- recommended_mode (`concise`, `detailed`, or `architecture`),\n"
        "- screening_questions_detected, and red_flags.\n\n"
        f"Title: {job.title}\n"
        f"Budget: {job.budget or 'Not specified'}\n"
        f"URL: {job.upwork_url or 'N/A'}\n"
        f"Screening Questions Provided:\n{questions_text}\n\n"
        f"Job Description:\n{job.job_description}\n"
    )

    deconstruction, stage1_model = _generate_structured(
        client=client,
        prompt=stage1_prompt,
        schema=JobDeconstruction,
        primary_model=effective_primary,
        fallback_model=fallback_model,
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

    portfolio = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    allowed_urls = sorted(build_verified_url_allowlist(portfolio))
    rules_text = (
        PROPOSAL_RULES_PATH.read_text(encoding="utf-8")
        if PROPOSAL_RULES_PATH.exists()
        else ""
    )

    stage2_prompt = (
        "Draft a high-converting, deeply grounded Upwork proposal for Mahmoud Attia.\n"
        "Follow this conversion anatomy strictly:\n"
        "A) 200-CHARACTER PREVIEW GATE: The very first 180-200 characters of proposal_body MUST be a sharp "
        "pattern-interrupt observation naming the client's core technical bottleneck, race condition, or edge case. "
        "Zero greetings ('Hi there'), zero self-intro, zero restating the prompt.\n"
        "B) BUYER-PERSONA CALIBRATION: Match Stage 1 `client_persona` — use exact schema/protocol precision for "
        "`technical_lead`, crisp reliability/outcome clarity for `non_technical_founder`, and predictable delivery "
        "milestones for `agency_pm`.\n"
        "C) SURGICAL PROOF: Cite 1-2 verified analog projects from MATCHED PORTFOLIO PROOF with concrete shipped "
        "mechanisms and bare verified URLs, while neutralizing `likely_objection`.\n"
        "D) MICRO-PoC & DE-RISKING OFFER: Naturally weave in Stage 1 `poc_offer` (e.g., offering a 60-90s Loom "
        "walkthrough or a testable Day-1 vertical slice Milestone 1) when relevant, without sounding pushy; "
        "record it in `poc_angle_used`.\n"
        "E) LOW-FRICTION REPLY TRIGGER: Close with 1-2 crisp, easy-to-answer technical questions (often binary/choice) "
        "instead of asking for a 30-minute call upfront.\n\n"
        "OUTPUT FORMAT (CRITICAL FOR UPWORK SUBMISSION):\n"
        "- Write proposal_body and screening_answers in clean, ready-to-submit PLAIN TEXT.\n"
        "- NEVER use Markdown formatting: NO **bold**, NO # headings, NO backticks (`), NO [label](url) links.\n"
        "- Use clear short paragraphs, plain '- ' bullets where helpful, and plain bare URLs (e.g., https://...).\n\n"
        f"DEPTH MODE INSTRUCTION:\n{MODE_GUIDANCE.get(job.mode, MODE_GUIDANCE['detailed'])}\n\n"
        "HARD GUARDRAILS (VIOLATION = REJECTION):\n"
        "1. NEVER use the word 'Senior', 'Mostaql', or 'Faseeh' (always write 'Aksira' and 'Full-Stack & Mobile Software Engineer').\n"
        "2. ONLY include URLs from this verified allowlist (copy character-for-character; for projects with NONE, cite the engineering without a URL):\n"
        + "\n".join(f"   - {u}" for u in allowed_urls)
        + "\n3. Respect every 'DO NOT OVERCLAIM' bullet on the matched projects.\n"
        "4. First 200 characters MUST hook the client directly with zero pleasantries.\n"
        "5. Avoid AI clichés (delve, leverage, cutting-edge, seamless, game-changer, robust and scalable, elevate, testament). Limit em-dashes and exclamation marks.\n"
        "6. Answer EVERY question in screening_questions_detected thoroughly (2-4 grounded sentences each) in screening_answers.\n\n"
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
    )
    draft = _sanitize_draft_for_upwork(draft)

    combined_text = _format_full_proposal_text(draft)
    lint_report = lint_proposal(combined_text, mode=job.mode, portfolio=portfolio)
    repaired = False

    if not lint_report.passed:
        repair_prompt = (
            "Fix ALL hard errors reported by the linter below while keeping the technical depth intact "
            "and keeping clean plain-text formatting (no **bold**, no # headings, no backticks, no [label](url)).\n\n"
            f"ERRORS TO FIX:\n{json.dumps([e.model_dump() for e in lint_report.errors], indent=2)}\n\n"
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
        )
        draft = _sanitize_draft_for_upwork(draft)
        combined_text = _format_full_proposal_text(draft)
        lint_report = lint_proposal(combined_text, mode=job.mode, portfolio=portfolio)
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
    )
