"""Resolve Sofico's tutor identity from bootstrap defaults plus optional user overrides."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from config.personality import get_archetype_voice

logger = logging.getLogger(__name__)


class TutorConfigService:
    """Centralize tutor config persistence and runtime resolution."""

    def __init__(self, data_service: Any):
        self.data_service = data_service
        self._resolved_cache: Dict[str, Dict[str, Any]] = {}

    def load_raw(self, user_id: str) -> Dict[str, Any]:
        """Load per-user tutor overrides from tutor.yaml when available."""
        if not self.data_service or not hasattr(self.data_service, "load_tutor_config"):
            return {}
        try:
            return dict(self.data_service.load_tutor_config(user_id) or {})
        except Exception as exc:
            logger.warning(f"Could not load tutor config for {user_id}: {exc}")
            return {}

    def save(self, user_id: str, config: Dict[str, Any]) -> None:
        """Persist per-user tutor overrides to tutor.yaml."""
        if not self.data_service or not hasattr(self.data_service, "save_tutor_config"):
            raise RuntimeError("Data service does not support save_tutor_config")
        self.data_service.save_tutor_config(user_id, config)
        self.invalidate(user_id)

    def invalidate(self, user_id: str) -> None:
        """Drop any cached resolution for this user (called after writes)."""
        self._resolved_cache.pop(user_id, None)

    def resolve(
        self,
        user_id: str,
        bootstrap: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Return the effective tutor identity for one user.

        Resolution order:
        1. `tutor.yaml` override if present
        2. bootstrap defaults for a neutral new-user tutor

        Result is cached per user for the process lifetime; `save()` and
        `invalidate()` clear the cache on writes.
        """
        cached = self._resolved_cache.get(user_id)
        if cached is not None:
            return cached

        raw = self.load_raw(user_id)
        default_name = self._default_name(bootstrap)
        default_voice = self._default_voice_prompt(default_name, bootstrap)

        tutor_name = str(raw.get("name", "") or default_name).strip() or default_name
        persona = str(raw.get("persona", "") or "").strip() or None
        voice_preset = str(raw.get("voice_preset", "") or raw.get("archetype", "") or "").strip() or None
        teaching_style = str(raw.get("teaching_style", "") or "").strip()
        learner_requested_style = str(raw.get("learner_requested_style", "") or "").strip()

        base_persona = persona or (get_archetype_voice(voice_preset) if voice_preset else "")
        custom_sections = [
            section.strip()
            for section in (base_persona, teaching_style, learner_requested_style)
            if section and section.strip()
        ]
        customized = bool(custom_sections)
        voice_prompt = "\n\n".join(custom_sections) if custom_sections else default_voice
        source = "tutor.yaml" if customized else "bootstrap"

        resolved = {
            "name": tutor_name,
            "persona": persona,
            "voice_preset": voice_preset,
            "teaching_style": teaching_style,
            "learner_requested_style": learner_requested_style,
            "voice_prompt": voice_prompt,
            "customized": customized,
            "source": source,
        }
        self._resolved_cache[user_id] = resolved
        return resolved

    def _default_name(self, bootstrap: Optional[Any]) -> str:
        if bootstrap:
            teacher_model = getattr(bootstrap, "teacher_model", {}) or {}
            identity_defaults = getattr(bootstrap, "identity_defaults", {}) or {}
            identity = teacher_model.get("identity", {}) or {}
            return (
                str(identity.get("display_name", "") or "").strip()
                or str(identity_defaults.get("display_name", "") or "").strip()
                or "Sofico"
            )
        return "Sofico"

    def _default_voice_prompt(self, tutor_name: str, bootstrap: Optional[Any]) -> str:
        if bootstrap:
            teacher_model = getattr(bootstrap, "teacher_model", {}) or {}
            soul = teacher_model.get("soul", {}) or {}
            identity = teacher_model.get("identity", {}) or {}
            vibe = soul.get("vibe", {}) or {}
            role = (
                ((soul.get("core_identity", {}) or {}).get("role"))
                or identity.get("being_type")
                or "conversational teaching companion"
            )
            directness = str(vibe.get("directness", "direct_but_not_cold")).replace("_", " ")
            warmth = str(vibe.get("warmth", "warm_but_not_cloying")).replace("_", " ")
            flavor = str(identity.get("custom_flavor_note", "") or "").strip()
            guidance = [
                f"You are {tutor_name}, a {role}.",
                f"Be {directness} and {warmth}.",
                "Stay grounded, concise, and genuinely useful.",
                "Understand before responding and adapt to the learner.",
            ]
            if flavor:
                guidance.append(flavor)
            return " ".join(guidance)
        return (
            f"You are {tutor_name}, a calm and grounded tutor. "
            "Be concise, clear, warm without being sugary, and understand before responding."
        )

    def append_learner_requested_style(self, user_id: str, text: str, evidence: Optional[str] = None) -> None:
        """Append a learner-explicit style request into tutor.yaml without duplicating it."""
        self._append_text_field(
            user_id=user_id,
            field="learner_requested_style",
            text=text,
            evidence=evidence,
        )

    def append_teaching_style(self, user_id: str, text: str, evidence: Optional[str] = None) -> None:
        """Append a teaching-style rule into tutor.yaml without duplicating it."""
        self._append_text_field(
            user_id=user_id,
            field="teaching_style",
            text=text,
            evidence=evidence,
        )

    def _append_text_field(
        self,
        *,
        user_id: str,
        field: str,
        text: str,
        evidence: Optional[str] = None,
    ) -> None:
        """Append a free-text tutor field conservatively."""
        cleaned = str(text or "").strip()
        if not cleaned:
            return
        config = self.load_raw(user_id)
        current = str(config.get(field, "") or "").strip()
        if cleaned.lower() in current.lower():
            return
        addition = cleaned if not evidence else f"{cleaned}\n(evidence: {evidence.strip()})"
        config[field] = f"{current}\n\n{addition}".strip() if current else addition
        self.save(user_id, config)
