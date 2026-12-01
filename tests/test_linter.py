"""Tests for the anti-slop and honesty linter."""

from __future__ import annotations

import json

from app.config import PORTFOLIO_JSON_PATH
from app.linter import lint_proposal


def _portfolio() -> dict:
    return json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))


def test_linter_blocks_banned_terms_and_unverified_urls() -> None:
    bad_text = (
        "As a Senior engineer who worked on Mostaql and Faseeh, "
        "check my fake demo at https://example.com/fake-project."
    )
    report = lint_proposal(bad_text, mode="concise", portfolio=_portfolio())
    assert not report.passed
    codes = {err.code for err in report.errors}
    assert {"banned_senior", "banned_mostaql", "banned_faseeh", "unverified_url"} <= codes


def test_linter_flags_slop_warnings() -> None:
    slop_text = (
        "I hope this message finds you well! Let's delve into a cutting-edge, seamless, "
        "robust and scalable architecture—built fast—to elevate—your business—today!!!"
    )
    report = lint_proposal(slop_text, mode="concise", portfolio=_portfolio())
    assert report.passed  # no banned terms or fake URLs
    warn_codes = {w.code for w in report.warnings}
    assert "generic_opener" in warn_codes
    assert "ai_cliche" in warn_codes
    assert "excess_em_dash" in warn_codes
    assert "excess_exclamation" in warn_codes
    assert "word_count_low" in warn_codes


def test_linter_passes_clean_grounded_proposal() -> None:
    words = [
        "Your", "booking", "flow", "faces", "double-checkout", "race", "conditions", "and",
        "duplicate", "Stripe", "webhook", "retries", "under", "concurrent", "load.",
        "I", "handled", "this", "exact", "failure", "mode", "in", "StayEase",
        "(https://personal-portfilio-5rn.pages.dev/work/stayease/)", "using", "15-minute",
        "MongoDB", "TTL", "locks", "and", "a", "24-hour", "Redis", "processed-events",
        "store", "keyed", "by", "Stripe", "event", "ID.",
        "Week", "1", "plan:", "lock", "schema,", "idempotency", "middleware,", "and", "load", "tests.",
        "Are", "you", "already", "storing", "webhook", "event", "IDs", "in", "Redis?",
    ]
    # Pad deterministically to hit concise range (120-220 words) without clichés
    while len(words) < 135:
        words.extend(["Deterministic", "retry", "guards", "keep", "transactions", "safe."])
    clean_text = " ".join(words)
    report = lint_proposal(clean_text, mode="concise", portfolio=_portfolio())
    assert report.passed
    assert report.errors == []
    assert report.warnings == []


def test_linter_warns_on_markdown_and_excludes_plain_screening_header() -> None:
    text_with_md = (
        "### Proposal\n"
        "Your **Stripe** webhooks use `Redis` [case study](https://personal-portfilio-5rn.pages.dev/work/stayease/).\n\n"
        "Screening Questions:\n\n"
        "Q: How do you handle retries?\n"
        "With Redis processed-event IDs."
    )
    report = lint_proposal(text_with_md, mode="concise", portfolio=_portfolio())
    assert report.passed
    warn_codes = {w.code for w in report.warnings}
    assert "markdown_syntax" in warn_codes
    assert report.word_count < 20  # Screening Questions block excluded from word count
