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
LengthChoice = Literal["auto", "concise", "detailed", "architecture"]
StrategyType = Literal[
    "auto",
    "evidence_first",
    "thinker_architecture",
    "executive_summary",
    "surgical_fix",
]
ConcreteStrategyType = Literal[
    "evidence_first",
    "thinker_architecture",
    "executive_summary",
    "surgical_fix",
]
OpenerStyleType = Literal["auto", "snappy_hook", "high_level_summary", "direct_evidence"]
ConcreteOpenerStyleType = Literal["snappy_hook", "high_level_summary", "direct_evidence"]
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
    mode: LengthChoice = "auto"
    strategy: StrategyType = "auto"
    opener_style: OpenerStyleType = "auto"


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
    client_persona: Literal["technical_lead", "non_technical_founder", "agency_pm", "unknown"] = (
        Field(
            default="unknown",
            description="Likely reader profile to calibrate vocabulary depth vs outcome focus.",
        )
    )
    hiring_objective: ConcreteStrategyType = Field(
        default="evidence_first",
        description="Primary hiring objective inferred from the post (evidence_first, thinker_architecture, executive_summary, or surgical_fix).",
    )
    recommended_opener: ConcreteOpenerStyleType = Field(
        default="snappy_hook",
        description="Best opening style for this post (snappy_hook, high_level_summary, or direct_evidence).",
    )
    strategy_rationale: str = Field(
        default="",
        description="2-4 sentences explaining why this hiring objective, opener style, and length tier fit this client.",
    )
    buying_psychology: str = Field(
        default="",
        description="What the client is really buying or afraid of beneath the surface post (e.g., burned by past dev, vague fixed-price scope risk, hunting for proven domain track record, testing systems judgment).",
    )
    what_to_emphasize: list[str] = Field(
        default_factory=list,
        description="2-3 concrete proof angles, mechanisms, or positioning points from Mahmoud's built work to put front and center.",
    )
    what_to_hold_back: list[str] = Field(
        default_factory=list,
        description="1-2 things NOT to give away for free (e.g. full schema/blueprint) or positioning traps to avoid on this specific post.",
    )
    key_decisions_to_tease: list[str] = Field(
        default_factory=list,
        description="2-3 high-level architectural decisions, tradeoffs, or failure modes to surface without giving a free blueprint.",
    )
    preview_hook_angle: str = Field(
        default="",
        description="Sharpest opening angle tailored to recommended_opener.",
    )
    poc_offer: str = Field(
        default="",
        description="Optional low-risk micro-PoC offer only when it fits naturally.",
    )
    likely_objection: str = Field(
        default="",
        description="Primary hesitation the client may have (store review, latency, legacy migration, timeline).",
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

    hook: str = Field(
        description="Opening 1-2 sentences matching the chosen opening style (snappy hook, high-level summary, or direct evidence)."
    )
    strategy_used: str = Field(
        default="",
        description="Active pitch strategy applied in this draft.",
    )
    opener_used: str = Field(
        default="",
        description="Active opening style applied in this draft.",
    )
    poc_angle_used: str = Field(
        default="",
        description="Optional short summary of any micro-PoC or Milestone-1 de-risking offer included.",
    )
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
