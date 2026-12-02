"""FastAPI application and HTMX routes for ProofPitch."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from app import db
from app.config import (
    ALLOWED_GEMINI_MODEL_IDS,
    APP_DIR,
    AVAILABLE_GEMINI_MODELS,
    LEDGER_PATH,
    PORTFOLIO_JSON_PATH,
    PROOF_CHUNKS_PATH,
    TRACKER_DB_PATH,
    get_gemini_api_key,
)
from app.generator import (
    _format_full_proposal_text,
    analyze_job_approach,
    build_prompt_pack,
    generate_proposal_pipeline,
)
from app.indexer import load_proof_index, write_proof_index
from app.linter import lint_proposal
from app.retriever import select_proof_chunks
from app.schemas import JobDeconstruction, JobInput, ProposalDraft

app = FastAPI(title="ProofPitch — Proof-Grounded Proposal Studio")
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))

# Optional in-memory override set from the UI header/toolbar (never written to disk).
_SESSION_STATE: dict[str, str] = {"gemini_api_key": "", "selected_model": "auto"}


def _effective_selected_model(requested: str | None = None) -> str:
    if requested is not None:
        cleaned = requested.strip()
        if cleaned in ALLOWED_GEMINI_MODEL_IDS:
            _SESSION_STATE["selected_model"] = cleaned
            return cleaned
    cur = _SESSION_STATE.get("selected_model", "auto")
    return cur if cur in ALLOWED_GEMINI_MODEL_IDS else "auto"


def _get_db_path(request: Request) -> Path:
    return getattr(request.app.state, "db_path", TRACKER_DB_PATH)


def _get_ledger_path(request: Request) -> Path:
    return getattr(request.app.state, "ledger_path", LEDGER_PATH)


def _get_proof_path(request: Request) -> Path:
    return getattr(request.app.state, "proof_path", PROOF_CHUNKS_PATH)


def _get_portfolio_path(request: Request) -> Path:
    return getattr(request.app.state, "portfolio_path", PORTFOLIO_JSON_PATH)


def _effective_api_key(form_key: str = "") -> str:
    if form_key.strip():
        _SESSION_STATE["gemini_api_key"] = form_key.strip()
    return get_gemini_api_key(override=_SESSION_STATE.get("gemini_api_key"))


def _parse_questions(raw_questions: str) -> list[str]:
    return [line.strip().lstrip("-").strip() for line in raw_questions.splitlines() if line.strip()]


def _load_job_context_meta(parsed_job_id: int | None, db_path: Path) -> tuple[str, float | None]:
    """Return saved tracker notes and fit score for an existing job ID, if any."""
    if parsed_job_id is None:
        return "", None
    existing = db.get_job(parsed_job_id, db_path=db_path)
    if existing is None:
        return "", None
    return (existing.get("notes") or "").strip(), existing.get("score")


def _new_job_dict() -> dict[str, Any]:
    return {
        "id": None,
        "upwork_url": "",
        "title": "",
        "track": "fullstack_transactional",
        "budget": "",
        "score": None,
        "matched_projects_list": [],
        "proposal_text": "",
        "connects_cost": 0,
        "status": "shortlisted",
        "notes": "",
        "job_description": "",
        "screening_questions_list": [],
        "mode": "auto",
        "deconstruction": None,
        "draft": None,
    }


def _build_initial_lint(job: dict[str, Any], portfolio_path: Path) -> Any:
    text = (job.get("proposal_text") or "").strip()
    if not text:
        return None
    portfolio = json.loads(portfolio_path.read_text(encoding="utf-8"))
    return lint_proposal(text, mode=job.get("mode") or "detailed", portfolio=portfolio)


@app.get("/", response_class=HTMLResponse)
def studio_home(request: Request, job_id: int | None = None, filter_by: str = "all") -> HTMLResponse:
    """Render the main 2-pane Proposal Studio."""
    db_path = _get_db_path(request)
    portfolio_path = _get_portfolio_path(request)
    jobs = db.list_jobs(status_filter=filter_by, db_path=db_path)

    selected_job = db.get_job(job_id, db_path=db_path) if job_id else None
    if selected_job is None:
        selected_job = _new_job_dict()

    lint_report = _build_initial_lint(selected_job, portfolio_path)
    api_configured = bool(_effective_api_key())

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "active_nav": "studio",
            "jobs": jobs,
            "filter_by": filter_by,
            "job": selected_job,
            "lint_report": lint_report,
            "api_configured": api_configured,
            "ledger_path": str(_get_ledger_path(request)),
            "available_models": AVAILABLE_GEMINI_MODELS,
            "selected_model": _effective_selected_model(),
        },
    )


@app.post("/session/api-key", response_class=HTMLResponse)
def set_session_api_key(request: Request, gemini_api_key: str = Form("")) -> HTMLResponse:
    """Store an optional in-memory Gemini API key for the current server session."""
    key = gemini_api_key.strip()
    _SESSION_STATE["gemini_api_key"] = key
    configured = bool(_effective_api_key())
    return templates.TemplateResponse(
        request,
        "partials/api_status_badge.html",
        {"api_configured": configured, "just_saved": bool(key)},
    )


@app.get("/partials/jobs", response_class=HTMLResponse)
def partial_jobs(
    request: Request,
    filter_by: str = "all",
    selected_id: int | None = None,
) -> HTMLResponse:
    """Refresh sidebar job cards via HTMX."""
    jobs = db.list_jobs(status_filter=filter_by, db_path=_get_db_path(request))
    return templates.TemplateResponse(
        request,
        "partials/job_list.html",
        {"jobs": jobs, "filter_by": filter_by, "selected_id": selected_id},
    )


@app.get("/partials/job/new", response_class=HTMLResponse)
def partial_job_new(request: Request) -> HTMLResponse:
    """Load a blank job workspace."""
    return templates.TemplateResponse(
        request,
        "partials/workspace.html",
        {
            "job": _new_job_dict(),
            "lint_report": None,
            "status_banner": None,
            "available_models": AVAILABLE_GEMINI_MODELS,
            "selected_model": _effective_selected_model(),
        },
    )


@app.get("/partials/job/{job_id}", response_class=HTMLResponse)
def partial_job_detail(request: Request, job_id: int) -> HTMLResponse:
    """Load an existing tracked job and its proposal artifacts into the right workspace."""
    job = db.get_job(job_id, db_path=_get_db_path(request))
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job #{job_id} not found")
    lint_report = _build_initial_lint(job, _get_portfolio_path(request))
    return templates.TemplateResponse(
        request,
        "partials/workspace.html",
        {
            "job": job,
            "lint_report": lint_report,
            "status_banner": None,
            "available_models": AVAILABLE_GEMINI_MODELS,
            "selected_model": _effective_selected_model(),
        },
    )


@app.post("/suggest-approach", response_class=HTMLResponse)
def suggest_approach_route(
    request: Request,
    job_id: str = Form(""),
    upwork_url: str = Form(""),
    title: str = Form(""),
    budget: str = Form(""),
    track: str = Form("other"),
    job_description: str = Form(""),
    screening_questions: str = Form(""),
    model: str = Form("auto"),
) -> HTMLResponse:
    """Analyze all captured job context and return a pre-proposal Strategy Insight card."""
    if not job_description.strip():
        return templates.TemplateResponse(
            request,
            "partials/approach_insight.html",
            {
                "error_message": "Add a Job Description first so ProofPitch can analyze all captured details.",
                "deconstruction": None,
                "retrieved_proof": [],
                "model_used": "",
                "fallback_used": False,
            },
        )
    parsed_job_id = int(job_id) if job_id.strip().isdigit() else None
    questions = _parse_questions(screening_questions)
    chosen_model = _effective_selected_model(model)
    db_path = _get_db_path(request)
    job_notes, job_score = _load_job_context_meta(parsed_job_id, db_path)

    job_input = JobInput(
        job_id=parsed_job_id,
        upwork_url=upwork_url.strip(),
        title=title.strip(),
        budget=budget.strip(),
        track=track.strip() or "other",
        job_description=job_description.strip(),
        screening_questions=questions,
    )

    proof_index = load_proof_index(_get_proof_path(request))
    client_override = getattr(request.app.state, "gemini_client_override", None)

    try:
        insight = analyze_job_approach(
            job=job_input,
            proof_index=proof_index,
            api_key_override=_effective_api_key(),
            selected_model=chosen_model,
            client_override=client_override,
            job_notes=job_notes,
            job_score=job_score,
        )
    except (ValueError, Exception) as exc:
        return templates.TemplateResponse(
            request,
            "partials/approach_insight.html",
            {
                "error_message": str(exc),
                "deconstruction": None,
                "retrieved_proof": [],
                "model_used": "",
                "fallback_used": False,
            },
        )

    return templates.TemplateResponse(
        request,
        "partials/approach_insight.html",
        {
            "error_message": None,
            "deconstruction": insight.deconstruction.model_dump(),
            "retrieved_proof": insight.retrieved_proof,
            "model_used": insight.model_used,
            "fallback_used": insight.fallback_used,
        },
    )


@app.post("/generate", response_class=HTMLResponse)
def generate_proposal_route(
    request: Request,
    job_id: str = Form(""),
    upwork_url: str = Form(""),
    title: str = Form(...),
    budget: str = Form(""),
    track: str = Form("other"),
    job_description: str = Form(...),
    screening_questions: str = Form(""),
    mode: str = Form("auto"),
    strategy: str = Form("auto"),
    opener_style: str = Form("auto"),
    model: str = Form("auto"),
) -> HTMLResponse:
    """Run Stage 1 Deconstructor -> Retriever -> Stage 2 Proposal Drafter -> Linter."""
    parsed_job_id = int(job_id) if job_id.strip().isdigit() else None
    questions = _parse_questions(screening_questions)
    valid_mode = mode if mode in ("auto", "concise", "detailed", "architecture") else "auto"
    valid_strategy = (
        strategy
        if strategy in ("auto", "evidence_first", "thinker_architecture", "executive_summary", "surgical_fix")
        else "auto"
    )
    valid_opener = (
        opener_style
        if opener_style in ("auto", "snappy_hook", "high_level_summary", "direct_evidence")
        else "auto"
    )
    chosen_model = _effective_selected_model(model)
    db_path = _get_db_path(request)
    job_notes, job_score = _load_job_context_meta(parsed_job_id, db_path)

    job_input = JobInput(
        job_id=parsed_job_id,
        upwork_url=upwork_url.strip(),
        title=title.strip(),
        budget=budget.strip(),
        track=track.strip() or "other",
        job_description=job_description.strip(),
        screening_questions=questions,
        mode=valid_mode,  # type: ignore[arg-type]
        strategy=valid_strategy,  # type: ignore[arg-type]
        opener_style=valid_opener,  # type: ignore[arg-type]
    )

    proof_index = load_proof_index(_get_proof_path(request))
    client_override = getattr(request.app.state, "gemini_client_override", None)
    fallback_display_mode = "detailed" if valid_mode == "auto" else valid_mode

    try:
        result = generate_proposal_pipeline(
            job=job_input,
            proof_index=proof_index,
            api_key_override=_effective_api_key(),
            selected_model=chosen_model,
            client_override=client_override,
            job_notes=job_notes,
            job_score=job_score,
        )
    except ValueError as exc:
        prompt_pack = build_prompt_pack(job_input, proof_index)
        return templates.TemplateResponse(
            request,
            "partials/proposal_result.html",
            {
                "error_message": str(exc),
                "prompt_pack": prompt_pack,
                "deconstruction": None,
                "draft": None,
                "proposal_text": "",
                "lint_report": None,
                "retrieved_proof": select_proof_chunks(proof_index, job_input, top_k=3),
                "mode": fallback_display_mode,
                "job_id": parsed_job_id,
                "model_used": "",
                "fallback_used": False,
                "repaired": False,
                "effective_strategy": "",
                "effective_opener": "",
            },
        )
    except Exception as exc:
        prompt_pack = build_prompt_pack(job_input, proof_index)
        return templates.TemplateResponse(
            request,
            "partials/proposal_result.html",
            {
                "error_message": f"Gemini API request failed: {exc}",
                "prompt_pack": prompt_pack,
                "deconstruction": None,
                "draft": None,
                "proposal_text": "",
                "lint_report": None,
                "retrieved_proof": select_proof_chunks(proof_index, job_input, top_k=3),
                "mode": fallback_display_mode,
                "job_id": parsed_job_id,
                "model_used": "",
                "fallback_used": False,
                "repaired": False,
                "effective_strategy": "",
                "effective_opener": "",
            },
        )

    combined_text = _format_full_proposal_text(result.draft)
    decon_json = result.deconstruction.model_dump_json()
    draft_json = result.draft.model_dump_json()

    if parsed_job_id is not None:
        db.save_proposal_artifacts(
            job_id=parsed_job_id,
            job_description=job_input.job_description,
            screening_questions=questions,
            mode=result.effective_mode,
            deconstruction_json=decon_json,
            draft_json=draft_json,
            db_path=_get_db_path(request),
        )

    return templates.TemplateResponse(
        request,
        "partials/proposal_result.html",
        {
            "error_message": None,
            "prompt_pack": None,
            "deconstruction": result.deconstruction.model_dump(),
            "draft": result.draft.model_dump(),
            "proposal_text": combined_text,
            "lint_report": result.lint_report,
            "retrieved_proof": result.retrieved_proof,
            "mode": result.effective_mode,
            "job_id": parsed_job_id,
            "model_used": result.model_used,
            "fallback_used": result.fallback_used,
            "repaired": result.repaired,
            "effective_strategy": result.effective_strategy,
            "effective_opener": result.effective_opener,
            "deconstruction_json": decon_json,
            "draft_json": draft_json,
            "matched_projects_csv": ",".join(result.draft.matched_projects),
        },
    )


@app.post("/prompt-pack", response_class=JSONResponse)
def prompt_pack_route(
    request: Request,
    upwork_url: str = Form(""),
    title: str = Form("Untitled Upwork Job"),
    budget: str = Form(""),
    track: str = Form("other"),
    job_description: str = Form(""),
    screening_questions: str = Form(""),
    mode: str = Form("auto"),
    strategy: str = Form("auto"),
    opener_style: str = Form("auto"),
) -> JSONResponse:
    """Return a self-contained grounded prompt pack for offline copy-paste use."""
    valid_mode = mode if mode in ("auto", "concise", "detailed", "architecture") else "auto"
    valid_strategy = (
        strategy
        if strategy in ("auto", "evidence_first", "thinker_architecture", "executive_summary", "surgical_fix")
        else "auto"
    )
    valid_opener = (
        opener_style
        if opener_style in ("auto", "snappy_hook", "high_level_summary", "direct_evidence")
        else "auto"
    )
    job_input = JobInput(
        upwork_url=upwork_url.strip(),
        title=title.strip() or "Untitled Upwork Job",
        budget=budget.strip(),
        track=track.strip() or "other",
        job_description=job_description.strip(),
        screening_questions=_parse_questions(screening_questions),
        mode=valid_mode,  # type: ignore[arg-type]
        strategy=valid_strategy,  # type: ignore[arg-type]
        opener_style=valid_opener,  # type: ignore[arg-type]
    )
    proof_index = load_proof_index(_get_proof_path(request))
    pack = build_prompt_pack(job_input, proof_index)
    return JSONResponse({"prompt_pack": pack})


@app.post("/lint", response_class=HTMLResponse)
def lint_route(
    request: Request,
    proposal_text: str = Form(""),
    mode: str = Form("detailed"),
) -> HTMLResponse:
    """Run live anti-slop & honesty gate validation on edited proposal text."""
    portfolio = json.loads(_get_portfolio_path(request).read_text(encoding="utf-8"))
    report = lint_proposal(proposal_text, mode=mode, portfolio=portfolio)
    return templates.TemplateResponse(
        request,
        "partials/lint_report.html",
        {"lint_report": report},
    )


@app.post("/save", response_class=HTMLResponse)
def save_route(
    request: Request,
    job_id: str = Form(""),
    upwork_url: str = Form(""),
    title: str = Form(...),
    budget: str = Form(""),
    track: str = Form("other"),
    job_description: str = Form(""),
    screening_questions: str = Form(""),
    mode: str = Form("detailed"),
    proposal_text: str = Form(""),
    matched_projects: str = Form(""),
    status: str = Form("shortlisted"),
    connects_cost: int = Form(0),
    notes: str = Form(""),
    deconstruction_json: str = Form(""),
    draft_json: str = Form(""),
) -> HTMLResponse:
    """Persist edited proposal + job details into tracker.db and re-export LEDGER.md."""
    parsed_job_id = int(job_id) if job_id.strip().isdigit() else None
    matched_list = [p.strip() for p in matched_projects.split(",") if p.strip()]
    questions = _parse_questions(screening_questions)

    saved_id = db.upsert_job_and_proposal(
        job_id=parsed_job_id,
        upwork_url=upwork_url,
        title=title,
        track=track or "other",
        budget=budget,
        matched_projects=matched_list,
        proposal_text=proposal_text,
        job_description=job_description,
        screening_questions=questions,
        mode=mode or "detailed",
        status=status or "shortlisted",
        connects_cost=connects_cost,
        notes=notes if notes.strip() else None,
        deconstruction_json=deconstruction_json,
        draft_json=draft_json,
        db_path=_get_db_path(request),
        ledger_path=_get_ledger_path(request),
    )

    saved_job = db.get_job(saved_id, db_path=_get_db_path(request))
    assert saved_job is not None
    lint_report = _build_initial_lint(saved_job, _get_portfolio_path(request))

    response = templates.TemplateResponse(
        request,
        "partials/workspace.html",
        {
            "job": saved_job,
            "lint_report": lint_report,
            "status_banner": f"Saved Job #{saved_id} to tracker.db and synced LEDGER.md.",
            "available_models": AVAILABLE_GEMINI_MODELS,
            "selected_model": _effective_selected_model(),
        },
    )
    response.headers["HX-Trigger"] = "jobsUpdated"
    return response


@app.post("/jobs/{job_id}/status", response_class=HTMLResponse)
def update_status_route(
    request: Request,
    job_id: int,
    status: str = Form(...),
    connects_cost: int = Form(0),
    notes: str = Form(""),
) -> HTMLResponse:
    """Update funnel status / Connects cost in tracker.db and re-export LEDGER.md."""
    try:
        updated = db.update_job_status(
            job_id=job_id,
            status=status,
            connects_cost=connects_cost,
            notes=notes if notes != "" else None,
            db_path=_get_db_path(request),
            ledger_path=_get_ledger_path(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    lint_report = _build_initial_lint(updated, _get_portfolio_path(request))
    response = templates.TemplateResponse(
        request,
        "partials/workspace.html",
        {
            "job": updated,
            "lint_report": lint_report,
            "status_banner": f"Updated #{job_id} -> `{status}` ({updated['connects_cost']} Connects) & synced LEDGER.md.",
            "available_models": AVAILABLE_GEMINI_MODELS,
            "selected_model": _effective_selected_model(),
        },
    )
    response.headers["HX-Trigger"] = "jobsUpdated"
    return response


@app.get("/proof", response_class=HTMLResponse)
def proof_explorer(request: Request) -> HTMLResponse:
    """Render the Proof Explorer page displaying all indexed built projects."""
    proof_index = load_proof_index(_get_proof_path(request))
    return templates.TemplateResponse(
        request,
        "proof.html",
        {
            "active_nav": "proof",
            "proof_index": proof_index,
            "api_configured": bool(_effective_api_key()),
            "rebuilt_message": None,
        },
    )


@app.post("/proof/rebuild", response_class=HTMLResponse)
def rebuild_proof_route(request: Request) -> HTMLResponse:
    """Re-parse portfolio.json and Mahmoud Attia Complete.md into proof_chunks.json."""
    proof_index = write_proof_index(
        output_path=_get_proof_path(request),
        portfolio_path=_get_portfolio_path(request),
    )
    return templates.TemplateResponse(
        request,
        "proof.html",
        {
            "active_nav": "proof",
            "proof_index": proof_index,
            "api_configured": bool(_effective_api_key()),
            "rebuilt_message": f"Rebuilt proof_chunks.json ({len(proof_index.projects)} built projects).",
        },
    )
