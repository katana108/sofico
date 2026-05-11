"""Student profile types and persistence for Sofi V2.

This is the learner's personhood notebook: identity, biographical context,
interests, and deeper evidence-backed personal patterns. It is separate from
the pedagogical student model, which tracks how the learner learns.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import copy
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import yaml

from services.markdown_renderer import render_student_profile

from .student_model import (
    StudentMemoryDecision,
    StudentMemoryEntry,
    StudentMemoryUpdate,
    utc_now_iso,
)

logger = logging.getLogger(__name__)


STUDENT_PROFILE_MEMORY_SECTIONS = {
    "biographical",
    "emotional_landscape",
    "values",
    "self_narrative",
    "unspoken",
}


@dataclass
class StudentProfile:
    """Who the learner is as a person, separate from how they learn."""

    identity: Dict[str, Any] = field(default_factory=dict)
    biographical: List[StudentMemoryEntry] = field(default_factory=list)
    interests: Dict[str, Any] = field(default_factory=dict)
    emotional_landscape: List[StudentMemoryEntry] = field(default_factory=list)
    values: List[StudentMemoryEntry] = field(default_factory=list)
    self_narrative: List[StudentMemoryEntry] = field(default_factory=list)
    unspoken: List[StudentMemoryEntry] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class StudentProfileStore:
    """Load, save, and revise student profiles on disk."""

    def __init__(self, project_root: Optional[Path] = None):
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
        self.learners_root = Path(
            os.getenv("SOFI_LEARNERS_PATH") or self.project_root / "learners"
        )

    def get_path(self, user_id: str) -> Path:
        """Return the on-disk path for a learner's profile."""
        return self.learners_root / self._user_folder(user_id) / "student_profile.yaml"

    def load(self, user_id: str) -> StudentProfile:
        """Load a student profile or synthesize one from legacy files."""
        path = self.get_path(user_id)
        if not path.exists():
            legacy_profile = self._load_from_legacy_sources(user_id)
            if legacy_profile:
                self.save(user_id, legacy_profile)
                return legacy_profile
            return self._default_profile(user_id)

        try:
            with path.open("r", encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            return self._from_dict(data, user_id)
        except Exception as exc:
            logger.warning("Failed to load student profile for %s: %s", user_id, exc)
            return self._default_profile(user_id)

    def save(self, user_id: str, profile: StudentProfile) -> Path:
        """Persist a student profile to disk."""
        path = self.get_path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        profile.metadata = self._merged_metadata(
            profile.metadata,
            {"last_updated": utc_now_iso()},
        )
        payload = self._to_dict(profile)
        markdown = render_student_profile(profile)
        self._atomic_write(path, yaml.safe_dump(payload, sort_keys=False, allow_unicode=False))
        self._atomic_write(path.with_suffix(".md"), markdown)
        return path

    def apply_updates(
        self,
        user_id: str,
        updates: List[StudentMemoryUpdate],
        profile: Optional[StudentProfile] = None,
    ) -> StudentProfile:
        """Apply ADD / UPDATE / NOOP updates to the student profile."""
        working = copy.deepcopy(profile or self.load(user_id))
        applied = 0

        for update in updates:
            if update.decision == StudentMemoryDecision.NOOP:
                continue
            if update.section not in STUDENT_PROFILE_MEMORY_SECTIONS:
                logger.warning(
                    "Ignoring student profile update with unknown section: %s",
                    update.section,
                )
                continue

            if update.decision == StudentMemoryDecision.ADD:
                self._append_entry(working, update)
                applied += 1
                continue

            if update.decision == StudentMemoryDecision.UPDATE:
                if not update.target_entry_id:
                    logger.warning("Profile UPDATE missing target_entry_id; degrading to ADD")
                    self._append_entry(working, update)
                    applied += 1
                    continue
                if self._supersede_entry(working, update):
                    applied += 1
                else:
                    logger.warning(
                        "Could not find target profile entry %s; degrading to ADD",
                        update.target_entry_id,
                    )
                    self._append_entry(working, update)
                    applied += 1

        working.metadata = self._merged_metadata(
            working.metadata,
            {
                "last_updated": utc_now_iso(),
                "last_update_count": applied,
            },
        )
        return working

    def _user_folder(self, user_id: str) -> str:
        """Map platform user ids to stable learner folders when user_map.yaml exists."""
        try:
            map_path = self.learners_root / "user_map.yaml"
            if map_path.exists():
                with map_path.open("r", encoding="utf-8") as handle:
                    user_map = yaml.safe_load(handle) or {}
                return user_map.get(user_id, user_id)
        except Exception as exc:
            logger.warning("Could not read learner user_map.yaml: %s", exc)
        return user_id

    def _load_from_legacy_sources(self, user_id: str) -> Optional[StudentProfile]:
        """Create a profile from the old profile.yaml and/or student_model.yaml."""
        learner_dir = self.learners_root / self._user_folder(user_id)
        old_profile_path = learner_dir / "profile.yaml"
        old_model_path = learner_dir / "student_model.yaml"

        old_profile: Dict[str, Any] = {}
        old_model: Dict[str, Any] = {}
        if old_profile_path.exists():
            try:
                with old_profile_path.open("r", encoding="utf-8") as handle:
                    old_profile = yaml.safe_load(handle) or {}
            except Exception as exc:
                logger.warning("Could not read legacy profile for %s: %s", user_id, exc)
        if old_model_path.exists():
            try:
                with old_model_path.open("r", encoding="utf-8") as handle:
                    old_model = yaml.safe_load(handle) or {}
            except Exception as exc:
                logger.warning("Could not read legacy student model for %s: %s", user_id, exc)

        if not old_profile and not old_model:
            return None

        profile = self._default_profile(user_id)
        profile.identity = dict(old_model.get("identity", {}) or {})
        profile.identity.setdefault("user_id", user_id)
        profile.identity.setdefault("learner_folder", self._user_folder(user_id))

        legacy_metadata = dict(old_profile.get("metadata", {}) or {})
        learner_name = str(legacy_metadata.get("learner_name", "") or "").strip()
        if learner_name:
            profile.identity.setdefault("learner_name", learner_name)
            profile.identity.setdefault("preferred_form_of_address", learner_name)

        profile.interests = dict(old_profile.get("interests", {}) or {})
        profile.biographical = self._parse_entries(
            old_model.get("life_context", []),
            section="biographical",
        )
        profile.emotional_landscape = self._parse_entries(
            old_model.get("emotional_landscape", []),
            section="emotional_landscape",
        )
        profile.values = self._parse_entries(old_model.get("values", []), section="values")
        profile.self_narrative = self._parse_entries(
            old_model.get("self_narrative", []),
            section="self_narrative",
        )
        profile.unspoken = self._parse_entries(old_model.get("unspoken", []), section="unspoken")
        profile.metadata = self._merged_metadata(
            profile.metadata,
            {
                "imported_from": ["profile.yaml", "student_model.yaml"],
                "imported_at": utc_now_iso(),
                "legacy_profile_path": str(old_profile_path),
                "legacy_student_model_path": str(old_model_path),
            },
        )
        return profile

    def _default_profile(self, user_id: str) -> StudentProfile:
        """Return a clean starting learner profile."""
        now = utc_now_iso()
        return StudentProfile(
            identity={
                "user_id": user_id,
                "learner_folder": self._user_folder(user_id),
            },
            interests={},
            metadata={
                "schema_version": 1,
                "created_at": now,
                "last_updated": now,
            },
        )

    def _from_dict(self, data: Dict[str, Any], user_id: str) -> StudentProfile:
        """Normalize raw YAML into a StudentProfile."""
        profile = self._default_profile(user_id)
        profile.identity = data.get("identity", profile.identity)
        profile.identity.setdefault("user_id", user_id)
        profile.identity.setdefault("learner_folder", self._user_folder(user_id))
        profile.interests = data.get("interests", {})
        profile.biographical = self._parse_entries(data.get("biographical", []), "biographical")
        profile.emotional_landscape = self._parse_entries(
            data.get("emotional_landscape", []),
            "emotional_landscape",
        )
        profile.values = self._parse_entries(data.get("values", []), "values")
        profile.self_narrative = self._parse_entries(
            data.get("self_narrative", []),
            "self_narrative",
        )
        profile.unspoken = self._parse_entries(data.get("unspoken", []), "unspoken")
        profile.metadata = self._merged_metadata(profile.metadata, data.get("metadata", {}))
        return profile

    def _to_dict(self, profile: StudentProfile) -> Dict[str, Any]:
        """Convert a student profile to a YAML-safe dict."""
        return {
            "identity": profile.identity,
            "biographical": [asdict(entry) for entry in profile.biographical],
            "interests": profile.interests,
            "emotional_landscape": [asdict(entry) for entry in profile.emotional_landscape],
            "values": [asdict(entry) for entry in profile.values],
            "self_narrative": [asdict(entry) for entry in profile.self_narrative],
            "unspoken": [asdict(entry) for entry in profile.unspoken],
            "metadata": profile.metadata,
        }

    def _parse_entries(self, raw_entries: Any, section: str) -> List[StudentMemoryEntry]:
        """Normalize a list of memory entry dicts."""
        entries: List[StudentMemoryEntry] = []
        for raw in raw_entries or []:
            if not isinstance(raw, dict):
                continue
            entries.append(
                StudentMemoryEntry(
                    entry_id=raw.get("entry_id", uuid4().hex),
                    summary=raw.get("summary", ""),
                    section=section,
                    evidence=list(raw.get("evidence", []) or []),
                    confidence=float(raw.get("confidence", 0.5)),
                    source=raw.get("source", "session_reflection"),
                    status=raw.get("status", "active"),
                    superseded_by=raw.get("superseded_by", ""),
                    created_at=raw.get("created_at", ""),
                    updated_at=raw.get("updated_at", ""),
                    metadata=raw.get("metadata", {}) or {},
                )
            )
        return entries

    def _append_entry(
        self,
        profile: StudentProfile,
        update: StudentMemoryUpdate,
    ) -> StudentMemoryEntry:
        """Create a fresh active memory entry."""
        now = utc_now_iso()
        entry = StudentMemoryEntry(
            entry_id=update.target_entry_id or os.urandom(8).hex(),
            summary=update.summary,
            section=update.section,
            evidence=list(update.evidence),
            confidence=update.confidence,
            source=update.source,
            status="active",
            superseded_by="",
            created_at=now,
            updated_at=now,
            metadata=dict(update.metadata),
        )
        self._get_section(profile, update.section).append(entry)
        return entry

    def _supersede_entry(self, profile: StudentProfile, update: StudentMemoryUpdate) -> bool:
        """Preserve the old memory, then append a new active revision."""
        section_entries = self._get_section(profile, update.section)
        for entry in section_entries:
            if entry.entry_id != update.target_entry_id:
                continue
            replacement = self._append_entry(profile, update)
            entry.status = "superseded"
            entry.superseded_by = replacement.entry_id
            entry.updated_at = replacement.created_at
            return True
        return False

    def _get_section(self, profile: StudentProfile, section: str) -> List[StudentMemoryEntry]:
        """Return the correct memory section list."""
        return getattr(profile, section)

    def _merged_metadata(self, base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
        """Merge metadata while preserving defaults."""
        merged = dict(base or {})
        merged.update(extra or {})
        merged.setdefault("schema_version", 1)
        return merged

    def _atomic_write(self, path: Path, content: str) -> None:
        """Write one file via temp + replace."""
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        tmp_path.write_text(content, encoding="utf-8")
        tmp_path.replace(path)
