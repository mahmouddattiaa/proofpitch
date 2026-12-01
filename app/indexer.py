"""Deep Proof Indexer compiling portfolio.json + Mahmoud Attia Complete.md into proof_chunks.json."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from app.config import COMPLETE_MD_PATH, PORTFOLIO_JSON_PATH, PROOF_CHUNKS_PATH
from app.schemas import ProofChunk, ProofIndex

# Only built/shipped projects from Mahmoud Attia Complete.md may be indexed.
BUILT_HEADING_TO_ID: dict[str, str] = {
    "1. HS VPN": "hs-vpn",
    "2. Aksira": "aksira",
    "3. QuickChargingPOS": "quickchargingpos",
    "4. MedConnect Egypt": "medconnect-egypt",
    "5. Focus Ritual": "focus-ritual",
    "6. Classroom Sentinel": "classroom-sentinel",
    "7. FitForge": "fitforge",
    "8. StayEase": "stayease",
}

SKIP_PROJECT_PREFIXES = ("9.", "10.", "11.", "12.")
BANNED_TERMS_RE = re.compile(r"\b(senior|mostaql|faseeh)\b", re.IGNORECASE)
DISALLOWED_UNBUILT_RE = re.compile(r"\b(gliter|agencyos|getlab)\b", re.IGNORECASE)


def sanitize_text(text: str) -> str:
    """Clean forbidden aliases and strip lines referencing unbuilt projects or Mostaql."""
    if not text:
        return ""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        if DISALLOWED_UNBUILT_RE.search(line) or re.search(r"\bmostaql\b", line, re.IGNORECASE):
            continue
        line = re.sub(r"\bfaseeh\b", "Aksira", line, flags=re.IGNORECASE)
        line = re.sub(r"\bsenior\b", "lead", line, flags=re.IGNORECASE)
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def _parse_bullets(block: str) -> list[str]:
    """Extract clean markdown bullet lines or sentence items from a section block."""
    items: list[str] = []
    for raw in block.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith(("- ", "* ")):
            item = stripped[2:].strip()
        elif re.match(r"^\d+\.\s+", stripped):
            item = re.sub(r"^\d+\.\s+", "", stripped).strip()
        else:
            item = stripped
        item = sanitize_text(item)
        if item:
            items.append(item)
    return items


def _split_top_level_sections(markdown_text: str) -> dict[str, str]:
    """Split markdown into `# Heading` top-level sections, ignoring code blocks."""
    sections: dict[str, list[str]] = {}
    current_heading = "_preamble"
    sections[current_heading] = []
    in_fence = False

    for line in markdown_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("# ") and not line.startswith("## "):
            current_heading = line[2:].strip()
            sections.setdefault(current_heading, [])
            continue
        sections[current_heading].append(line)

    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _split_h2_sections(section_text: str) -> dict[str, str]:
    """Split a top-level section into `## Subheading` blocks, ignoring code blocks."""
    subs: dict[str, list[str]] = {"_intro": []}
    current = "_intro"
    in_fence = False

    for line in section_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## ") and not line.startswith("### "):
            current = line[3:].strip()
            subs.setdefault(current, [])
            continue
        subs[current].append(line)

    return {k: "\n".join(v).strip() for k, v in subs.items()}


def _match_project_id(heading: str) -> str | None:
    """Map a top-level heading to one of the 8 built project IDs, or None."""
    if heading.startswith(SKIP_PROJECT_PREFIXES):
        return None
    for prefix, pid in BUILT_HEADING_TO_ID.items():
        if heading.startswith(prefix):
            return pid
    return None


def _clip(text: str, max_chars: int = 2600) -> str:
    """Trim overly verbose markdown blocks without cutting mid-word."""
    text = sanitize_text(text)
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit("\n", 1)[0].strip()
    return cut if cut else text[:max_chars].strip()


def build_proof_index(
    portfolio_path: Path = PORTFOLIO_JSON_PATH,
    complete_md_path: Path | None = COMPLETE_MD_PATH,
) -> ProofIndex:
    """Compile portfolio.json and optional deep-context Markdown into a ProofIndex."""
    portfolio = json.loads(portfolio_path.read_text(encoding="utf-8"))

    engineering_signature = ""
    working_process = ""
    parsed_by_id: dict[str, dict[str, str]] = {}

    if complete_md_path is not None and complete_md_path.exists():
        complete_md = complete_md_path.read_text(encoding="utf-8")
        top_sections = _split_top_level_sections(complete_md)
        overview_h2 = _split_h2_sections(
            top_sections.get("Mahmoud Attia — Complete Project Portfolio & Engineering Context", "")
        )
        engineering_signature = _clip(overview_h2.get("Engineering Signature", ""), max_chars=4500)
        working_process = _clip(top_sections.get("Working Process", ""), max_chars=1500)

        for heading, body in top_sections.items():
            project_id = _match_project_id(heading)
            if project_id:
                parsed_by_id[project_id] = _split_h2_sections(body)

    chunks: list[ProofChunk] = []
    for proj in portfolio.get("projects", []):
        pid = proj["id"]
        h2 = parsed_by_id.get(pid, {})

        summary = _clip(h2.get("Summary", "") or proj.get("one_liner", ""), max_chars=900)
        architecture_parts = [
            h2.get("Architecture", ""),
            h2.get("How the System Works", ""),
            h2.get("Control Plane Configuration", ""),
            h2.get("Backend Registrar", ""),
        ]
        architecture = _clip("\n\n".join(p for p in architecture_parts if p), max_chars=2600)

        decisions = _clip(h2.get("Key Technical Decisions", ""), max_chars=2200)

        api_data_parts = [
            h2.get("Data Models", ""),
            h2.get("API Surface", ""),
        ]
        api_or_data_models = _clip("\n\n".join(p for p in api_data_parts if p), max_chars=1800)

        # Merge curated hard problems from portfolio.json with detailed ones from Complete.md
        md_hard = _parse_bullets(h2.get("Hard Problems Solved", ""))
        json_hard = [sanitize_text(item) for item in proj.get("hard_problems_solved", [])]
        merged_hard: list[str] = []
        seen_lower: set[str] = set()
        for item in json_hard + md_hard:
            key = item.lower()
            if item and key not in seen_lower:
                seen_lower.add(key)
                merged_hard.append(item)

        cv_bullets = _parse_bullets(h2.get("CV / Portfolio Bullets", ""))
        limitations = _parse_bullets(h2.get("Known Limitations & Technical Debt", ""))

        chunks.append(
            ProofChunk(
                id=pid,
                name=sanitize_text(proj["name"]),
                track=proj["track"],
                status=sanitize_text(proj["status"]),
                case_study_url=proj.get("case_study_url"),
                live_url=proj.get("live_url"),
                tags=proj.get("tags", []),
                stack=proj.get("stack", []),
                one_liner=sanitize_text(proj["one_liner"]),
                summary=summary,
                architecture=architecture,
                key_technical_decisions=decisions,
                hard_problems_solved=merged_hard,
                api_or_data_models=api_or_data_models,
                cv_bullets=cv_bullets,
                known_limitations=limitations,
            )
        )

    profile_data = {
        k: v for k, v in portfolio.get("profile", {}).items() if k != "never_claim"
    }

    index = ProofIndex(
        generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        profile=profile_data,
        engineering_signature=engineering_signature,
        working_process=working_process,
        projects=chunks,
    )

    serialized = index.model_dump_json(indent=2)
    if BANNED_TERMS_RE.search(serialized):
        raise ValueError("Banned term leaked into ProofIndex output.")
    return index


def write_proof_index(
    output_path: Path = PROOF_CHUNKS_PATH,
    portfolio_path: Path = PORTFOLIO_JSON_PATH,
    complete_md_path: Path | None = COMPLETE_MD_PATH,
) -> ProofIndex:
    """Build ProofIndex and persist it to JSON."""
    index = build_proof_index(portfolio_path=portfolio_path, complete_md_path=complete_md_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(index.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return index


def load_proof_index(path: Path = PROOF_CHUNKS_PATH) -> ProofIndex:
    """Load ProofIndex from disk, building it on demand if missing."""
    if not path.exists():
        return write_proof_index(output_path=path)
    return ProofIndex.model_validate_json(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    built = write_proof_index()
    print(f"Indexed {len(built.projects)} projects -> {PROOF_CHUNKS_PATH}")
