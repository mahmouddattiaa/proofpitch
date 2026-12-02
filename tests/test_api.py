"""Integration tests for FastAPI routes with isolated temp DB and mocked Gemini client."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.generator import strip_markdown_for_upwork
from app.indexer import write_proof_index
from app.main import app
from app.schemas import (
    JobDeconstruction,
    ProposalDraft,
    RequirementPlanItem,
    ScreeningAnswer,
)


class _FakeModels:
    def __init__(self, *, fail_first_model: str | None = None) -> None:
        self.calls: list[str] = []
        self.fail_first_model = fail_first_model

    def generate_content(self, *, model: str, contents: str, config: object) -> SimpleNamespace:
        self.calls.append(model)
        if self.fail_first_model and model == self.fail_first_model:
            raise RuntimeError("503 UNAVAILABLE: simulated demand spike")

        schema = getattr(config, "response_schema", None)
        if schema is JobDeconstruction:
            parsed = JobDeconstruction(
                core_goal="Build an offline-first POS/mobile bridge with retry-safe sync.",
                explicit_requirements=["Offline storage queue", "Thermal receipt printing"],
                implicit_technical_risks=["Duplicate submits on flaky cellular connections"],
                detected_stack=["React Native", "Java", "Android"],
                client_persona="technical_lead",
                preview_hook_angle="Cellular dropouts at checkout cause duplicate charges unless queued with client UUIDs.",
                poc_offer="60-second Loom walkthrough of the AsyncStorage + Java Intent queue flow",
                likely_objection="Fear of Android terminal hardware SDK timeouts",
                recommended_track="mobile_native",
                recommended_mode="detailed",
                screening_questions_detected=["How do you handle offline outages?"],
                red_flags=[],
            )
            return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json())

        body_words = [
            "Cellular", "dropouts", "at", "checkout", "cause", "duplicate", "transactions", "unless",
            "each", "receipt", "is", "queued", "locally", "with", "a", "client", "UUID.",
            "In", "QuickChargingPOS",
            "(https://personal-portfilio-5rn.pages.dev/work/quickchargingpos/),",
            "I", "built", "an", "append-only", "AsyncStorage", "queue", "paired", "with",
            "NamiPayModule", "in", "Java", "for", "signed", "Android", "Intents", "and",
            "Sunmi", "ESC/POS", "printing.",
        ]
        while len(body_words) < 215:
            body_words.extend(["Idempotent", "queue", "flushing", "prevents", "double", "billing."])
        parsed_draft = ProposalDraft(
            hook="Cellular dropouts at checkout cause duplicate transactions unless each receipt uses a client UUID.",
            poc_angle_used="60-second Loom walkthrough of the AsyncStorage + Java Intent queue flow",
            requirement_plan=[
                RequirementPlanItem(
                    requirement="Offline storage queue",
                    approach="Append-only local queue with UUID idempotency keys.",
                    proof_project_id="quickchargingpos",
                )
            ],
            matched_projects=["quickchargingpos"],
            week_one_plan=["Day 1 contract schema", "Day 3 working queue build", "Day 7 hardware test"],
            clarifying_questions=["Which terminal SDK version are you targeting?"],
            proposal_body=" ".join(body_words),
            screening_answers=[
                ScreeningAnswer(
                    question="How do you handle offline outages?",
                    answer="Queue records locally with client-generated UUIDs and reconcile sequentially on reconnect.",
                )
            ],
        )
        return SimpleNamespace(parsed=parsed_draft, text=parsed_draft.model_dump_json())


class _FakeGeminiClient:
    def __init__(self, *, fail_first_model: str | None = None) -> None:
        self.models = _FakeModels(fail_first_model=fail_first_model)


def _configure_test_app(tmp_path: Path) -> TestClient:
    app.state.db_path = tmp_path / "tracker.db"
    app.state.ledger_path = tmp_path / "LEDGER.md"
    app.state.proof_path = tmp_path / "proof_chunks.json"
    app.state.gemini_client_override = _FakeGeminiClient()
    write_proof_index(output_path=app.state.proof_path)
    return TestClient(app)


def test_studio_routes_end_to_end(tmp_path: Path) -> None:
    client = _configure_test_app(tmp_path)

    home = client.get("/")
    assert home.status_code == 200
    assert "ProofPitch" in home.text
    assert 'name="model"' in home.text
    assert "gemini-3.8-flash" in home.text

    proof = client.get("/proof")
    assert proof.status_code == 200
    assert "QuickChargingPOS" in proof.text

    pack = client.post(
        "/prompt-pack",
        data={
            "title": "React Native POS Integration",
            "track": "mobile_native",
            "job_description": "Need React Native + Java Sunmi ESC/POS printing with offline queue.",
            "mode": "detailed",
        },
    )
    assert pack.status_code == 200
    assert "QuickChargingPOS" in pack.json()["prompt_pack"]

    generated = client.post(
        "/generate",
        data={
            "title": "React Native POS Integration",
            "budget": "$1,200",
            "track": "mobile_native",
            "job_description": "Need React Native + Java Sunmi ESC/POS printing with offline queue.",
            "screening_questions": "How do you handle offline outages?",
            "mode": "detailed",
            "model": "gemini-3.8-flash",
        },
    )
    assert generated.status_code == 200
    assert "HONESTY &amp; ANTI-SLOP PASS" in generated.text or "HONESTY & ANTI-SLOP PASS" in generated.text
    assert "QuickChargingPOS" in generated.text
    assert "Model: gemini-3.8-flash" in generated.text
    assert "Upwork Client Preview (First 200 Characters)" in generated.text
    assert "technical_lead" in generated.text
    assert "60-second Loom walkthrough" in generated.text
    assert "Fear of Android terminal hardware SDK timeouts" in generated.text

    lint_resp = client.post(
        "/lint",
        data={"proposal_text": "Senior Mostaql developer", "mode": "concise"},
    )
    assert lint_resp.status_code == 200
    assert "BLOCKED" in lint_resp.text

    saved = client.post(
        "/save",
        data={
            "title": "React Native POS Integration",
            "upwork_url": "https://www.upwork.com/jobs/~0288888888888888888",
            "budget": "$1,200",
            "track": "mobile_native",
            "job_description": "Need React Native + Java Sunmi ESC/POS printing with offline queue.",
            "screening_questions": "How do you handle offline outages?",
            "mode": "detailed",
            "proposal_text": "Grounded proposal body",
            "matched_projects": "quickchargingpos",
            "status": "shortlisted",
            "connects_cost": "0",
        },
    )
    assert saved.status_code == 200
    assert "Saved Job #1" in saved.text
    assert (tmp_path / "LEDGER.md").exists()

    jobs_partial = client.get("/partials/jobs?filter_by=open")
    assert jobs_partial.status_code == 200
    assert "React Native POS Integration" in jobs_partial.text


def test_strip_markdown_for_upwork_outputs_clean_plain_text() -> None:
    raw = (
        "### Architecture Plan\n\n"
        "**Step 1:** Use `Redis` locks like [StayEase](https://personal-portfilio-5rn.pages.dev/work/stayease/).\n"
        "* Safe retries\n"
        "* Zero double bookings\n"
    )
    cleaned = strip_markdown_for_upwork(raw)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "###" not in cleaned
    assert "](" not in cleaned
    assert "StayEase (https://personal-portfilio-5rn.pages.dev/work/stayease/)" in cleaned
    assert "- Safe retries" in cleaned


def test_model_picker_fallback_badge(tmp_path: Path) -> None:
    app.state.db_path = tmp_path / "tracker.db"
    app.state.ledger_path = tmp_path / "LEDGER.md"
    app.state.proof_path = tmp_path / "proof_chunks.json"
    app.state.gemini_client_override = _FakeGeminiClient(fail_first_model="gemini-3.8-flash")
    write_proof_index(output_path=app.state.proof_path)
    client = TestClient(app)

    resp = client.post(
        "/generate",
        data={
            "title": "POS Sync Fix",
            "track": "mobile_native",
            "job_description": "Fix offline sync race conditions in React Native POS app.",
            "mode": "detailed",
            "model": "gemini-3.8-flash",
        },
    )
    assert resp.status_code == 200
    assert "Model: gemini-3.5-flash-lite" in resp.text or "Model: gemini-3.1-flash-lite" in resp.text
    assert "fallback" in resp.text
