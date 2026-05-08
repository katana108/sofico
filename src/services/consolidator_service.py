"""Consolidator that folds pending observations into the structured student model.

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
import os
from typing import Any, Dict, List, Optional

import anthropic

from llm_utils import MODEL_DEFAULT, llm_text
from orchestrator.student_model import (
    THEORY_OF_MIND_SECTIONS,
    StudentMemoryDecision,
    StudentMemoryUpdate,
    StudentModel,
    StudentModelStore,
)
from services.observation_service import ObservationService

logger = logging.getLogger(__name__)


SECTION_GUIDANCE: Dict[str, str] = {
    "emotional_landscape": (
        "Emotional states the learner shows over time — recurring patterns, "
        "not one-off moods. e.g. 'often feels shame when forgetting vocab'."
    ),
    "motivations": (
        "What drives this learner — internal vs external, stakes, goals. "
        "e.g. 'studying for PhD application, high stakes'."
    ),
    "limitations": (
        "What they struggle with — cognitive, situational, time, energy. "
        "e.g. 'cannot focus after 3pm', 'short working memory for sequences'."
    ),
    "self_narrative": (
        "How the learner sees themselves — their identity, the story they "
        "tell about who they are. e.g. 'identifies as a slow reader'."
    ),
    "life_context": (
        "Situational facts about their life — work, family, health, location. "
        "e.g. 'mother is ill', 'works night shifts'."
    ),
    "values": (
        "What they care about, ethically or aesthetically. e.g. 'prefers "
        "rigor over ease', 'cares about teaching others'."
    ),
    "relationship_dynamics": (
        "How they relate to Sofico — trust level, distance, testing, "
        "appreciation. e.g. 'pushes back on teaching style'."
    ),
    "unspoken": (
        "Things implied across turns but never stated outright. Use "
        "sparingly — must have multiple turns of evidence."
    ),
}


_CONSOLIDATOR_SYSTEM = """You consolidate raw observations about a learner
into their structured profile. You decide for each observation: ADD a new
entry, UPDATE / supersede an existing one, or NOOP (already covered, or too
weak).

Rules:
- Be conservative. NOOP is the right answer most of the time.
- ADD only if the signal is genuinely new and supported by evidence.
- UPDATE when an existing entry is now wrong, expanded, or refined — set
  target_entry_id to the existing entry's id.
- Keep summaries short, specific, and grounded in evidence. NOT "feels things"
  — instead "feels shame about forgetting basic vocabulary".
- Confidence: 0.3-0.5 for one-off signals, 0.6-0.8 for repeated patterns,
  0.9+ only for explicit self-statements with strong evidence.
- evidence: copy short verbatim quotes or paraphrases from the user's turns.
- Do NOT invent. If signals don't support a section, return [].

Return JSON ONLY in this exact shape:
{
  "updates": [
    {
      "decision": "add" | "update" | "noop",
      "summary": "short specific statement",
      "evidence": ["quote 1", "quote 2"],
      "confidence": 0.6,
      "target_entry_id": "<existing entry id, only for update>"
    }
  ]
}""".strip()


class ConsolidatorService:
    """Fold pending observations into the structured student model."""

    def __init__(
        self,
        student_model_store: Optional[StudentModelStore] = None,
        observation_service: Optional[ObservationService] = None,
        model: str = MODEL_DEFAULT,
        client: Optional[anthropic.Anthropic] = None,
        data_service: Optional[Any] = None,
    ):
        self.student_model_store = student_model_store or StudentModelStore()
        self.observation_service = observation_service or ObservationService(
            data_service=data_service,
        )
        self.model = model
        self.client = client or anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    def consolidate(self, user_id: str, learner_folder: Optional[str] = None) -> Dict[str, Any]:
        """Consolidate one learner's pending observations into the student model.

        Returns a summary dict: {pending_count, applied_count, sections_touched}.
        """
        pending = self.observation_service.load_pending(user_id, learner_folder=learner_folder)
        if not pending:
            return {"pending_count": 0, "applied_count": 0, "sections_touched": []}

        flattened = self._flatten_observations(pending)
        if not flattened:
            self.observation_service.clear_pending(user_id, learner_folder=learner_folder)
            return {"pending_count": len(pending), "applied_count": 0, "sections_touched": []}

        model = self.student_model_store.load(user_id)
        all_updates: List[StudentMemoryUpdate] = []
        sections_touched: List[str] = []

        for section in THEORY_OF_MIND_SECTIONS:
            section_updates = self._consolidate_section(model, section, flattened)
            if section_updates:
                all_updates.extend(section_updates)
                sections_touched.append(section)

        if not all_updates:
            self.observation_service.clear_pending(user_id, learner_folder=learner_folder)
            return {"pending_count": len(pending), "applied_count": 0, "sections_touched": []}

        updated_model = self.student_model_store.apply_updates(user_id, all_updates, model=model)
        self.student_model_store.save(user_id, updated_model)
        self.observation_service.clear_pending(user_id, learner_folder=learner_folder)

        applied_count = sum(
            1 for u in all_updates if u.decision != StudentMemoryDecision.NOOP
        )
        return {
            "pending_count": len(pending),
            "applied_count": applied_count,
            "sections_touched": sections_touched,
        }

    def _flatten_observations(self, pending: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Compact each observation into a turn the LLM can scan quickly."""
        flattened: List[Dict[str, Any]] = []
        for record in pending:
            signals = record.get("signals", {}) or {}
            if not any(signals.get(k) for k in ("emotional", "motivational", "cognitive", "relational", "biographical")):
                continue
            flattened.append(
                {
                    "timestamp": record.get("timestamp", ""),
                    "user_message": record.get("user_message", ""),
                    "salience": record.get("salience", "low"),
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

    def _consolidate_section(
        self,
        model: StudentModel,
        section: str,
        observations: List[Dict[str, Any]],
    ) -> List[StudentMemoryUpdate]:
        """One LLM pass producing updates for one ToM section."""
        existing_entries = [
            entry for entry in getattr(model, section, []) if entry.status == "active"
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

        user_block = (
            f"Section: {section}\n"
            f"Section meaning: {SECTION_GUIDANCE.get(section, '')}\n\n"
            f"Existing entries (active):\n{json.dumps(existing_payload, indent=2)}\n\n"
            f"New observations (each turn includes raw signals across all axes — "
            f"extract only what fits THIS section, return [] if nothing fits):\n"
            f"{json.dumps(observations, indent=2)}"
        )

        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=1500,
                system=_CONSOLIDATOR_SYSTEM,
                messages=[{"role": "user", "content": user_block}],
            )
            raw = llm_text(resp).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            payload = json.loads(raw)
        except Exception as exc:
            logger.warning(f"consolidator call failed for section {section}: {exc}")
            return []

        return self._coerce_updates(payload.get("updates", []) or [], section)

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
