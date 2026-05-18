"""Resolve Sofico's tutor identity from bootstrap defaults plus optional user overrides."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from config.personality import get_archetype_voice

logger = logging.getLogger(__name__)


# Neutral baseline. Per-learner OCEAN values live in tutor.yaml, not in the
# bootstrap teacher model. A zero across the board means _ocean_guidance()
# emits no extra voice note, so the bootstrap voice stays clean.
DEFAULT_OCEAN = {
    "openness": 0,
    "conscientiousness": 0,
    "extraversion": 0,
    "agreeableness": 0,
    "emotional_stability": 0,
}

OCEAN_DISPLAY = {
    "openness": (
        "exploratory, novelty-seeking, idea-generative",
        "conservative, closed, prefers familiar frames",
    ),
    "conscientiousness": (
        "structured, disciplined, careful",
        "improvisational, looser, less rigidly structured",
    ),
    "extraversion": (
        "energetic, outward, socially forward",
        "quiet, inward, reserved",
    ),
    "agreeableness": (
        "warm, cooperative, accommodating",
        "harder-edged, confrontational, less yielding",
    ),
    "emotional_stability": (
        "steady, calm, regulated",
        "volatile, reactive, emotionally labile",
    ),
}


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

    def default_ocean(self, bootstrap: Optional[Any] = None) -> Dict[str, int]:
        """Return normalized OCEAN defaults on a signed -10..10 scale."""
        values = dict(DEFAULT_OCEAN)
        if bootstrap:
            teacher_model = getattr(bootstrap, "teacher_model", {}) or {}
            identity = teacher_model.get("identity", {}) or {}
            raw_traits = dict(identity.get("personality_traits", {}) or {})
            values.update(self._normalize_ocean(raw_traits))
        return self._normalize_ocean(values)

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
        ocean = self._normalize_ocean(raw.get("ocean") or self.default_ocean(bootstrap))
        ocean_source = self._resolve_ocean_source(raw, ocean)

        tutor_name = str(raw.get("name", "") or default_name).strip() or default_name
        persona = str(raw.get("persona", "") or "").strip() or None
        voice_preset = str(raw.get("voice_preset", "") or raw.get("archetype", "") or "").strip() or None
        teaching_style = str(raw.get("teaching_style", "") or "").strip()
        learner_requested_style = str(raw.get("learner_requested_style", "") or "").strip()
        self_model_adaptations = list(raw.get("self_model_adaptations", []) or [])
        dreaming_adaptations = list(raw.get("dreaming_adaptations", []) or [])
        proposed_trait_adjustments = list(raw.get("proposed_trait_adjustments", []) or [])
        open_questions = list(raw.get("open_questions", []) or [])
        research_leads = list(raw.get("research_leads", []) or [])
        ocean_guidance = self._ocean_guidance(ocean)
        reflective_guidance = self._reflective_adaptation_guidance(
            self_model_adaptations,
            dreaming_adaptations,
        )

        base_persona = persona or (get_archetype_voice(voice_preset) if voice_preset else "")
        custom_sections = [
            section.strip()
            for section in (base_persona, teaching_style, learner_requested_style)
            if section and section.strip()
        ]
        customized = bool(custom_sections)
        if custom_sections:
            prompt_sections = list(custom_sections)
            if ocean_guidance:
                prompt_sections.insert(1 if base_persona else 0, ocean_guidance)
            if reflective_guidance:
                prompt_sections.append(reflective_guidance)
            voice_prompt = "\n\n".join(prompt_sections)
        else:
            voice_prompt = default_voice
            if ocean_guidance:
                voice_prompt += f"\n\n{ocean_guidance}"
            if reflective_guidance:
                voice_prompt += f"\n\n{reflective_guidance}"
        source = "tutor.yaml" if raw else "bootstrap"

        resolved = {
            "name": tutor_name,
            "persona": persona,
            "voice_preset": voice_preset,
            "teaching_style": teaching_style,
            "learner_requested_style": learner_requested_style,
            "ocean": ocean,
            "ocean_source": ocean_source,
            "self_model_adaptations": self_model_adaptations,
            "dreaming_adaptations": dreaming_adaptations,
            "proposed_trait_adjustments": proposed_trait_adjustments,
            "open_questions": open_questions,
            "research_leads": research_leads,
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

    def _normalize_ocean(self, raw: Optional[Dict[str, Any]]) -> Dict[str, int]:
        """Coerce OCEAN traits into the signed -10..10 demo scale."""
        incoming = dict(raw or {})
        mapped = {
            "openness": incoming.get("openness", incoming.get("openness_to_experience", DEFAULT_OCEAN["openness"])),
            "conscientiousness": incoming.get("conscientiousness", DEFAULT_OCEAN["conscientiousness"]),
            "extraversion": incoming.get("extraversion", DEFAULT_OCEAN["extraversion"]),
            "agreeableness": incoming.get("agreeableness", DEFAULT_OCEAN["agreeableness"]),
            "emotional_stability": incoming.get(
                "emotional_stability",
                incoming.get("emotional_steadiness", DEFAULT_OCEAN["emotional_stability"]),
            ),
        }
        normalized: Dict[str, int] = {}
        for key, fallback in DEFAULT_OCEAN.items():
            try:
                value = int(round(float(mapped.get(key, fallback))))
            except (TypeError, ValueError):
                value = fallback
            normalized[key] = max(-10, min(10, value))
        return normalized

    def _ocean_guidance(self, ocean: Dict[str, int]) -> str:
        """Translate trait values into a compact runtime voice note."""
        notes = []
        for trait, value in (ocean or {}).items():
            if trait not in OCEAN_DISPLAY or abs(int(value)) < 2:
                continue
            positive, negative = OCEAN_DISPLAY[trait]
            direction = positive if value > 0 else negative
            strength = "strongly" if abs(int(value)) >= 7 else "slightly"
            notes.append(f"{trait.replace('_', ' ')}: {strength} {direction}")
        if not notes:
            return ""
        return (
            "Tutor trait profile (signed OCEAN -10..10 scale). "
            "Let it shape tone and stance lightly rather than mechanically:\n- "
            + "\n- ".join(notes[:5])
        )

    def _resolve_ocean_source(self, raw: Dict[str, Any], ocean: Dict[str, int]) -> str:
        """Distinguish bootstrap/default neutrality from explicit learner choice."""
        explicit = str(raw.get("ocean_source", "") or "").strip().lower()
        if explicit in {"default", "explicit", "bootstrap_default"}:
            return explicit
        if not raw:
            return "bootstrap_default"
        if any(int(value) != 0 for value in ocean.values()):
            return "explicit"
        return "default"

    def _reflective_adaptation_guidance(
        self,
        self_model_adaptations: list[dict],
        dreaming_adaptations: list[dict],
    ) -> str:
        """Turn approved reflective adaptations into live tutor guidance."""
        approved = []
        for item in list(self_model_adaptations or []) + list(dreaming_adaptations or []):
            if str(item.get("status", "") or "") not in {"approved", "applied"}:
                continue
            summary = str(item.get("summary", "") or "").strip()
            rationale = str(item.get("rationale", "") or "").strip()
            if not summary:
                continue
            approved.append((summary, rationale))
        if not approved:
            return ""
        lines = ["Approved reflective tutor adaptations:"]
        for summary, rationale in approved[-6:]:
            if rationale:
                lines.append(f"- {summary} Reason: {rationale}")
            else:
                lines.append(f"- {summary}")
        return "\n".join(lines).strip()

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
