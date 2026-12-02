"""Anti-slop and honesty linter for drafted Upwork proposals."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import PORTFOLIO_JSON_PATH
from app.schemas import LintIssue, LintReport

BANNED_TERM_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("banned_senior", "Never use the title 'Senior'. Use 'Full-Stack & Mobile Software Engineer'.", re.compile(r"\bsenior\b", re.IGNORECASE)),
    ("banned_mostaql", "Never mention or reference 'Mostaql'.", re.compile(r"\bmostaql\b", re.IGNORECASE)),
    ("banned_faseeh", "Never use 'Faseeh'. Always use 'Aksira'.", re.compile(r"\bfaseeh\b", re.IGNORECASE)),
]

GENERIC_OPENERS: list[re.Pattern[str]] = [
    re.compile(r"\bi hope this (message|email|note) finds you well\b", re.IGNORECASE),
    re.compile(r"\bdear hiring manager\b", re.IGNORECASE),
    re.compile(r"\bi am a passionate\b", re.IGNORECASE),
    re.compile(r"\blook no further\b", re.IGNORECASE),
    re.compile(r"\bi am excited to apply\b", re.IGNORECASE),
    re.compile(r"\bi read your job description carefully\b", re.IGNORECASE),
    re.compile(r"^\s*(?:building|developing|creating)\s+a\s+.{3,80}\s+requires\b", re.IGNORECASE),
    re.compile(r"\bas a full-stack\s*&\s*mobile software engineer,\s*i recently built\b", re.IGNORECASE),
]

AI_CLICHES: list[re.Pattern[str]] = [
    re.compile(r"\bdelve\b", re.IGNORECASE),
    re.compile(r"\bleverage\b", re.IGNORECASE),
    re.compile(r"\bcutting-edge\b", re.IGNORECASE),
    re.compile(r"\bseamless(?:ly)?\b", re.IGNORECASE),
    re.compile(r"\bgame-changer\b", re.IGNORECASE),
    re.compile(r"\brobust and scalable\b", re.IGNORECASE),
    re.compile(r"\belevate\b", re.IGNORECASE),
    re.compile(r"\btestament\b", re.IGNORECASE),
    re.compile(r"\bin today's fast-paced\b", re.IGNORECASE),
]

URL_RE = re.compile(r"https?://[^\s)\]>\"']+")

MODE_WORD_RANGES: dict[str, tuple[int, int]] = {
    "concise": (100, 200),
    "detailed": (180, 340),
    "architecture": (280, 480),
}


def build_verified_url_allowlist(portfolio: dict[str, Any]) -> set[str]:
    """Collect every verified external URL present in portfolio.json."""
    allowed: set[str] = set()
    profile = portfolio.get("profile", {})
    for key in ("portfolio_base_url", "upwork_url", "github_url", "linkedin_url"):
        val = (profile.get(key) or "").strip().rstrip("/")
        if val:
            allowed.add(val)

    for proj in portfolio.get("projects", []):
        for key in ("case_study_url", "live_url"):
            val = (proj.get(key) or "").strip().rstrip("/")
            if val:
                allowed.add(val)
    return allowed


def _main_proposal_body(text: str) -> str:
    """Exclude optional Screening Questions block when measuring proposal word count."""
    marker = re.search(
        r"^(?:###\s+Screening Questions\b|Screening Questions:?\s*$)",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if marker:
        return text[: marker.start()].strip()
    return text.strip()


def _normalize_extracted_url(url: str) -> str:
    """Strip trailing punctuation and trailing slash when comparing URLs."""
    return url.rstrip(".,;:!?)").rstrip("/")


def lint_proposal(
    text: str,
    mode: str = "detailed",
    portfolio: dict[str, Any] | None = None,
    portfolio_path: Path = PORTFOLIO_JSON_PATH,
) -> LintReport:
    """Validate honesty guardrails, verified URLs, AI slop tells, and word count."""
    if portfolio is None:
        portfolio = json.loads(portfolio_path.read_text(encoding="utf-8"))

    errors: list[LintIssue] = []
    warnings: list[LintIssue] = []

    # 1. Hard Errors: banned terms
    for code, message, pattern in BANNED_TERM_PATTERNS:
        match = pattern.search(text)
        if match:
            errors.append(
                LintIssue(severity="error", code=code, message=message, match=match.group(0))
            )

    # 2. Hard Errors: unverified URLs
    allowlist = build_verified_url_allowlist(portfolio)
    for raw_url in URL_RE.findall(text):
        cleaned = _normalize_extracted_url(raw_url)
        if cleaned not in allowlist:
            errors.append(
                LintIssue(
                    severity="error",
                    code="unverified_url",
                    message="URL is not in portfolio.json verified allowlist.",
                    match=cleaned,
                )
            )

    # 3. Soft Warnings: generic openers & AI clichés
    for pat in GENERIC_OPENERS:
        m = pat.search(text)
        if m:
            warnings.append(
                LintIssue(
                    severity="warning",
                    code="generic_opener",
                    message="Avoid generic openers; lead with a specific technical bottleneck.",
                    match=m.group(0),
                )
            )

    for pat in AI_CLICHES:
        m = pat.search(text)
        if m:
            warnings.append(
                LintIssue(
                    severity="warning",
                    code="ai_cliche",
                    message=f"Replace AI cliché '{m.group(0)}' with concrete engineering mechanism.",
                    match=m.group(0),
                )
            )

    # 4. Soft Warnings: punctuation tells
    em_dashes = text.count("—")
    if em_dashes > 3:
        warnings.append(
            LintIssue(
                severity="warning",
                code="excess_em_dash",
                message=f"Found {em_dashes} em-dashes (max recommended: 3).",
                match=str(em_dashes),
            )
        )

    exclamations = text.count("!")
    if exclamations > 2:
        warnings.append(
            LintIssue(
                severity="warning",
                code="excess_exclamation",
                message=f"Found {exclamations} exclamation marks (max recommended: 2).",
                match=str(exclamations),
            )
        )

    # 4b. Soft Warnings: raw Markdown syntax (Upwork cover letters are plain text)
    md_patterns = [
        re.compile(r"\*\*[^*\n]+\*\*"),
        re.compile(r"`[^`\n]+`"),
        re.compile(r"^#{1,6}\s+\S+", re.MULTILINE),
        re.compile(r"\[[^\]]+\]\(https?://[^)\s]+\)"),
    ]
    for md_pat in md_patterns:
        md_match = md_pat.search(text)
        if md_match:
            warnings.append(
                LintIssue(
                    severity="warning",
                    code="markdown_syntax",
                    message="Remove Markdown syntax (**bold**, `code`, #, [label](url)) before pasting to Upwork.",
                    match=md_match.group(0)[:40],
                )
            )
            break

    # 5. Mode word count check (main body only)
    body = _main_proposal_body(text)
    words = re.findall(r"\S+", body)
    word_count = len(words)
    low, high = MODE_WORD_RANGES.get(mode, MODE_WORD_RANGES["detailed"])
    if word_count < low:
        warnings.append(
            LintIssue(
                severity="warning",
                code="word_count_low",
                message=f"Proposal body is {word_count} words; '{mode}' target is {low}-{high} words.",
                match=str(word_count),
            )
        )
    elif word_count > high:
        warnings.append(
            LintIssue(
                severity="warning",
                code="word_count_high",
                message=f"Proposal body is {word_count} words; '{mode}' target is {low}-{high} words.",
                match=str(word_count),
            )
        )

    return LintReport(
        passed=len(errors) == 0,
        word_count=word_count,
        errors=errors,
        warnings=warnings,
    )
