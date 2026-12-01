"""Tests for standalone SQLite tracker + proposal_artifacts bridge and LEDGER.md sync."""

from __future__ import annotations

from pathlib import Path

from app import db


def test_upsert_syncs_ledger_and_tracks_connects(tmp_path: Path) -> None:
    test_db = tmp_path / "tracker.db"
    test_ledger = tmp_path / "LEDGER.md"

    job_id = db.upsert_job_and_proposal(
        job_id=None,
        upwork_url="https://www.upwork.com/jobs/~0299999999999999999?source=search",
        title="NestJS + PostgreSQL Healthcare Backend",
        track="fullstack_transactional",
        budget="$1,500 fixed",
        matched_projects=["medconnect-egypt", "stayease"],
        proposal_text="Grounded technical proposal mentioning MedConnect Egypt.",
        job_description="Need encrypted patient ID lookups and RBAC in NestJS.",
        screening_questions=["How do you index encrypted PII?"],
        mode="detailed",
        status="shortlisted",
        connects_cost=0,
        notes="High fit",
        score=8.4,
        deconstruction_json='{"core_goal":"Build healthcare backend"}',
        draft_json='{"hook":"Avoid plaintext PII indexes."}',
        db_path=test_db,
        ledger_path=test_ledger,
    )

    loaded = db.get_job(job_id, db_path=test_db)
    assert loaded is not None
    assert loaded["upwork_url"] == "https://www.upwork.com/jobs/~0299999999999999999"
    assert loaded["screening_questions_list"] == ["How do you index encrypted PII?"]
    assert loaded["deconstruction"]["core_goal"] == "Build healthcare backend"
    assert test_ledger.exists()
    ledger_text = test_ledger.read_text(encoding="utf-8")
    assert "NestJS + PostgreSQL Healthcare Backend" in ledger_text
    assert "## 1. Open Queue — Ready to Apply" in ledger_text

    # Update to applied with Connects and confirm LEDGER moves it to Section 2
    updated = db.update_job_status(
        job_id=job_id,
        status="applied",
        connects_cost=12,
        db_path=test_db,
        ledger_path=test_ledger,
    )
    assert updated["status"] == "applied"
    assert updated["connects_cost"] == 12
    updated_ledger = test_ledger.read_text(encoding="utf-8")
    assert "| 1 | `applied` | 8.4 | 12 |" in updated_ledger
    assert "**Submitted bids**" not in updated_ledger
    assert "**Applied:** 1" in updated_ledger
    assert "**Connects Spent:** 12" in updated_ledger
