"""Resolve Sofico's tutor identity from bootstrap defaults plus optional user overrides."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Dict, Optional

from config.personality import get_archetype_voice

logger = logging.getLogger(__name__)


class TutorConfigService:
    """Centralize tutor config persistence, migration, and runtime resolution."""

    def __init__(self, data_service: Any, profile_service: Any = None):
        self.data_service = data_service
        self.profile_service = profile_service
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
        migrate_legacy: bool = True,
    ) -> Dict[str, Any]:
        """Return the effective tutor identity for one user.

        Resolution order:
        1. `tutor.yaml` override if present
        2. legacy `profile.character` migrated once into `tutor.yaml`
        3. bootstrap defaults for a neutral new-user tutor

        Result is cached per user for the process lifetime; `save()` and
        `invalidate()` clear the cache on writes.
        """
        cached = self._resolved_cache.get(user_id)
        if cached is not None:
            return cached

        raw = self.load_raw(user_id)
        if not raw and migrate_legacy:
            raw = self._migrate_legacy_profile_character(user_id, bootstrap) or {}

        default_name = self._default_name(bootstrap)
        default_voice = self._default_voice_prompt(default_name, bootstrap)

        tutor_name = str(raw.get("name", "") or default_name).strip() or default_name
        persona = str(raw.get("persona", "") or "").strip() or None
        voice_preset = str(raw.get("voice_preset", "") or raw.get("archetype", "") or "").strip() or None

        if persona:
            voice_prompt = persona
            source = "tutor.yaml"
            customized = True
        elif voice_preset:
            voice_prompt = get_archetype_voice(voice_preset)
            source = "tutor.yaml"
            customized = True
        else:
            voice_prompt = default_voice
            source = "bootstrap"
            customized = False

        resolved = {
            "name": tutor_name,
            "persona": persona,
            "voice_preset": voice_preset,
            "voice_prompt": voice_prompt,
            "customized": customized,
            "source": source,
        }
        self._resolved_cache[user_id] = resolved
        return resolved

    def _migrate_legacy_profile_character(
        self,
        user_id: str,
        bootstrap: Optional[Any],
    ) -> Dict[str, Any]:
        """Move old profile.character tutor settings into tutor.yaml once."""
        profile = self._load_profile(user_id)
        character = dict((profile.get("character", {}) or {}))
        persona = str(character.get("persona_description", "") or "").strip() or None
        voice_preset = str(character.get("archetype", "") or "").strip() or None
        if not persona and not voice_preset:
            return {}

        tutor_config = {
            "name": self._default_name(bootstrap),
            "persona": persona or "",
            "voice_preset": voice_preset or "",
            "customized_at": datetime.now(timezone.utc).isoformat(),
            "source": "migrated_from_profile_character",
        }
        try:
            self.save(user_id, tutor_config)
            self._strip_legacy_character(user_id, profile)
            logger.info(f"Migrated legacy profile.character into tutor.yaml for {user_id}")
        except Exception as exc:
            logger.warning(f"Could not migrate tutor config for {user_id}: {exc}")
            return {}
        return tutor_config

    def _load_profile(self, user_id: str) -> Dict[str, Any]:
        if self.profile_service is not None:
            try:
                return dict(self.profile_service.load_profile(user_id) or {})
            except Exception:
                pass
        if self.data_service and hasattr(self.data_service, "load_profile"):
            try:
                return dict(self.data_service.load_profile(user_id) or {})
            except Exception:
                pass
        return {}

    def _strip_legacy_character(self, user_id: str, profile: Dict[str, Any]) -> None:
        if not profile or "character" not in profile:
            return
        profile = dict(profile)
        profile.pop("character", None)
        metadata = dict((profile.get("metadata", {}) or {}))
        metadata["tutor_migrated_at"] = datetime.now(timezone.utc).isoformat()
        profile["metadata"] = metadata
        if self.data_service and hasattr(self.data_service, "save_profile"):
            self.data_service.save_profile(user_id, profile)
        if self.profile_service is not None:
            try:
                self.profile_service.invalidate_cache(user_id)
            except Exception:
                pass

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
