"""Deterministic keyword/stack/track retriever for ProofChunk selection."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas import JobDeconstruction, JobInput, ProofChunk, ProofIndex


@dataclass(slots=True)
class RetrievedProof:
    """One ProofChunk paired with deterministic match score and reasons."""

    chunk: ProofChunk
    score: float
    reasons: list[str]


def _tokenize(text: str) -> set[str]:
    """Extract normalized alphanumeric/framework tokens for matching."""
    raw = re.findall(r"[a-z0-9][a-z0-9.+_-]*", text.lower())
    return {tok.strip("._-") for tok in raw if len(tok.strip("._-")) >= 2}


def select_proof_chunks(
    index: ProofIndex,
    job: JobInput,
    deconstruction: JobDeconstruction | None = None,
    top_k: int = 3,
) -> list[RetrievedProof]:
    """Rank ProofChunks against job description and deconstruction signals."""
    haystack_parts = [job.title, job.job_description, " ".join(job.screening_questions)]
    detected_stack: list[str] = []
    target_track = job.track

    if deconstruction is not None:
        haystack_parts.extend(deconstruction.explicit_requirements)
        haystack_parts.extend(deconstruction.implicit_technical_risks)
        haystack_parts.append(deconstruction.core_goal)
        detected_stack = deconstruction.detected_stack
        if deconstruction.recommended_track and deconstruction.recommended_track != "other":
            target_track = deconstruction.recommended_track

    haystack_lower = "\n".join(haystack_parts).lower()
    haystack_tokens = _tokenize(haystack_lower + " " + " ".join(detected_stack))

    ranked: list[RetrievedProof] = []
    for chunk in index.projects:
        score = 0.0
        reasons: list[str] = []

        if target_track and target_track != "other" and chunk.track == target_track:
            score += 3.5
            reasons.append(f"track:{chunk.track}")

        tag_hits: list[str] = []
        for tag in chunk.tags:
            tag_l = tag.lower()
            if tag_l in haystack_lower or tag_l in haystack_tokens:
                score += 2.2
                tag_hits.append(tag)
        if tag_hits:
            reasons.append("tags=" + ",".join(tag_hits[:4]))

        stack_hits: list[str] = []
        for tech in chunk.stack:
            tech_tokens = _tokenize(tech)
            if tech_tokens & haystack_tokens:
                score += 1.8
                stack_hits.append(tech.split("(", 1)[0].strip())
        if stack_hits:
            reasons.append("stack=" + ",".join(dict.fromkeys(stack_hits))[:60])

        # Slight tie-breaker for flagship projects with public case-study URLs
        if chunk.case_study_url:
            score += 0.4
        if chunk.live_url:
            score += 0.2

        # Fallback keyword overlap on one_liner + hard_problems_solved
        prose_tokens = _tokenize(chunk.one_liner + " " + " ".join(chunk.hard_problems_solved[:2]))
        overlap = prose_tokens & haystack_tokens
        if overlap:
            score += min(len(overlap), 5) * 0.35

        ranked.append(RetrievedProof(chunk=chunk, score=round(score, 2), reasons=reasons))

    ranked.sort(key=lambda item: (-item.score, item.chunk.name))
    return ranked[:top_k]
