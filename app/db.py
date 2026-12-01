"""SQLite tracker and Markdown ledger bridge for ProofPitch."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import ledger
from app.config import LEDGER_PATH, TRACKER_DB_PATH

PROPOSAL_ARTIFACTS_SQL = """
CREATE TABLE IF NOT EXISTS proposal_artifacts (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    job_description TEXT DEFAULT '',
    screening_questions_json TEXT DEFAULT '[]',
    mode TEXT DEFAULT 'detailed',
    deconstruction_json TEXT DEFAULT '',
    draft_json TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    """Return current UTC ISO-8601 timestamp without microseconds."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_url(url: str) -> str:
    """Normalize Upwork URLs identically to the ledger tracker."""
    return ledger.normalize_url(url)


def get_connection(db_path: Path = TRACKER_DB_PATH) -> sqlite3.Connection:
    """Open SQLite DB, ensure jobs + proposal_artifacts tables exist, and enable FK."""
    conn = ledger.get_connection(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(PROPOSAL_ARTIFACTS_SQL)
    conn.commit()
    return conn


def sync_ledger(conn: sqlite3.Connection, ledger_path: Path = LEDGER_PATH) -> None:
    """Regenerate LEDGER.md using the canonical 3-section renderer."""
    ledger.render_ledger(conn, ledger_path)


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row from jobs + proposal_artifacts into a template-friendly dict."""
    d = dict(row)
    try:
        d["matched_projects_list"] = json.loads(d.get("matched_projects") or "[]")
    except json.JSONDecodeError:
        d["matched_projects_list"] = []

    try:
        d["screening_questions_list"] = json.loads(d.get("screening_questions_json") or "[]")
    except json.JSONDecodeError:
        d["screening_questions_list"] = []

    d["deconstruction"] = None
    if d.get("deconstruction_json"):
        try:
            d["deconstruction"] = json.loads(d["deconstruction_json"])
        except json.JSONDecodeError:
            d["deconstruction"] = None

    d["draft"] = None
    if d.get("draft_json"):
        try:
            d["draft"] = json.loads(d["draft_json"])
        except json.JSONDecodeError:
            d["draft"] = None

    return d


def list_jobs(
    status_filter: str = "all",
    db_path: Path = TRACKER_DB_PATH,
) -> list[dict[str, Any]]:
    """Return jobs grouped/filtered by open, applied, dismissed, or all."""
    where_clause = ""
    params: tuple[Any, ...] = ()
    if status_filter == "open":
        where_clause = "WHERE j.status IN ('shortlisted', 'prospect')"
    elif status_filter == "applied":
        where_clause = "WHERE j.status IN ('applied', 'viewed', 'replied', 'interview', 'hired')"
    elif status_filter == "dismissed":
        where_clause = "WHERE j.status IN ('rejected', 'skipped')"

    query = f"""
        SELECT
            j.*,
            pa.job_description,
            pa.screening_questions_json,
            pa.mode,
            pa.deconstruction_json,
            pa.draft_json
        FROM jobs j
        LEFT JOIN proposal_artifacts pa ON pa.job_id = j.id
        {where_clause}
        ORDER BY j.id DESC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_job(job_id: int, db_path: Path = TRACKER_DB_PATH) -> dict[str, Any] | None:
    """Load one job + its proposal_artifacts by job ID."""
    query = """
        SELECT
            j.*,
            pa.job_description,
            pa.screening_questions_json,
            pa.mode,
            pa.deconstruction_json,
            pa.draft_json
        FROM jobs j
        LEFT JOIN proposal_artifacts pa ON pa.job_id = j.id
        WHERE j.id = ?
    """
    with get_connection(db_path) as conn:
        row = conn.execute(query, (job_id,)).fetchone()
    return _row_to_dict(row) if row is not None else None


def save_proposal_artifacts(
    job_id: int,
    job_description: str,
    screening_questions: list[str],
    mode: str,
    deconstruction_json: str = "",
    draft_json: str = "",
    db_path: Path = TRACKER_DB_PATH,
) -> None:
    """Persist structured deconstruction and draft artifacts for an existing job."""
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO proposal_artifacts (
                job_id, job_description, screening_questions_json, mode,
                deconstruction_json, draft_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                job_description = excluded.job_description,
                screening_questions_json = excluded.screening_questions_json,
                mode = excluded.mode,
                deconstruction_json = CASE
                    WHEN excluded.deconstruction_json != '' THEN excluded.deconstruction_json
                    ELSE proposal_artifacts.deconstruction_json
                END,
                draft_json = CASE
                    WHEN excluded.draft_json != '' THEN excluded.draft_json
                    ELSE proposal_artifacts.draft_json
                END,
                updated_at = excluded.updated_at
            """,
            (
                job_id,
                job_description,
                json.dumps(screening_questions),
                mode,
                deconstruction_json,
                draft_json,
                now,
            ),
        )
        conn.commit()


def upsert_job_and_proposal(
    *,
    job_id: int | None,
    upwork_url: str,
    title: str,
    track: str,
    budget: str,
    matched_projects: list[str],
    proposal_text: str,
    job_description: str,
    screening_questions: list[str],
    mode: str,
    status: str = "shortlisted",
    connects_cost: int = 0,
    notes: str | None = None,
    score: float | None = None,
    deconstruction_json: str = "",
    draft_json: str = "",
    db_path: Path = TRACKER_DB_PATH,
    ledger_path: Path = LEDGER_PATH,
) -> int:
    """Insert or update a job and its proposal artifacts, then regenerate LEDGER.md."""
    now = utc_now_iso()
    norm_url = normalize_url(upwork_url) if upwork_url.strip() else ""
    if not norm_url:
        norm_url = f"https://www.upwork.com/jobs/~manual-{int(datetime.now(timezone.utc).timestamp())}"

    projects_json = json.dumps([p for p in matched_projects if p])

    with get_connection(db_path) as conn:
        existing = None
        if job_id is not None:
            existing = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if existing is None:
            existing = conn.execute("SELECT * FROM jobs WHERE upwork_url = ?", (norm_url,)).fetchone()

        if existing is not None:
            target_id = int(existing["id"])
            new_notes = notes if notes is not None else (existing["notes"] or "")
            new_score = score if score is not None else existing["score"]
            new_projects = projects_json if matched_projects else (existing["matched_projects"] or "[]")
            conn.execute(
                """
                UPDATE jobs
                SET upwork_url = ?, title = ?, track = ?, budget = ?, score = ?,
                    matched_projects = ?, proposal_text = ?, connects_cost = ?,
                    status = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    norm_url,
                    title.strip(),
                    track,
                    budget.strip(),
                    new_score,
                    new_projects,
                    proposal_text,
                    connects_cost,
                    status,
                    new_notes,
                    now,
                    target_id,
                ),
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO jobs (
                    upwork_url, title, track, budget, score, matched_projects,
                    proposal_text, connects_cost, status, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    norm_url,
                    title.strip(),
                    track,
                    budget.strip(),
                    score,
                    projects_json,
                    proposal_text,
                    connects_cost,
                    status,
                    notes or "",
                    now,
                    now,
                ),
            )
            target_id = int(cursor.lastrowid)

        conn.execute(
            """
            INSERT INTO proposal_artifacts (
                job_id, job_description, screening_questions_json, mode,
                deconstruction_json, draft_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                job_description = excluded.job_description,
                screening_questions_json = excluded.screening_questions_json,
                mode = excluded.mode,
                deconstruction_json = CASE
                    WHEN excluded.deconstruction_json != '' THEN excluded.deconstruction_json
                    ELSE proposal_artifacts.deconstruction_json
                END,
                draft_json = CASE
                    WHEN excluded.draft_json != '' THEN excluded.draft_json
                    ELSE proposal_artifacts.draft_json
                END,
                updated_at = excluded.updated_at
            """,
            (
                target_id,
                job_description,
                json.dumps(screening_questions),
                mode,
                deconstruction_json,
                draft_json,
                now,
            ),
        )
        conn.commit()
        sync_ledger(conn, ledger_path)
    return target_id


def update_job_status(
    job_id: int,
    status: str,
    connects_cost: int | None = None,
    notes: str | None = None,
    db_path: Path = TRACKER_DB_PATH,
    ledger_path: Path = LEDGER_PATH,
) -> dict[str, Any]:
    """Update status, connects, and optional notes for a job, then re-export LEDGER.md."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise ValueError(f"Job #{job_id} not found.")
        new_connects = connects_cost if connects_cost is not None else (row["connects_cost"] or 0)
        new_notes = notes if notes is not None else (row["notes"] or "")
        conn.execute(
            """
            UPDATE jobs
            SET status = ?, connects_cost = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, new_connects, new_notes, utc_now_iso(), job_id),
        )
        conn.commit()
        sync_ledger(conn, ledger_path)
    updated = get_job(job_id, db_path=db_path)
    assert updated is not None
    return updated
