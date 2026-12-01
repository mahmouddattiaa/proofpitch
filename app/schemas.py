"""Pydantic schemas for proof indexing, job deconstruction, drafting, and linting."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TrackType = Literal[
    "mobile_native",
    "fullstack_transactional",
    "ai_python_automation",
    "other",
]
ModeType = Literal["concise", "detailed", "architecture"]
StatusType = Literal[
    "shortlisted",
    "prospect",
    "applied",
    "viewed",
    "replied",
    "interview",
    "hired",
    "rejected",
    "skipped",
]


class ProofChunk(BaseModel):
    """Deep grounded engineering evidence for one built project."""

    id: str
    name: str
    track: TrackType
    status: str
    case_study_url: str | None = None
    live_url: str | None = None
    tags: list[str] = Field(default_factory=list)
    stack: list[str] = Field(default_factory=list)
    one_liner: str
    summary: str = ""
    architecture: str = ""
    key_technical_decisions: str = ""
    hard_problems_solved: list[str] = Field(default_factory=list)
    api_or_data_models: str = ""
    cv_bullets: list[str] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)


class ProofIndex(BaseModel):
    """Full proof index compiled from portfolio.json and Mahmoud Attia Complete.md."""

    generated_at: str
    profile: dict[str, Any] = Field(default_factory=dict)
    engineering_signature: str = ""
    working_process: str = ""
    projects: list[ProofChunk] = Field(default_factory=list)


class JobInput(BaseModel):
    """Normalized input describing an Upwork job to analyze and draft for."""

    job_id: int | None = None
    upwork_url: str = ""
    title: str
    budget: str = ""
    track: str = "other"
    job_description: str
    screening_questions: list[str] = Field(default_factory=list)
    mode: ModeType = "detailed"


class JobDeconstruction(BaseModel):
    """Structured technical breakdown of an Upwork job posting."""

    core_goal: str = Field(description="1-2 sentence summary of what the client needs shipped.")
    explicit_requirements: list[str] = Field(
        default_factory=list,
        description="Concrete deliverables, features, and integrations explicitly requested.",
    )
    implicit_technical_risks: list[str] = Field(
        default_factory=list,
        description="Edge cases, race conditions, security, latency, or deployment risks not stated outright.",
    )
    detected_stack: list[str] = Field(
        default_factory=list,
        description="Languages, frameworks, APIs, databases, or hardware mentioned or implied.",
    )
    recommended_track: TrackType = "other"
    recommended_mode: ModeType = "detailed"
    screening_questions_detected: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)


class RequirementPlanItem(BaseModel):
    """Maps one client requirement to concrete execution steps and verified proof."""

    requirement: str
    approach: str
    proof_project_id: str | None = None


class ScreeningAnswer(BaseModel):
    """Grounded answer to one client screening question."""

    question: str
    answer: str


class ProposalDraft(BaseModel):
    """Structured proposal draft produced by Gemini Stage 2."""

    hook: str = Field(description="First 2 lines visible in Upwork preview; addresses bottleneck/goal directly.")
    requirement_plan: list[RequirementPlanItem] = Field(default_factory=list)
    matched_projects: list[str] = Field(
        default_factory=list,
        description="Project IDs from the proof index cited in this proposal.",
    )
    week_one_plan: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    proposal_body: str = Field(
        description="Complete ready-to-paste Upwork cover letter body without screening questions section."
    )
    screening_answers: list[ScreeningAnswer] = Field(default_factory=list)


class LintIssue(BaseModel):
    """Single rule violation or style warning detected by the anti-slop/honesty linter."""

    severity: Literal["error", "warning"]
    code: str
    message: str
    match: str | None = None


class LintReport(BaseModel):
    """Summary result of running anti-slop and honesty checks on a draft."""

    passed: bool
    word_count: int
    errors: list[LintIssue] = Field(default_factory=list)
    warnings: list[LintIssue] = Field(default_factory=list)
