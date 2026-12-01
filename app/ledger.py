"""Self-contained SQLite jobs schema and 3-section Markdown ledger renderer."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

VALID_STATUSES = (
    "shortlisted",
    "prospect",
    "applied",
    "viewed",
    "replied",
    "interview",
    "hired",
    "rejected",
    "skipped",
)

STATUS_PRIORITY = {
    "shortlisted": 1,
    "prospect": 2,
    "applied": 3,
    "viewed": 4,
    "replied": 5,
    "interview": 6,
    "hired": 7,
    "rejected": 8,
    "skipped": 9,
}

OPEN_STATUSES = ("shortlisted", "prospect")
ACTIVE_STATUSES = ("applied", "viewed", "replied", "interview", "hired")
DISMISSED_STATUSES = ("rejected", "skipped")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    upwork_url TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    track TEXT NOT NULL,
    budget TEXT,
    score REAL,
    matched_projects TEXT,
    proposal_text TEXT,
    connects_cost INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'shortlisted',
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_url(url: str) -> str:
    """Strip whitespace and trailing query/fragment noise when normalizing a job URL."""
    cleaned = url.strip()
    if "?" in cleaned:
        cleaned = cleaned.split("?", 1)[0]
    return cleaned.rstrip("/")


def _md_cell(value: str | None) -> str:
    """Escape pipes and collapse newlines for safe Markdown table cells."""
    if not value:
        return "-"
    return " ".join(value.replace("|", "\\|").splitlines()).strip()


def _format_projects(raw_projects: str | None) -> str:
    """Format matched_projects JSON array into a readable string."""
    try:
        projects = json.loads(raw_projects or "[]")
        return ", ".join(projects) if projects else "-"
    except json.JSONDecodeError:
        return raw_projects or "-"


def get_connection(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection and ensure the jobs table exists."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA_SQL)
    conn.commit()
    return conn


def _sort_rows(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """Sort rows by status priority, descending score, and descending ID."""
    return sorted(
        rows,
        key=lambda r: (
            STATUS_PRIORITY.get(r["status"], 99),
            -(r["score"] if r["score"] is not None else -1.0),
            -r["id"],
        ),
    )


def render_ledger(conn: sqlite3.Connection, ledger_path: Path) -> None:
    """Write a permanent 3-section Markdown ledger synced with the SQLite jobs table."""
    rows = conn.execute("SELECT * FROM jobs").fetchall()
    rows_sorted = _sort_rows(rows)

    counts = {s: 0 for s in VALID_STATUSES}
    total_connects = 0
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        total_connects += r["connects_cost"] or 0

    open_rows = [r for r in rows_sorted if r["status"] in OPEN_STATUSES]
    active_rows = [r for r in rows_sorted if r["status"] in ACTIVE_STATUSES]
    dismissed_rows = [r for r in rows_sorted if r["status"] in DISMISSED_STATUSES]

    replies = counts["replied"] + counts["interview"] + counts["hired"]
    lines: list[str] = [
        "# Upwork Scout — Prospects & Proposals Ledger",
        "",
        f"_Last synced: {utc_now_iso()} | Source: `{ledger_path.parent.name}/tracker.db`_",
        "",
        "## Funnel Summary",
        "",
        (
            f"- **Total Tracked:** {len(rows)} | "
            f"**Open Queue:** {len(open_rows)} | "
            f"**Applied:** {len(active_rows)} | "
            f"**Replies+:** {replies} | "
            f"**Dismissed/Rejected:** {len(dismissed_rows)} | "
            f"**Connects Spent:** {total_connects}"
        ),
        "",
        "## 1. Open Queue — Ready to Apply",
        "",
        "| ID | Status | Score | Track | Budget | Job | Matched Projects | Notes |",
        "|---:|:---|---:|:---|:---|:---|:---|:---|",
    ]

    if not open_rows:
        lines.append("| - | - | - | - | - | _Open queue is empty — run a scout to add new leads._ | - | - |")
    else:
        for r in open_rows:
            score_str = f"{r['score']:.1f}" if r["score"] is not None else "-"
            job_link = f"[{_md_cell(r['title'])}]({r['upwork_url']})"
            lines.append(
                f"| {r['id']} | `{r['status']}` | {score_str} | `{r['track']}` | "
                f"{_md_cell(r['budget'])} | {job_link} | {_md_cell(_format_projects(r['matched_projects']))} | "
                f"{_md_cell(r['notes'])} |"
            )

    open_drafts = [r for r in open_rows if (r["proposal_text"] or "").strip()]
    lines.extend(["", "### Ready-to-Paste Proposals", ""])
    if not open_drafts:
        lines.append("_No unapplied proposals waiting in the queue._")
    else:
        for r in open_drafts:
            score_str = f"{r['score']:.1f}/10" if r["score"] is not None else "unscored"
            lines.extend(
                [
                    f"#### #{r['id']} — {r['title']}",
                    "",
                    (
                        f"- **URL:** {r['upwork_url']}\n"
                        f"- **Status:** `{r['status']}` | **Score:** {score_str} | "
                        f"**Budget:** {r['budget'] or 'unspecified'}"
                    ),
                    "",
                    "```text",
                    r["proposal_text"].strip(),
                    "```",
                    "",
                ]
            )

    lines.extend(
        [
            "",
            "## 2. Applied & Active Pipeline",
            "",
            "| ID | Status | Score | Connects | Track | Budget | Job | Notes |",
            "|---:|:---|---:|---:|:---|:---|:---|:---|",
        ]
    )
    if not active_rows:
        lines.append("| - | - | - | - | - | - | _No applications logged yet._ | - |")
    else:
        for r in active_rows:
            score_str = f"{r['score']:.1f}" if r["score"] is not None else "-"
            job_link = f"[{_md_cell(r['title'])}]({r['upwork_url']})"
            lines.append(
                f"| {r['id']} | `{r['status']}` | {score_str} | {r['connects_cost'] or 0} | "
                f"`{r['track']}` | {_md_cell(r['budget'])} | {job_link} | {_md_cell(r['notes'])} |"
            )

    lines.extend(
        [
            "",
            "## 3. Dismissed / Rejected Archive",
            "",
            "| ID | Status | Score | Track | Budget | Job | Reason / Notes |",
            "|---:|:---|---:|:---|:---|:---|:---|",
        ]
    )
    if not dismissed_rows:
        lines.append("| - | - | - | - | - | _No dismissed or rejected jobs yet._ | - |")
    else:
        for r in dismissed_rows:
            score_str = f"{r['score']:.1f}" if r["score"] is not None else "-"
            job_link = f"[{_md_cell(r['title'])}]({r['upwork_url']})"
            lines.append(
                f"| {r['id']} | `{r['status']}` | {score_str} | `{r['track']}` | "
                f"{_md_cell(r['budget'])} | {job_link} | {_md_cell(r['notes'])} |"
            )

    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
