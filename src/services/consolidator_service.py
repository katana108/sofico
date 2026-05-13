"""Consolidator that folds pending observations into the structured learner files.

The per-turn ObservationService stages raw signals into
``learners/{folder}/pending_observations.yaml``. This service runs daily (or on
explicit-end) and uses one LLM pass per theory-of-mind section to decide
whether each new signal should ADD a new memory entry, UPDATE / supersede an
existing one, or NOOP.

The consolidator never deletes the pending buffer until updates have been
saved successfully.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from llm_utils import MODEL_DEFAULT, llm_call, llm_text
from orchestrator.student_model import StudentMemoryDecision, StudentMemoryUpdate, StudentModel, StudentModelStore
from orchestrator.student_profile import StudentProfile, StudentProfileStore
from services.observation_service import ObservationService

logger = logging.getLogger(__name__)


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


PROFILE_SECTION_GUIDANCE: Dict[str, str] = {
    "emotional_landscape": (
        "Emotional states the learner shows over time — recurring patterns, "
        "not one-off moods. e.g. 'often feels shame when forgetting vocab'."
    ),
    "self_narrative": (
        "How the learner sees themselves — their identity, the story they "
        "tell about who they are. e.g. 'identifies as a slow reader'."
    ),
    "biographical": (
        "Situational facts about their life — work, family, health, location. "
        "e.g. 'mother is ill', 'works night shifts'."
    ),
    "values": (
        "What they care about, ethically or aesthetically. e.g. 'prefers "
        "rigor over ease', 'cares about teaching others'."
    ),
    "unspoken": (
        "Things implied across turns but never stated outright. Use "
        "sparingly — must have multiple turns of evidence."
    ),
}

MODEL_SECTION_GUIDANCE: Dict[str, str] = {
    "motivations": (
        "What drives this learner — internal vs external, stakes, goals. "
        "e.g. 'studying for PhD application, high stakes'."
    ),
    "limitations": (
        "What they struggle with — cognitive, situational, time, energy. "
        "e.g. 'cannot focus after 3pm', 'short working memory for sequences'."
    ),
    "relationship_dynamics": (
        "How they relate to Sofico in ways that shape teaching: trust, resistance, "
        "testing, dependence, boundary-pushing. e.g. 'pushes back on tone shifts'."
    ),
}


_CONSOLIDATOR_SYSTEM = """You consolidate raw observations about a learner
into their structured profile. The profile has multiple sections; you decide,
per section, which observations belong there and whether to ADD a new entry,
UPDATE / supersede an existing one, or NOOP (already covered, or too weak).

Rules:
- Be conservative. NOOP is the right answer most of the time.
- An observation belongs in at most one section — pick the best fit.
- ADD only if the signal is genuinely new and supported by evidence.
- UPDATE when an existing entry is now wrong, expanded, or refined — set
  target_entry_id to the existing entry's id.
- Keep summaries short, specific, and grounded in evidence. NOT "feels things"
  — instead "feels shame about forgetting basic vocabulary".
- Confidence: 0.3-0.5 for one-off signals, 0.6-0.8 for repeated patterns,
  0.9+ only for explicit self-statements with strong evidence.
- evidence: copy short verbatim quotes or paraphrases from the user's turns.
- Do NOT invent. If a section has no updates, return {"updates": []} for it.
- Session-memory evidence (when present) is supportive, not authoritative.
  Use it to strengthen or contextualize a pattern, not to blindly copy
  summaries into the learner model.

You will be given all sections at once. Return JSON ONLY in this exact shape,
keyed by section name. Every section listed in the prompt must appear in the
output (use {"updates": []} for sections with nothing to record):

{
  "sections": {
    "<section_name>": {
      "updates": [
        {
          "decision": "add" | "update" | "noop",
          "summary": "short specific statement",
          "evidence": ["quote 1", "quote 2"],
          "confidence": 0.6,
          "target_entry_id": "<existing entry id, only for update>"
        }
      ]
    }
  }
}""".strip()

_STYLE_SIGNAL_SYSTEM = """You inspect learner messages for style requests that should
change how Sofico talks or teaches.

Return JSON only:
{
  "learner_requested_style": ["explicit style ask 1", "explicit style ask 2"],
  "teaching_style": ["teaching rule 1", "teaching rule 2"]
}

Rules:
- learner_requested_style: only explicit asks like "be shorter", "define terms",
  "use more scientific language", "metaphor first".
- teaching_style: short teaching rules inferred from repeated learning-pattern
  evidence across the observations, not from one weak hint.
- Return empty lists when nothing qualifies.
- Keep each item short and concrete.
""".strip()


class ConsolidatorService:
    """Fold pending observations into profile, model, and tutor files."""

    def __init__(
        self,
        student_model_store: Optional[StudentModelStore] = None,
        student_profile_store: Optional[StudentProfileStore] = None,
        observation_service: Optional[ObservationService] = None,
        tutor_config_service: Optional[Any] = None,
        model: str = MODEL_DEFAULT,
        data_service: Optional[Any] = None,
    ):
        self.student_model_store = student_model_store or StudentModelStore()
        self.student_profile_store = student_profile_store or StudentProfileStore()
        self.observation_service = observation_service or ObservationService(
            data_service=data_service,
        )
        self.tutor_config_service = tutor_config_service
        self.data_service = data_service
        self.model = model

    def has_pending_work(self, user_id: str, learner_folder: Optional[str] = None) -> bool:
        """Return True when observations or medium-memory evidence need folding in."""
        try:
            if self.observation_service.load_pending(user_id, learner_folder=learner_folder):
                return True
        except Exception:
            pass
        memory = self._load_memory(user_id)
        return bool((memory.get("metadata", {}) or {}).get("canonical_refresh_needed_at"))

    def consolidate(self, user_id: str, learner_folder: Optional[str] = None) -> Dict[str, Any]:
        """Consolidate one learner's pending observations into the student model.

        Returns a summary dict: {pending_count, applied_count, sections_touched}.
        """
        pending = self.observation_service.load_pending(user_id, learner_folder=learner_folder)
        memory = self._load_memory(user_id)
        refresh_needed = bool((memory.get("metadata", {}) or {}).get("canonical_refresh_needed_at"))
        if not pending and not refresh_needed:
            return {"pending_count": 0, "applied_count": 0, "sections_touched": []}

        # Only build the medium-memory evidence payload when the refresh flag is
        # set. For routine observation flushes the observations themselves carry
        # the signal — sending recent-sessions + psych profile + weekly summary
        # to every section call would multiply tokens by ~9× for no extra info.
        memory_evidence = self._memory_evidence(memory) if refresh_needed else {}

        flattened = self._flatten_observations(pending)
        if not flattened and not memory_evidence:
            self.observation_service.clear_pending(user_id, learner_folder=learner_folder)
            self._clear_memory_refresh_flag(user_id)
            return {"pending_count": len(pending), "applied_count": 0, "sections_touched": []}

        profile = self.student_profile_store.load(user_id)
        model = self.student_model_store.load(user_id)

        # One coalesced LLM call covers all profile + model sections at once.
        # The previous implementation made 8 separate calls (5 profile + 3
        # model). Each was a CLI cold-start under subscription auth — the
        # combined call collapses that to one round trip while still scoping
        # each section's guidance and existing entries inside the prompt so
        # dedup/update logic is unaffected.
        profile_updates, model_updates, sections_touched = self._consolidate_all_sections(
            profile=profile,
            model=model,
            observations=flattened,
            memory_evidence=memory_evidence,
        )

        if self.tutor_config_service is not None:
            style_updates = self._extract_style_updates(flattened)
            for style_line in style_updates.get("learner_requested_style", []):
                self.tutor_config_service.append_learner_requested_style(user_id, style_line)
                sections_touched.append("learner_requested_style")
            for style_line in style_updates.get("teaching_style", []):
                self.tutor_config_service.append_teaching_style(user_id, style_line)
                sections_touched.append("teaching_style")

        if not profile_updates and not model_updates and not sections_touched:
            self.observation_service.clear_pending(user_id, learner_folder=learner_folder)
            self._clear_memory_refresh_flag(user_id)
            return {"pending_count": len(pending), "applied_count": 0, "sections_touched": []}

        if profile_updates:
            updated_profile = self.student_profile_store.apply_updates(
                user_id,
                profile_updates,
                profile=profile,
            )
            self.student_profile_store.save(user_id, updated_profile)
        if model_updates:
            updated_model = self.student_model_store.apply_updates(user_id, model_updates, model=model)
            self.student_model_store.save(user_id, updated_model)
        self.observation_service.clear_pending(user_id, learner_folder=learner_folder)
        self._clear_memory_refresh_flag(user_id)

        applied_count = sum(
            1 for u in [*profile_updates, *model_updates] if u.decision != StudentMemoryDecision.NOOP
        )
        return {
            "pending_count": len(pending),
            "applied_count": applied_count,
            "sections_touched": sorted(set(sections_touched)),
        }

    def _flatten_observations(self, pending: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Compact each observation into a turn the LLM can scan quickly."""
        flattened: List[Dict[str, Any]] = []
        for record in pending:
            signals = record.get("signals", {}) or {}
            salience = str(record.get("salience", "low") or "low").lower()
            if salience not in {"medium", "high"}:
                continue
            if not any(signals.get(k) for k in ("emotional", "motivational", "cognitive", "relational", "biographical")):
                continue
            flattened.append(
                {
                    "timestamp": record.get("timestamp", ""),
                    "user_message": record.get("user_message", ""),
                    "salience": salience,
                    "signals": {
                        "emotional": list(signals.get("emotional", []) or []),
                        "motivational": list(signals.get("motivational", []) or []),
                        "cognitive": list(signals.get("cognitive", []) or []),
                        "relational": list(signals.get("relational", []) or []),
                        "biographical": list(signals.get("biographical", []) or []),
                    },
                }
            )
        return flattened

    def _consolidate_all_sections(
        self,
        profile: Any,
        model: Any,
        observations: List[Dict[str, Any]],
        memory_evidence: Dict[str, Any],
    ) -> tuple[List[StudentMemoryUpdate], List[StudentMemoryUpdate], List[str]]:
        """One LLM call producing per-section updates for the whole profile.

        Returns ``(profile_updates, model_updates, sections_touched)``. The
        coalesced call still scopes existing entries and section guidance
        section-by-section inside the prompt, so dedup behavior matches the
        per-section path. Missing or malformed sections in the response are
        treated as empty — we never abort the whole consolidation because
        the LLM dropped a key.
        """
        owners_by_section: Dict[str, Any] = {
            **{section: profile for section in PROFILE_SECTION_GUIDANCE},
            **{section: model for section in MODEL_SECTION_GUIDANCE},
        }

        section_blocks: List[str] = []
        for section, guidance in (
            *PROFILE_SECTION_GUIDANCE.items(),
            *MODEL_SECTION_GUIDANCE.items(),
        ):
            owner = owners_by_section[section]
            existing_entries = [
                entry for entry in getattr(owner, section, []) if entry.status == "active"
            ]
            existing_payload = [
                {
                    "entry_id": entry.entry_id,
                    "summary": entry.summary,
                    "evidence": entry.evidence[:3],
                    "confidence": entry.confidence,
                }
                for entry in existing_entries
            ]
            section_blocks.append(
                f"### Section: {section}\n"
                f"Section meaning: {guidance}\n"
                f"Existing entries (active):\n{json.dumps(existing_payload, indent=2)}"
            )

        user_block = (
            "Sections to consolidate (each independent — pick the best fit per "
            "observation, do not duplicate the same signal across sections):\n\n"
            + "\n\n".join(section_blocks)
            + "\n\n### New observations (raw signals across all axes — assign "
            "each to the best-fitting section, NOOP everything else):\n"
            + json.dumps(observations, indent=2)
            + "\n\n### Session-memory evidence (supportive, not authoritative; "
            "may be empty):\n"
            + json.dumps(memory_evidence, indent=2)
        )

        try:
            resp = llm_call(
                model=self.model,
                max_tokens=4000,
                system=_CONSOLIDATOR_SYSTEM,
                messages=[{"role": "user", "content": user_block}],
                label="consolidator",
            )
            raw = llm_text(resp).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            payload = json.loads(raw)
        except Exception as exc:
            logger.warning("coalesced consolidator call failed: %s", exc)
            return [], [], []

        sections = payload.get("sections", {}) or {}
        if not isinstance(sections, dict):
            logger.warning("coalesced consolidator returned non-dict sections; dropping")
            return [], [], []

        profile_updates: List[StudentMemoryUpdate] = []
        model_updates: List[StudentMemoryUpdate] = []
        sections_touched: List[str] = []

        for section, owner in owners_by_section.items():
            block = sections.get(section)
            if not isinstance(block, dict):
                continue
            raw_updates = block.get("updates", []) or []
            section_updates = self._coerce_updates(raw_updates, section)
            if not section_updates:
                continue
            if section in PROFILE_SECTION_GUIDANCE:
                profile_updates.extend(section_updates)
            else:
                model_updates.extend(section_updates)
            sections_touched.append(section)

        return profile_updates, model_updates, sections_touched

    def _extract_style_updates(self, observations: List[Dict[str, Any]]) -> Dict[str, List[str]]:
        """Extract explicit style asks and strong teaching-style rules."""
        try:
            resp = llm_call(
                model=self.model,
                max_tokens=700,
                system=_STYLE_SIGNAL_SYSTEM,
                messages=[{"role": "user", "content": json.dumps(observations, indent=2)}],
                label="consolidator-style",
            )
            raw = llm_text(resp).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            payload = json.loads(raw)
        except Exception as exc:
            logger.warning("style extraction failed: %s", exc)
            return {"learner_requested_style": [], "teaching_style": []}

        return {
            "learner_requested_style": [
                str(item).strip()
                for item in (payload.get("learner_requested_style", []) or [])
                if str(item).strip()
            ],
            "teaching_style": [
                str(item).strip()
                for item in (payload.get("teaching_style", []) or [])
                if str(item).strip()
            ],
        }

    def _load_memory(self, user_id: str) -> Dict[str, Any]:
        if self.data_service is not None and hasattr(self.data_service, "load_memory"):
            try:
                return dict(self.data_service.load_memory(user_id) or {})
            except Exception as exc:
                logger.warning("Could not load memory for consolidation (%s): %s", user_id, exc)
        return {}

    def _clear_memory_refresh_flag(self, user_id: str) -> None:
        if self.data_service is None:
            return
        try:
            memory = dict(self.data_service.load_memory(user_id) or {})
            metadata = dict(memory.get("metadata", {}) or {})
            metadata.pop("canonical_refresh_needed_at", None)
            metadata["last_canonical_refresh_at"] = _utc_iso_now()
            memory["metadata"] = metadata
            self.data_service.save_memory(user_id, memory)
        except Exception as exc:
            logger.warning("Could not clear canonical refresh flag for %s: %s", user_id, exc)

    def _memory_evidence(self, memory: Dict[str, Any]) -> Dict[str, Any]:
        """Return compact medium-memory evidence for canonical consolidation."""
        sessions = list(memory.get("session_history", []) or [])[-6:]
        recent_sessions = [
            {
                "date": str(session.get("date", "") or ""),
                "topics": list(session.get("topics", []) or []),
                "summary": str(session.get("summary", "") or ""),
                "struggles": list(session.get("struggles", []) or []),
                "strengths": list(session.get("strengths", []) or []),
                "psychological_notes": str(session.get("psychological_notes", "") or ""),
            }
            for session in sessions
        ]
        weekly = list(memory.get("weekly_summaries", []) or [])
        latest_weekly = dict(weekly[-1] or {}) if weekly else {}
        report = str(latest_weekly.get("report", "") or "").strip()
        if len(report) > 900:
            report = report[:900] + "..."
        return {
            "recent_sessions": recent_sessions,
            "psychological_profile": dict(memory.get("psychological_profile", {}) or {}),
            "latest_weekly_summary": (
                {
                    "generated_date": str(latest_weekly.get("generated_date", "") or ""),
                    "report": report,
                }
                if latest_weekly
                else {}
            ),
        }

    def _coerce_updates(
        self,
        raw_updates: List[Dict[str, Any]],
        section: str,
    ) -> List[StudentMemoryUpdate]:
        """Translate raw LLM output into typed StudentMemoryUpdate values."""
        updates: List[StudentMemoryUpdate] = []
        for raw in raw_updates:
            if not isinstance(raw, dict):
                continue
            decision_str = str(raw.get("decision", "noop") or "noop").lower()
            try:
                decision = StudentMemoryDecision(decision_str)
            except ValueError:
                logger.warning(f"unknown decision '{decision_str}' in {section}; skipping")
                continue
            if decision == StudentMemoryDecision.NOOP:
                continue
            summary = str(raw.get("summary", "") or "").strip()
            if not summary:
                continue
            try:
                confidence = float(raw.get("confidence", 0.5))
            except (TypeError, ValueError):
                confidence = 0.5
            updates.append(
                StudentMemoryUpdate(
                    decision=decision,
                    summary=summary,
                    section=section,
                    evidence=[str(e) for e in (raw.get("evidence", []) or [])],
                    confidence=max(0.0, min(1.0, confidence)),
                    target_entry_id=str(raw.get("target_entry_id", "") or ""),
                    source="consolidator",
                )
            )
        return updates
