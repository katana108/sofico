"""Build one runtime learner brief from the current learner files.

This service is the "single clipboard" for learner context. It merges:

- student_profile.yaml (who the learner is)
- student_model.yaml (how the learner learns)
- memory.yaml (session summaries, psychological profile)
- tutor.yaml (per-user tutor name and style)
- pending_observations.yaml (recent signals not yet consolidated)

The result is intentionally compact enough to feed into routing and teaching
prompts without forcing each caller to know how several different stores work.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from services.tutor_config_service import TutorConfigService


class LearnerBriefService:
    """Synthesize one learner brief for runtime use."""

    def __init__(
        self,
        data_service: Any,
        tutor_config_service: Any = None,
        observation_service: Any = None,
    ):
        self.data_service = data_service
        self.tutor_config_service = tutor_config_service or TutorConfigService(data_service)
        # Optional — when wired, recent signals that the daily consolidator has
        # not yet folded into student_model/student_profile remain visible.
        # This is what keeps yesterday's emotional disclosure in scope today
        # if the user crossed midnight before the cron ran.
        self.observation_service = observation_service

    def build(
        self,
        user_id: str,
        student_profile: Any = None,
        student_model: Any = None,
        bootstrap: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Return a compact learner brief for one runtime turn."""
        profile_state = (
            student_profile
            or getattr(bootstrap, "student_profile", None)
            or self._load_student_profile(user_id)
        )
        student = (
            student_model
            or getattr(bootstrap, "student_model", None)
            or self._load_student_model(user_id)
        )
        identity = self._mapping_section(profile_state, "identity")
        interests = self._mapping_section(profile_state, "interests")
        goals = self._mapping_section(student, "goals_and_constraints")
        preferences = self._mapping_section(student, "stated_preferences_about_self")

        memory = self._load_memory(user_id)
        psychological = memory.get("psychological_profile", {}) if isinstance(memory, dict) else {}
        recent_sessions = list((memory.get("session_history", []) if isinstance(memory, dict) else []) or [])[-5:]
        weekly_summaries = list((memory.get("weekly_summaries", []) if isinstance(memory, dict) else []) or [])
        latest_weekly = weekly_summaries[-1] if weekly_summaries else {}
        pending_signals = self._load_pending_signals(user_id)

        learner_name = (
            identity.get("preferred_form_of_address")
            or identity.get("learner_name")
            or ""
        )

        communication_preferences = self._normalize_communication_preferences(
            student=student,
        )
        interaction = self._normalize_interaction_preferences(
            student=student,
        )
        explanation_preferences = self._normalize_explanation_preferences(
            student=student,
        )
        feedback_preferences = self._normalize_feedback_preferences(
            student=student,
        )
        session_preferences = self._normalize_session_preferences(
            student=student,
        )
        motivations = self._motivation_summaries(
            self._list_section(student, "motivations"),
        )

        resolved_tutor = self.tutor_config_service.resolve(user_id, bootstrap=bootstrap)

        brief = {
            "learner_name": learner_name,
            "identity": identity,
            "biographical": self._entry_summaries(self._list_section(profile_state, "biographical")),
            "interests": interests,
            "emotional_landscape": self._entry_summaries(self._list_section(profile_state, "emotional_landscape")),
            "values": self._entry_summaries(self._list_section(profile_state, "values")),
            "self_narrative": self._entry_summaries(self._list_section(profile_state, "self_narrative")),
            "unspoken": self._entry_summaries(self._list_section(profile_state, "unspoken")),
            "goals_and_constraints": goals,
            "stated_preferences_about_self": preferences,
            "study_goals": list(goals.get("study_goals", []) or []),
            "preferred_subjects": list(goals.get("preferred_subjects", []) or []),
            "learning_preferences": list(preferences.get("learning_preferences", []) or []),
            "direct_statements": list(preferences.get("direct_statements", []) or []),
            "motivations": motivations,
            "communication_preferences": communication_preferences,
            "explanation_preferences": explanation_preferences,
            "feedback_preferences": feedback_preferences,
            "session_preferences": session_preferences,
            "inferred_profile": self._entry_summaries(self._list_section(student, "inferred_profile")),
            "progress_patterns": self._entry_summaries(self._list_section(student, "progress_patterns")),
            "relationship_memory": self._entry_summaries(self._list_section(student, "relationship_memory")),
            "limitations": self._entry_summaries(self._list_section(student, "limitations")),
            "relationship_dynamics": self._entry_summaries(self._list_section(student, "relationship_dynamics")),
            "psychological_profile": {
                "learning_style": str(psychological.get("learning_style", "") or ""),
                "strengths": list(psychological.get("strengths", []) or []),
                "growth_areas": list(psychological.get("growth_areas", []) or []),
                "resistance_patterns": list(psychological.get("resistance_patterns", []) or []),
                "best_strategies": list(psychological.get("best_strategies", []) or []),
            },
            "recent_sessions": self._recent_session_summaries(recent_sessions),
            "latest_weekly_summary": str(latest_weekly.get("report", "") or ""),
            "pending_signals": pending_signals,
            "style": {
                "tutor_name": str(resolved_tutor.get("name", "") or "Sofico"),
                "archetype": str(resolved_tutor.get("voice_preset", "") or "sophia"),
                "voice_prompt": str(resolved_tutor.get("voice_prompt", "") or ""),
                "tutor_source": str(resolved_tutor.get("source", "") or "bootstrap"),
                "ocean_source": str(resolved_tutor.get("ocean_source", "") or "bootstrap_default"),
                "motivation": str(motivations[0] if motivations else "curiosity"),
                "communication": communication_preferences,
                "interaction_preferences": interaction,
                "explanation_preferences": explanation_preferences,
                "feedback_preferences": feedback_preferences,
                "session_preferences": session_preferences,
                "communication_style": {
                    "verbosity": communication_preferences.get("verbosity", "concise"),
                    "theatricality": communication_preferences.get("theatricality", "subtle"),
                    "humor_style": communication_preferences.get("humor_style", "light"),
                    "proactivity": interaction.get("proactivity", "medium"),
                    "customization_mode": interaction.get("customization_mode", "quick"),
                },
                "ocean": dict(resolved_tutor.get("ocean", {}) or {}),
            },
        }

        brief["prompt_block"] = self.to_prompt_block(brief)
        return brief

    def to_prompt_block(self, brief: Optional[Dict[str, Any]]) -> str:
        """Format a learner brief into compact prompt text."""
        if not brief:
            return "No learner brief available yet."

        parts: List[str] = []
        learner_name = str(brief.get("learner_name", "") or "").strip()
        if learner_name:
            parts.append(f"- learner_name: {learner_name}")

        biographical = list(brief.get("biographical", []) or [])
        if biographical:
            parts.append("- biographical: " + "; ".join(biographical[:6]))

        interests = dict(brief.get("interests", {}) or {})
        background_knowledge = list(interests.get("background_knowledge", []) or [])
        if background_knowledge:
            parts.append("- interests/background_knowledge: " + "; ".join(background_knowledge[:6]))

        study_goals = list(brief.get("study_goals", []) or [])
        if study_goals:
            parts.append("- study_goals: " + "; ".join(study_goals[:4]))

        preferred_subjects = list(brief.get("preferred_subjects", []) or [])
        if preferred_subjects:
            parts.append("- preferred_subjects: " + "; ".join(preferred_subjects[:5]))

        learning_preferences = list(brief.get("learning_preferences", []) or [])
        if learning_preferences:
            parts.append("- learning_preferences: " + "; ".join(learning_preferences[:5]))

        inferred = list(brief.get("inferred_profile", []) or [])
        if inferred:
            parts.append("- inferred_profile: " + "; ".join(inferred[:5]))

        progress = list(brief.get("progress_patterns", []) or [])
        if progress:
            parts.append("- progress_patterns: " + "; ".join(progress[:5]))

        relationship = list(brief.get("relationship_memory", []) or [])
        if relationship:
            parts.append("- relationship_memory: " + "; ".join(relationship[:4]))

        motivations = list(brief.get("motivations", []) or [])
        if motivations:
            parts.append("- motivations: " + "; ".join(motivations[:5]))

        limitations = list(brief.get("limitations", []) or [])
        if limitations:
            parts.append("- limitations: " + "; ".join(limitations[:5]))

        relationship_dynamics = list(brief.get("relationship_dynamics", []) or [])
        if relationship_dynamics:
            parts.append("- relationship_dynamics: " + "; ".join(relationship_dynamics[:5]))

        emotional_landscape = list(brief.get("emotional_landscape", []) or [])
        if emotional_landscape:
            parts.append("- emotional_landscape: " + "; ".join(emotional_landscape[:5]))

        values = list(brief.get("values", []) or [])
        if values:
            parts.append("- values: " + "; ".join(values[:5]))

        self_narrative = list(brief.get("self_narrative", []) or [])
        if self_narrative:
            parts.append("- self_narrative: " + "; ".join(self_narrative[:5]))

        unspoken = list(brief.get("unspoken", []) or [])
        if unspoken:
            parts.append("- unspoken: " + "; ".join(unspoken[:4]))

        psychological = dict(brief.get("psychological_profile", {}) or {})
        if psychological.get("learning_style"):
            parts.append(f"- learning_style: {psychological['learning_style']}")
        if psychological.get("strengths"):
            parts.append("- strengths: " + "; ".join((psychological.get("strengths") or [])[:4]))
        if psychological.get("growth_areas"):
            parts.append("- growth_areas: " + "; ".join((psychological.get("growth_areas") or [])[:4]))
        if psychological.get("resistance_patterns"):
            parts.append("- resistance_patterns: " + "; ".join((psychological.get("resistance_patterns") or [])[:3]))
        if psychological.get("best_strategies"):
            parts.append("- best_strategies: " + "; ".join((psychological.get("best_strategies") or [])[:3]))

        recent = list(brief.get("recent_sessions", []) or [])
        if recent:
            rendered = []
            for session in recent[:2]:
                summary = str(session.get("summary", "") or "").strip()
                if not summary:
                    continue
                topics = ", ".join(session.get("topics", []) or [])
                label = f"{session.get('date', '')} ({topics})".strip()
                rendered.append(f"{label}: {summary}" if label else summary)
            if rendered:
                parts.append("- recent_sessions: " + " | ".join(rendered))

        weekly = str(brief.get("latest_weekly_summary", "") or "").strip()
        if weekly:
            clipped = weekly[:350] + ("..." if len(weekly) > 350 else "")
            parts.append(f"- latest_weekly_summary: {clipped}")

        pending = dict(brief.get("pending_signals", {}) or {})
        # Surface signals the daily consolidator has not yet folded in — this is
        # how yesterday's disclosure stays in scope today if the cron is late.
        for section in ("emotional", "motivational", "cognitive", "relational", "biographical"):
            items = list(pending.get(section, []) or [])
            if items:
                parts.append(f"- pending_{section}_signals: " + "; ".join(items[:5]))

        communication_preferences = dict(brief.get("communication_preferences", {}) or {})
        if communication_preferences:
            parts.append(
                "- communication_preferences: "
                + "; ".join(
                    f"{key}={value}"
                    for key, value in communication_preferences.items()
                    if key != "metaphor_preferences" and value not in (None, "", [], {})
                )
            )

        explanation_preferences = dict(brief.get("explanation_preferences", {}) or {})
        if explanation_preferences:
            parts.append(
                "- explanation_preferences: "
                + "; ".join(f"{key}={value}" for key, value in explanation_preferences.items() if value not in (None, "", [], {}))
            )

        feedback_preferences = dict(brief.get("feedback_preferences", {}) or {})
        if feedback_preferences:
            parts.append(
                "- feedback_preferences: "
                + "; ".join(f"{key}={value}" for key, value in feedback_preferences.items() if value not in (None, "", [], {}))
            )

        session_preferences = dict(brief.get("session_preferences", {}) or {})
        if session_preferences:
            parts.append(
                "- session_preferences: "
                + "; ".join(f"{key}={value}" for key, value in session_preferences.items() if value not in (None, "", [], {}))
            )

        return "\n".join(parts) if parts else "No learner brief available yet."

    def _entry_summaries(self, entries: List[Any], limit: int = 8) -> List[str]:
        """Return active learner-memory summaries."""
        summaries: List[str] = []
        for entry in entries:
            status = self._value(entry, "status", "active")
            summary = str(self._value(entry, "summary", "") or "").strip()
            if status == "active" and summary:
                summaries.append(summary)
        return summaries[-limit:]

    def _recent_session_summaries(self, sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Keep only the parts of recent sessions that help runtime prompts."""
        compact: List[Dict[str, Any]] = []
        for session in sessions:
            compact.append(
                {
                    "date": str(session.get("date", "") or ""),
                    "topics": list(session.get("topics", []) or []),
                    "summary": str(session.get("summary", "") or ""),
                    "struggles": list(session.get("struggles", []) or []),
                    "strengths": list(session.get("strengths", []) or []),
                }
            )
        return compact

    def _load_student_profile(self, user_id: str) -> Dict[str, Any]:
        """Load canonical student_profile.yaml data when available."""
        if self.data_service and hasattr(self.data_service, "load_student_profile"):
            try:
                return self.data_service.load_student_profile(user_id) or {}
            except Exception:
                return {}
        return {}

    def _load_student_model(self, user_id: str) -> Dict[str, Any]:
        """Load canonical student_model.yaml data when available."""
        if self.data_service and hasattr(self.data_service, "load_student_model"):
            try:
                return self.data_service.load_student_model(user_id) or {}
            except Exception:
                return {}
        return {}

    def _load_pending_signals(self, user_id: str) -> Dict[str, List[str]]:
        """Roll up unconsolidated observations into per-section signal lists.

        Reads pending_observations.yaml via the injected ObservationService and
        flattens the last few high-signal turns into the same five categories
        the consolidator uses. Most-recent entries come first so prompt
        truncation drops the oldest. Failures return an empty dict — the brief
        must still build if pending observations are missing or corrupt.
        """
        empty = {"emotional": [], "motivational": [], "cognitive": [], "relational": [], "biographical": []}
        if self.observation_service is None or not hasattr(self.observation_service, "load_pending"):
            return empty
        try:
            records = self.observation_service.load_pending(user_id) or []
        except Exception:
            return empty
        if not records:
            return empty
        rollup: Dict[str, List[str]] = {k: [] for k in empty}
        # Walk newest -> oldest so the most recent signal wins the prompt budget.
        for record in reversed(list(records)[-12:]):
            salience = str((record or {}).get("salience", "low") or "low").lower()
            if salience not in {"medium", "high"}:
                continue
            signals = (record or {}).get("signals") or {}
            for section in rollup:
                for item in (signals.get(section) or []):
                    text = str(item or "").strip()
                    if text and text not in rollup[section]:
                        rollup[section].append(text)
        return rollup

    def _load_memory(self, user_id: str) -> Dict[str, Any]:
        """Load persisted memory summaries when available."""
        if self.data_service and hasattr(self.data_service, "load_memory"):
            try:
                return self.data_service.load_memory(user_id) or {}
            except Exception:
                return {}
        return {}

    def _normalize_communication_preferences(
        self,
        *,
        student: Any,
    ) -> Dict[str, Any]:
        """Normalize canonical communication preferences with stable defaults."""
        current = self._mapping_section(student, "communication_preferences")
        return {
            "verbosity": current.get("verbosity", "concise"),
            "theatricality": current.get("theatricality", "subtle"),
            "humor_style": current.get("humor_style", "light"),
            "metaphor_preferences": current.get("metaphor_preferences", {"preferred": [], "avoid": []}),
            "explanation_depth": current.get("explanation_depth", "moderate"),
        }

    def _normalize_explanation_preferences(
        self,
        *,
        student: Any,
    ) -> Dict[str, Any]:
        """Normalize canonical explanation preferences with stable defaults."""
        current = self._mapping_section(student, "explanation_preferences")
        return {
            "style": current.get("style", "narrative"),
            "chunk_size": current.get("chunk_size", "medium"),
            **current,
        }

    def _normalize_interaction_preferences(
        self,
        *,
        student: Any,
    ) -> Dict[str, Any]:
        """Normalize canonical interaction preferences with stable defaults."""
        current = self._mapping_section(student, "interaction_preferences")
        return {
            "proactivity": current.get("proactivity", "medium"),
            "customization_mode": current.get("customization_mode", "quick"),
            **current,
        }

    def _normalize_feedback_preferences(
        self,
        *,
        student: Any,
    ) -> Dict[str, Any]:
        """Normalize canonical feedback preferences with stable defaults."""
        current = self._mapping_section(student, "feedback_preferences")
        return {
            "style": current.get("style", "analytical-encouraging"),
            "detail_level": current.get("detail_level", "medium"),
            "tone": current.get("tone", "formal-warm"),
            "criticism_directness": current.get("criticism_directness", "medium"),
            "praise_style": current.get("praise_style", "specific"),
            "use_emojis": current.get("use_emojis", False),
            "error_sensitivity": current.get("error_sensitivity", "medium"),
            **current,
        }

    def _normalize_session_preferences(
        self,
        *,
        student: Any,
    ) -> Dict[str, Any]:
        """Normalize canonical session preferences with stable defaults."""
        current = self._mapping_section(student, "session_preferences")
        return {
            "preferred_session_size": current.get("preferred_session_size", 15),
            "interleaving_enabled": current.get("interleaving_enabled", True),
            "learning_level": current.get("learning_level", {"general": "intermediate"}),
            **current,
        }

    def _motivation_summaries(
        self,
        entries: List[Any],
    ) -> List[str]:
        """Return motivation summaries from canonical entries."""
        summaries = self._entry_summaries(entries)
        return summaries or ["curiosity"]

    def _mapping_section(self, source: Any, key: str) -> Dict[str, Any]:
        """Read a mapping field from either a dict-backed or object-backed source."""
        if isinstance(source, dict):
            value = source.get(key, {}) or {}
        else:
            value = getattr(source, key, {}) or {}
        return dict(value) if isinstance(value, dict) else {}

    def _list_section(self, source: Any, key: str) -> List[Any]:
        """Read a list field from either a dict-backed or object-backed source."""
        if isinstance(source, dict):
            value = source.get(key, []) or []
        else:
            value = getattr(source, key, []) or []
        return list(value)

    def _value(self, source: Any, key: str, default: Any = None) -> Any:
        """Read one field from either dict-backed or object-backed entries."""
        if isinstance(source, dict):
            return source.get(key, default)
        return getattr(source, key, default)
