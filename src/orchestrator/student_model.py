"""Student model types and persistence for Sofi V2.

This is the learner notebook for the new orchestration layer.
It is separate from Sofi's teacher identity and separate from study artifacts.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import copy
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import yaml

from services.markdown_renderer import render_student_model

logger = logging.getLogger(__name__)


class StudentMemoryDecision(str, Enum):
    """How a new learner observation should affect the student model."""

    ADD = "add"
    UPDATE = "update"
    NOOP = "noop"


STUDENT_MEMORY_SECTIONS = {
    "inferred_profile",
    "progress_patterns",
    "relationship_memory",
    "motivations",
    "limitations",
    "relationship_dynamics",
}

THEORY_OF_MIND_SECTIONS = (
    "motivations",
    "limitations",
    "relationship_dynamics",
)


def utc_now_iso() -> str:
    """Return a stable UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class StudentMemoryEntry:
    """One evidence-backed learner memory."""

    entry_id: str
    summary: str
    section: str = "inferred_profile"
    evidence: List[str] = field(default_factory=list)
    confidence: float = 0.5
    source: str = "session_reflection"
    status: str = "active"
    superseded_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class StudentMemoryUpdate:
    """Candidate mutation to the student model."""

    decision: StudentMemoryDecision
    summary: str
    section: str = "inferred_profile"
    evidence: List[str] = field(default_factory=list)
    confidence: float = 0.5
    target_entry_id: str = ""
    source: str = "session_reflection"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class StudentModel:
    """The learner model Sofi updates over time."""

    goals_and_constraints: Dict[str, Any] = field(default_factory=dict)
    stated_preferences_about_self: Dict[str, Any] = field(default_factory=dict)
    communication_preferences: Dict[str, Any] = field(default_factory=dict)
    interaction_preferences: Dict[str, Any] = field(default_factory=dict)
    explanation_preferences: Dict[str, Any] = field(default_factory=dict)
    feedback_preferences: Dict[str, Any] = field(default_factory=dict)
    session_preferences: Dict[str, Any] = field(default_factory=dict)
    inferred_profile: List[StudentMemoryEntry] = field(default_factory=list)
    progress_patterns: List[StudentMemoryEntry] = field(default_factory=list)
    relationship_memory: List[StudentMemoryEntry] = field(default_factory=list)
    motivations: List[StudentMemoryEntry] = field(default_factory=list)
    limitations: List[StudentMemoryEntry] = field(default_factory=list)
    relationship_dynamics: List[StudentMemoryEntry] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class StudentModelStore:
    """Load, save, and revise student models on disk."""

    def __init__(self, project_root: Optional[Path] = None):
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parents[2]
        self.learners_root = Path(
            os.getenv("SOFI_LEARNERS_PATH") or self.project_root / "learners"
        )

    def get_path(self, user_id: str) -> Path:
        """Return the on-disk path for a learner's student model."""
        return self.learners_root / self._user_folder(user_id) / "student_model.yaml"

    def get_learner_folder(self, user_id: str) -> str:
        """Return the canonical learner folder for a platform user id."""
        return self._user_folder(user_id)

    def load(self, user_id: str) -> StudentModel:
        """Load a student model or return a default shell."""
        path = self.get_path(user_id)
        if not path.exists():
            legacy_model = self._load_from_legacy_profile(user_id)
            if legacy_model:
                self.save(user_id, legacy_model)
                return legacy_model
            return self._default_model(user_id)

        try:
            with path.open("r", encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            return self._from_dict(data, user_id)
        except Exception as exc:
            logger.warning("Failed to load student model for %s: %s", user_id, exc)
            return self._default_model(user_id)

    def save(self, user_id: str, model: StudentModel) -> Path:
        """Persist a student model to disk."""
        path = self.get_path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        model.metadata = self._merged_metadata(model.metadata, {"last_updated": utc_now_iso()})
        payload = self._to_dict(model)
        markdown = render_student_model(model)
        self._atomic_write(path, yaml.safe_dump(payload, sort_keys=False, allow_unicode=False))
        self._atomic_write(path.with_suffix(".md"), markdown)

        return path

    def _user_folder(self, user_id: str) -> str:
        """Map platform user IDs to stable learner folders when user_map.yaml exists."""
        try:
            map_path = self.learners_root / "user_map.yaml"
            if map_path.exists():
                with map_path.open("r", encoding="utf-8") as handle:
                    user_map = yaml.safe_load(handle) or {}
                return user_map.get(user_id, user_id)
        except Exception as exc:
            logger.warning("Could not read learner user_map.yaml: %s", exc)
        return user_id

    def _load_from_legacy_profile(self, user_id: str) -> Optional[StudentModel]:
        """Create a V2 student model from the older profile.yaml when available."""
        profile_path = self.learners_root / self._user_folder(user_id) / "profile.yaml"
        if not profile_path.exists():
            return None

        try:
            with profile_path.open("r", encoding="utf-8") as handle:
                profile = yaml.safe_load(handle) or {}
        except Exception as exc:
            logger.warning("Could not import legacy profile for %s: %s", user_id, exc)
            return None

        now = utc_now_iso()
        model = self._default_model(user_id)
        metadata = profile.get("metadata", {}) or {}
        communication = profile.get("communication", {}) or {}
        explanation = profile.get("explanation_preferences", {}) or {}
        feedback = profile.get("feedback_preferences", {}) or {}
        interaction = profile.get("interaction_preferences", {}) or {}
        session_preferences = profile.get("session_preferences", {}) or {}
        learning_level = profile.get("learning_level", {}) or {}
        motivations = profile.get("motivations", {}) or {}
        sensitivity = profile.get("sensitivity", {}) or {}

        model.goals_and_constraints["preferred_subjects"] = ["general learning"]
        model.goals_and_constraints["study_goals"] = ["Continue learning with Sofico"]
        model.goals_and_constraints["current_priorities"] = ["Continue learning with Sofico"]
        model.communication_preferences = copy.deepcopy(communication)
        model.interaction_preferences = copy.deepcopy(interaction)
        model.explanation_preferences = copy.deepcopy(explanation)
        model.feedback_preferences = copy.deepcopy(feedback)
        if sensitivity.get("error_sensitivity") and not model.feedback_preferences.get("error_sensitivity"):
            model.feedback_preferences["error_sensitivity"] = sensitivity.get("error_sensitivity")
        model.session_preferences = copy.deepcopy(session_preferences)
        if learning_level and not model.session_preferences.get("learning_level"):
            model.session_preferences["learning_level"] = learning_level

        preferences = []
        if explanation.get("style"):
            preferences.append(f"Explanation style: {explanation['style']}")
        if communication.get("explanation_depth"):
            preferences.append(f"Explanation depth: {communication['explanation_depth']}")
        if feedback.get("style"):
            preferences.append(f"Feedback style: {feedback['style']}")
        if feedback.get("criticism_directness"):
            preferences.append(f"Correction directness: {feedback['criticism_directness']}")
        metaphor_preferences = (communication.get("metaphor_preferences", {}) or {}).get("preferred", [])
        if metaphor_preferences:
            preferences.append("Preferred metaphors: " + ", ".join(metaphor_preferences))

        model.stated_preferences_about_self["learning_preferences"] = preferences or ["Use the existing learner profile."]
        model.stated_preferences_about_self["direct_statements"] = preferences or ["Imported from existing learner profile."]
        motivation_primary = str(motivations.get("primary", "") or "").strip()
        if motivation_primary:
            model.motivations = [
                StudentMemoryEntry(
                    entry_id=uuid4().hex,
                    summary=motivation_primary,
                    section="motivations",
                    evidence=["Imported from legacy profile motivations.primary"],
                    confidence=0.9,
                    source="legacy_profile_import",
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
            ]
        model.metadata = self._merged_metadata(
            model.metadata,
            {
                "imported_from": "profile.yaml",
                "imported_at": now,
                "legacy_profile_path": str(profile_path),
                "requires_v2_onboarding": True,
                "legacy_profile_needs_review": True,
            },
        )
        return model

    def apply_updates(
        self,
        user_id: str,
        updates: List[StudentMemoryUpdate],
        model: Optional[StudentModel] = None,
    ) -> StudentModel:
        """Apply ADD / UPDATE / NOOP updates while preserving history."""
        working = copy.deepcopy(model or self.load(user_id))
        applied = 0

        for update in updates:
            if update.decision == StudentMemoryDecision.NOOP:
                continue

            if update.section not in STUDENT_MEMORY_SECTIONS:
                logger.warning("Ignoring student memory update with unknown section: %s", update.section)
                continue

            if update.decision == StudentMemoryDecision.ADD:
                self._append_entry(working, update)
                applied += 1
                continue

            if update.decision == StudentMemoryDecision.UPDATE:
                if not update.target_entry_id:
                    logger.warning("UPDATE missing target_entry_id; degrading to ADD")
                    self._append_entry(working, update)
                    applied += 1
                    continue
                if self._supersede_entry(working, update):
                    applied += 1
                else:
                    logger.warning("Could not find target entry %s; degrading to ADD", update.target_entry_id)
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

    def _default_model(self, user_id: str) -> StudentModel:
        """Return a clean starting learner notebook."""
        now = utc_now_iso()
        return StudentModel(
            goals_and_constraints={},
            stated_preferences_about_self={},
            communication_preferences={},
            interaction_preferences={},
            explanation_preferences={},
            feedback_preferences={},
            session_preferences={},
            inferred_profile=[],
            progress_patterns=[],
            relationship_memory=[],
            motivations=[],
            limitations=[],
            relationship_dynamics=[],
            metadata={
                "schema_version": 2,
                "created_at": now,
                "last_updated": now,
            },
        )

    def _from_dict(self, data: Dict[str, Any], user_id: str) -> StudentModel:
        """Normalize raw YAML into a StudentModel."""
        model = self._default_model(user_id)
        model.goals_and_constraints = data.get("goals_and_constraints", {})
        model.stated_preferences_about_self = data.get("stated_preferences_about_self", {})
        model.communication_preferences = data.get("communication_preferences", {})
        model.interaction_preferences = data.get("interaction_preferences", {})
        model.explanation_preferences = data.get("explanation_preferences", {})
        model.feedback_preferences = data.get("feedback_preferences", {})
        model.session_preferences = data.get("session_preferences", {})
        model.inferred_profile = self._parse_entries(data.get("inferred_profile", []), "inferred_profile")
        model.progress_patterns = self._parse_entries(data.get("progress_patterns", []), "progress_patterns")
        model.relationship_memory = self._parse_entries(data.get("relationship_memory", []), "relationship_memory")
        for section in THEORY_OF_MIND_SECTIONS:
            setattr(model, section, self._parse_entries(data.get(section, []), section))
        model.metadata = self._merged_metadata(model.metadata, data.get("metadata", {}))
        return model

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

    def _to_dict(self, model: StudentModel) -> Dict[str, Any]:
        """Convert the student model to a YAML-safe dict."""
        out: Dict[str, Any] = {
            "goals_and_constraints": model.goals_and_constraints,
            "stated_preferences_about_self": model.stated_preferences_about_self,
            "communication_preferences": model.communication_preferences,
            "interaction_preferences": model.interaction_preferences,
            "explanation_preferences": model.explanation_preferences,
            "feedback_preferences": model.feedback_preferences,
            "session_preferences": model.session_preferences,
            "inferred_profile": [asdict(entry) for entry in model.inferred_profile],
            "progress_patterns": [asdict(entry) for entry in model.progress_patterns],
            "relationship_memory": [asdict(entry) for entry in model.relationship_memory],
        }
        for section in THEORY_OF_MIND_SECTIONS:
            out[section] = [asdict(entry) for entry in getattr(model, section, [])]
        out["metadata"] = model.metadata
        return out

    def _append_entry(self, model: StudentModel, update: StudentMemoryUpdate) -> StudentMemoryEntry:
        """Create a fresh active memory entry."""
        now = utc_now_iso()
        entry = StudentMemoryEntry(
            entry_id=uuid4().hex,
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
        self._get_section(model, update.section).append(entry)
        return entry

    def _supersede_entry(self, model: StudentModel, update: StudentMemoryUpdate) -> bool:
        """Preserve the old memory, then append a new active revision."""
        section_entries = self._get_section(model, update.section)
        for entry in section_entries:
            if entry.entry_id != update.target_entry_id:
                continue

            replacement = self._append_entry(model, update)
            entry.status = "superseded"
            entry.superseded_by = replacement.entry_id
            entry.updated_at = replacement.created_at
            return True
        return False

    def _get_section(self, model: StudentModel, section: str) -> List[StudentMemoryEntry]:
        """Return the correct memory section list."""
        return getattr(model, section)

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
