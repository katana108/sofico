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
        ("Voice Preset", "voice_preset"),
        ("Metadata", "metadata"),
    ):
        parts.append(f"## {heading}")
        value = tutor_config.get(key, {})
        if isinstance(value, dict):
            parts.extend(_render_mapping(value))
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


def _entry_value(entry: Any, key: str, default: Any) -> Any:
    """Read from either a dataclass-like entry or a dict entry."""
    if isinstance(entry, dict):
        return entry.get(key, default)
    return getattr(entry, key, default)
