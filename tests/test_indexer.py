"""Tests for the deep proof indexer and retriever."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.config import PORTFOLIO_JSON_PATH
from app.indexer import BANNED_TERMS_RE, build_proof_index, write_proof_index
from app.retriever import select_proof_chunks
from app.schemas import JobInput


def test_build_proof_index_has_nine_built_projects_and_no_banned_terms(tmp_path: Path) -> None:
    out_file = tmp_path / "proof_chunks.json"
    index = write_proof_index(output_path=out_file)
    assert len(index.projects) == 9

    ids = {p.id for p in index.projects}
    assert ids == {
        "hs-vpn",
        "quickchargingpos",
        "aksira",
        "medconnect-egypt",
        "stayease",
        "classroom-sentinel",
        "qiraaty",
        "focus-ritual",
        "fitforge",
    }

    raw = out_file.read_text(encoding="utf-8")
    assert not BANNED_TERMS_RE.search(raw)
    assert not re.search(r"\b(gliter|agencyos|getlab)\b", raw, re.IGNORECASE)

    portfolio = json.loads(PORTFOLIO_JSON_PATH.read_text(encoding="utf-8"))
    expected_urls = {p["id"]: p.get("case_study_url") for p in portfolio["projects"]}
    for chunk in index.projects:
        assert chunk.case_study_url == expected_urls[chunk.id]


def test_retriever_prioritizes_matching_track_and_stack() -> None:
    index = build_proof_index()
    job = JobInput(
        title="Flutter VPN app with Kotlin VpnService and Swift NEPacketTunnelProvider",
        track="mobile_native",
        job_description="Need WireGuard / AmneziaWG tunnel on Android Kotlin VpnService and iOS Swift NetworkExtension.",
        mode="detailed",
    )
    top = select_proof_chunks(index, job, top_k=3)
    assert len(top) == 3
    assert top[0].chunk.id == "hs-vpn"


def test_build_proof_index_works_without_complete_md(tmp_path: Path) -> None:
    index = build_proof_index(complete_md_path=tmp_path / "missing.md")
    assert len(index.projects) == 9
    assert index.engineering_signature == ""
