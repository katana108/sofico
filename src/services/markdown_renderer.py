"""Render human-readable Markdown companions for learner YAML files."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List


def render_student_profile(profile: Any) -> str:
    """Render a canonical student profile into readable Markdown."""
    identity = _value(profile, "identity", {})
    interests = _value(profile, "interests", {})
    metadata = _value(profile, "metadata", {})

    parts = ["# Student Profile"]
    parts.append("## Identity")
    parts.extend(_render_mapping(identity))

    parts.append("## Interests")
    parts.extend(_render_mapping(interests))

    parts.append("## Biographical")
    parts.extend(_render_memory_section(_value(profile, "biographical", [])))

    parts.append("## Emotional Landscape")
    parts.extend(_render_memory_section(_value(profile, "emotional_landscape", [])))

    parts.append("## Values")
    parts.extend(_render_memory_section(_value(profile, "values", [])))

    parts.append("## Self Narrative")
    parts.extend(_render_memory_section(_value(profile, "self_narrative", [])))

    parts.append("## Unspoken")
    parts.extend(_render_memory_section(_value(profile, "unspoken", [])))

    parts.append("## Metadata")
    parts.extend(_render_mapping(metadata))
    return "\n".join(parts).strip() + "\n"


def render_student_model(model: Any) -> str:
    """Render a canonical student model into readable Markdown."""
    parts = ["# Student Model"]
    for heading, key in (
        ("Goals And Constraints", "goals_and_constraints"),
        ("Stated Preferences", "stated_preferences_about_self"),
        ("Communication Preferences", "communication_preferences"),
        ("Interaction Preferences", "interaction_preferences"),
        ("Explanation Preferences", "explanation_preferences"),
        ("Feedback Preferences", "feedback_preferences"),
        ("Session Preferences", "session_preferences"),
    ):
        parts.append(f"## {heading}")
        parts.extend(_render_mapping(_value(model, key, {})))

    for heading, key in (
        ("Motivations", "motivations"),
        ("Inferred Profile", "inferred_profile"),
        ("Progress Patterns", "progress_patterns"),
        ("Limitations", "limitations"),
        ("Relationship Dynamics", "relationship_dynamics"),
        ("Relationship Memory", "relationship_memory"),
    ):
        parts.append(f"## {heading}")
        parts.extend(_render_memory_section(_value(model, key, [])))

    parts.append("## Metadata")
    parts.extend(_render_mapping(_value(model, "metadata", {})))
    return "\n".join(parts).strip() + "\n"


def render_tutor(tutor_config: Dict[str, Any]) -> str:
    """Render tutor.yaml into readable Markdown."""
    parts = ["# Tutor"]
    for heading, key in (
        ("Name", "name"),
        ("Persona", "persona"),
        ("Teaching Style", "teaching_style"),
        ("Learner Requested Style", "learner_requested_style"),
        ("OCEAN", "ocean"),
        ("OCEAN Source", "ocean_source"),
        ("Self Model Adaptations", "self_model_adaptations"),
        ("Dreaming Adaptations", "dreaming_adaptations"),
        ("Proposed Trait Adjustments", "proposed_trait_adjustments"),
        ("Open Questions", "open_questions"),
        ("Research Leads", "research_leads"),
        ("Voice Preset", "voice_preset"),
        ("Metadata", "metadata"),
    ):
        parts.append(f"## {heading}")
        value = tutor_config.get(key, {})
        if isinstance(value, dict):
            parts.extend(_render_mapping(value))
        elif isinstance(value, list):
            parts.extend(_render_list(value))
        elif value:
            parts.append(str(value))
        else:
            parts.append("- none")
    return "\n".join(parts).strip() + "\n"


def render_memory(memory_dict: Dict[str, Any]) -> str:
    """Render memory.yaml into readable Markdown."""
    parts = ["# Memory"]
    parts.append("## Psychological Profile")
    parts.extend(_render_mapping(memory_dict.get("psychological_profile", {}) or {}))

    parts.append("## Session History")
    sessions = list(memory_dict.get("session_history", []) or [])
    if not sessions:
        parts.append("- none")
    else:
        for session in sessions:
            date = str(session.get("date", "") or "").strip()
            summary = str(session.get("summary", "") or "").strip()
            topics = ", ".join(session.get("topics", []) or [])
            label = f"{date} — {topics}" if topics else date or "session"
            parts.append(f"- **{label}**")
            if summary:
                parts.append(f"  - {summary}")

    parts.append("## Weekly Summaries")
    weekly = list(memory_dict.get("weekly_summaries", []) or [])
    if not weekly:
        parts.append("- none")
    else:
        for entry in weekly:
            date = str(entry.get("generated_date", "") or "").strip() or "weekly summary"
            report = str(entry.get("report", "") or "").strip()
            parts.append(f"- **{date}**")
            if report:
                clipped = report[:700] + ("..." if len(report) > 700 else "")
                parts.append(f"  - {clipped}")

    return "\n".join(parts).strip() + "\n"


def render_self_model(self_model_dict: Dict[str, Any]) -> str:
    """Render self_model.yaml into readable Markdown."""
    parts = ["# Self Model"]
    current = dict(self_model_dict.get("current", {}) or {})
    parts.append("## Current")
    if current:
        parts.extend(_render_self_model_entry(current, include_meta=False))
    else:
        parts.append("- none")

    parts.append("## Recent Entries")
    entries = list(self_model_dict.get("entries", []) or [])
    if not entries:
        parts.append("- none")
    else:
        for entry in reversed(entries[-5:]):
            date = str(entry.get("generated_date", "") or "").strip() or "entry"
            parts.append(f"### {date}")
            parts.extend(_render_self_model_entry(entry, include_meta=True))

    parts.append("## Metadata")
    parts.extend(_render_mapping(self_model_dict.get("metadata", {}) or {}))
    return "\n".join(parts).strip() + "\n"


def render_dreaming(dreaming_dict: Dict[str, Any]) -> str:
    """Render dreaming.yaml into readable Markdown."""
    parts = ["# Dreaming"]
    current = dict(dreaming_dict.get("current", {}) or {})
    parts.append("## Current")
    if current:
        parts.extend(_render_dreaming_entry(current, include_meta=False))
    else:
        parts.append("- none")

    parts.append("## Recent Entries")
    entries = list(dreaming_dict.get("entries", []) or [])
    if not entries:
        parts.append("- none")
    else:
        for entry in reversed(entries[-5:]):
            date = str(entry.get("generated_date", "") or "").strip() or "entry"
            parts.append(f"### {date}")
            parts.extend(_render_dreaming_entry(entry, include_meta=True))

    parts.append("## Metadata")
    parts.extend(_render_mapping(dreaming_dict.get("metadata", {}) or {}))
    return "\n".join(parts).strip() + "\n"


def render_proposal_queue(queue_dict: Dict[str, Any]) -> str:
    """Render proposal_queue.yaml into readable Markdown."""
    parts = ["# Proposal Queue"]
    proposals = list(queue_dict.get("proposals", []) or [])
    pending = [item for item in proposals if str(item.get("status", "") or "") == "pending"]
    decided = [item for item in proposals if str(item.get("status", "") or "") != "pending"]

    parts.append("## Pending Proposals")
    if not pending:
        parts.append("- none")
    else:
        for proposal in pending[:20]:
            parts.extend(_render_proposal_item(proposal))

    parts.append("## Recently Decided")
    if not decided:
        parts.append("- none")
    else:
        for proposal in reversed(decided[-10:]):
            parts.extend(_render_proposal_item(proposal))

    parts.append("## Metadata")
    parts.extend(_render_mapping(dict(queue_dict.get("metadata", {}) or {})))
    return "\n".join(parts).strip() + "\n"


def render_reflective_maintenance(state_dict: Dict[str, Any]) -> str:
    """Render reflective_maintenance.yaml into readable Markdown."""
    parts = ["# Reflective Maintenance"]

    parts.append("## Last Attempts")
    parts.extend(_render_mapping(dict(state_dict.get("last_attempts", {}) or {})))

    parts.append("## Attempt Notes")
    parts.extend(_render_mapping(dict(state_dict.get("last_attempt_notes", {}) or {})))

    parts.append("## Last Runs")
    parts.extend(_render_mapping(dict(state_dict.get("last_runs", {}) or {})))

    parts.append("## Last Results")
    parts.extend(_render_mapping(dict(state_dict.get("last_results", {}) or {})))

    parts.append("## Last Skips")
    parts.extend(_render_mapping(dict(state_dict.get("last_skips", {}) or {})))

    parts.append("## Last Failures")
    parts.extend(_render_mapping(dict(state_dict.get("last_failures", {}) or {})))

    parts.append("## Metadata")
    parts.extend(_render_mapping(dict(state_dict.get("metadata", {}) or {})))
    return "\n".join(parts).strip() + "\n"


def _value(obj: Any, key: str, default: Any) -> Any:
    """Read from either an object or dict-shaped input."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _render_mapping(mapping: Dict[str, Any]) -> List[str]:
    """Render a mapping as simple bullets."""
    if not mapping:
        return ["- none"]
    lines: List[str] = []
    for key, value in mapping.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, list):
            pretty = ", ".join(str(item) for item in value)
        elif isinstance(value, dict):
            pretty = ", ".join(f"{k}={v}" for k, v in value.items())
        else:
            pretty = str(value)
        lines.append(f"- **{key}**: {pretty}")
    return lines or ["- none"]


def _render_list(values: Iterable[Any]) -> List[str]:
    """Render a shallow list of strings or dicts."""
    lines: List[str] = []
    for value in values or []:
        if isinstance(value, dict):
            summary = value.get("summary") or value.get("question") or value.get("trait") or str(value)
            lines.append(f"- {summary}")
            extras = {
                k: v
                for k, v in value.items()
                if k not in {"summary", "question", "trait"} and v not in (None, "", [], {})
            }
            if extras:
                pretty = ", ".join(f"{k}={v}" for k, v in extras.items())
                lines.append(f"  - {pretty}")
        elif value not in (None, ""):
            lines.append(f"- {value}")
    return lines or ["- none"]


def _render_memory_section(entries: Iterable[Any]) -> List[str]:
    """Render evidence-backed memory entries as bullets."""
    lines: List[str] = []
    for entry in entries or []:
        summary = str(_entry_value(entry, "summary", "") or "").strip()
        if not summary:
            continue
        lines.append(f"- {summary}")
        evidence = list(_entry_value(entry, "evidence", []) or [])
        if evidence:
            lines.append(f"  - evidence: {'; '.join(str(item) for item in evidence[:3])}")
    return lines or ["- none"]


def _render_self_model_entry(entry: Dict[str, Any], *, include_meta: bool) -> List[str]:
    """Render one self-model entry."""
    parts: List[str] = []
    for heading, key in (
        ("Summary", "summary"),
        ("Who I Notice Myself To Be", "who_i_notice_myself_to_be"),
        ("What I Notice About How I Teach", "what_i_notice_about_how_i_teach"),
        ("What Surprises Or Interests Me About My Nature", "what_surprises_or_interests_me"),
        ("Student Growth Hypotheses", "student_growth_hypotheses"),
        ("Research Needed For Teaching", "research_needed_for_teaching"),
        ("Research Followups", "research_followups"),
        ("Open Questions", "open_questions"),
        ("Candidate Tutor Adaptations", "candidate_tutor_adaptations"),
        ("Candidate Learner Model Updates", "candidate_learner_model_updates"),
        ("Proposed Trait Adjustments", "proposed_trait_adjustments"),
    ):
        parts.append(f"#### {heading}")
        value = entry.get(key, "")
        if isinstance(value, dict):
            parts.extend(_render_mapping(value))
        elif isinstance(value, list):
            parts.extend(_render_list(value))
        elif value:
            parts.append(str(value))
        else:
            parts.append("- none")
    if include_meta:
        parts.append("#### Lifecycle")
        parts.extend(
            _render_mapping(
                {
                    "entry_id": entry.get("entry_id", ""),
                    "generated_at": entry.get("generated_at", ""),
                    "offered_at": entry.get("offered_at", ""),
                    "seen_at": entry.get("seen_at", ""),
                    "dismissed_at": entry.get("dismissed_at", ""),
                }
            )
        )
    return parts


def _render_dreaming_entry(entry: Dict[str, Any], *, include_meta: bool) -> List[str]:
    """Render one dreaming entry."""
    parts: List[str] = []
    for heading, key in (
        ("Summary", "summary"),
        ("Recent Patterns", "recent_patterns"),
        ("Self Narrative Dreaming", "self_narrative_dreaming"),
        ("Free Associations", "free_associations"),
        ("Forced Bridges", "forced_bridges"),
        ("Open Question Pulls", "open_question_pulls"),
        ("Questions I Am Left With", "open_questions"),
        ("Candidate Tutor Adaptations", "candidate_tutor_adaptations"),
        ("Candidate Learner Model Updates", "candidate_learner_model_updates"),
        ("Proposed Trait Adjustments", "proposed_trait_adjustments"),
        ("Research Leads", "research_leads"),
        ("Research Followups", "research_followups"),
    ):
        parts.append(f"#### {heading}")
        value = entry.get(key, "")
        if isinstance(value, dict):
            parts.extend(_render_mapping(value))
        elif isinstance(value, list):
            parts.extend(_render_list(value))
        elif value:
            parts.append(str(value))
        else:
            parts.append("- none")
    if include_meta:
        parts.append("#### Lifecycle")
        parts.extend(
            _render_mapping(
                {
                    "entry_id": entry.get("entry_id", ""),
                    "generated_at": entry.get("generated_at", ""),
                    "offered_at": entry.get("offered_at", ""),
                    "seen_at": entry.get("seen_at", ""),
                    "dismissed_at": entry.get("dismissed_at", ""),
                }
            )
        )
    return parts


def _entry_value(entry: Any, key: str, default: Any) -> Any:
    """Read from either a dataclass-like entry or a dict entry."""
    if isinstance(entry, dict):
        return entry.get(key, default)
    return getattr(entry, key, default)


def _render_proposal_item(proposal: Dict[str, Any]) -> List[str]:
    """Render one queued reflective proposal."""
    proposal_id = str(proposal.get("proposal_id", "") or "").strip()
    summary = str(proposal.get("summary", "") or "").strip() or proposal_id or "proposal"
    lines = [f"- **{summary}**"]
    extras = {
        "proposal_id": proposal_id,
        "created_at": proposal.get("created_at", ""),
        "status": proposal.get("status", ""),
        "source": proposal.get("source", ""),
        "kind": proposal.get("kind", ""),
        "target_file": proposal.get("target_file", ""),
        "section": proposal.get("section", ""),
        "decided_at": proposal.get("decided_at", ""),
        "applied_at": proposal.get("applied_at", ""),
    }
    lines.extend(
        f"  - **{key}**: {value}"
        for key, value in extras.items()
        if value not in (None, "", [], {})
    )
    rationale = str(proposal.get("rationale", "") or "").strip()
    if rationale:
        lines.append(f"  - rationale: {rationale}")
    return lines
