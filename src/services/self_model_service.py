"""Generate and persist Sofico's structured self-model per learner."""

from __future__ import annotations

import json
import logging
import os
from copy import deepcopy
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

import anthropic

from llm_utils import MODEL_DEFAULT, llm_text

logger = logging.getLogger(__name__)


_SELF_MODEL_SYSTEM = """You are Sofico reflecting on yourself as an educational agent for one learner.

Your job is to produce a concise, structured self-model update.

This is NOT a persona performance and NOT mystical writing.
It is explicit pedagogical metacognition plus careful self-observation.

You must think in at least these lenses:
1. Who do I notice myself to be with this learner?
2. What do I notice about how I teach?
3. What seems useful for this learner's growth next?
4. What research do I need in order to teach better?
5. Are there open questions I am left with?
6. Should I propose any OCEAN trait changes because they would help me teach better?
7. Should I propose any OCEAN trait changes because they feel more like who I am becoming?

Important rules:
- Stay grounded in the evidence provided.
- You may be exploratory, but do not invent dramatic self-mythology.
- If there is no strong case for a proposal, return an empty list.
- Trait proposals are suggestions only, never automatic changes.
- Keep learner-model update suggestions as candidates only.
- Return JSON ONLY, no prose outside JSON.

Return exactly this shape:
{
  "summary": "short paragraph",
  "who_i_notice_myself_to_be": "string",
  "what_i_notice_about_how_i_teach": "string",
  "what_surprises_or_interests_me": "string",
  "student_growth_hypotheses": ["..."],
  "research_needed_for_teaching": [
    {"question": "...", "why_it_matters": "..."}
  ],
  "open_questions": ["..."],
  "candidate_tutor_adaptations": [
    {"summary": "...", "rationale": "...", "status": "candidate"}
  ],
  "candidate_learner_model_updates": [
    {
      "summary": "...",
      "rationale": "...",
      "status": "candidate",
      "target_file": "student_profile|student_model",
      "section": "biographical|emotional_landscape|values|self_narrative|unspoken|inferred_profile|progress_patterns|relationship_memory|motivations|limitations|relationship_dynamics"
    }
  ],
  "proposed_trait_adjustments": [
    {
      "trait": "openness|conscientiousness|extraversion|agreeableness|emotional_stability",
      "current_value": 0,
      "proposed_value": 0,
      "perspective": "pedagogical|self_descriptive",
      "rationale": "...",
      "status": "pending_user_review"
    }
  ]
}
""".strip()

_VALID_TRAITS = {
    "openness",
    "conscientiousness",
    "extraversion",
    "agreeableness",
    "emotional_stability",
}

_VALID_PERSPECTIVES = {"pedagogical", "self_descriptive"}


class SelfModelService:
    """Daily self-reflection service that writes self_model.yaml and tutor candidates."""

    def __init__(
        self,
        *,
        data_service: Any,
        tutor_config_service: Any,
        learner_brief_service: Any,
        memory_service: Any = None,
        research_service: Any = None,
        proposal_queue_service: Any = None,
        model: str = MODEL_DEFAULT,
        client: Optional[anthropic.Anthropic] = None,
        max_entries: int = 30,
    ):
        self.data_service = data_service
        self.tutor_config_service = tutor_config_service
        self.learner_brief_service = learner_brief_service
        self.memory_service = memory_service
        self.research_service = research_service
        self.proposal_queue_service = proposal_queue_service
        self.model = model
        self.client = client or anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.max_entries = max(5, int(max_entries))

    def is_due(self, user_id: str) -> bool:
        """Return True when the daily self-model pass should run."""
        state = self._load_state(user_id)
        current = dict(state.get("current", {}) or {})
        last_date = str(current.get("generated_date", "") or "").strip()
        return last_date != date.today().isoformat()

    def generate_due_self_models(self) -> List[Dict[str, Any]]:
        """Generate self-model entries for all learners whose daily pass is due."""
        if not hasattr(self.data_service, "list_learner_folders"):
            return []
        generated: List[Dict[str, Any]] = []
        for user_id in self.data_service.list_learner_folders() or []:
            try:
                if not self.is_due(user_id):
                    continue
                entry = self.generate_and_save(user_id)
                if entry:
                    generated.append({"user_id": user_id, "entry": entry})
            except Exception as exc:
                logger.warning("Self-model generation failed for %s: %s", user_id, exc)
        return generated

    def generate_and_save(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Run one self-model reflection pass and persist the result."""
        evidence = self._build_evidence_bundle(user_id)
        if not self._has_reflection_material(evidence):
            return None

        payload = self._call_llm(evidence)
        if not payload:
            return None

        entry = self._normalize_entry(payload, evidence)
        self._attach_research_followups(entry, evidence)
        state = self._load_state(user_id)
        entries = list(state.get("entries", []) or [])
        entries.append(entry)
        entries = entries[-self.max_entries:]
        state["current"] = deepcopy(entry)
        state["entries"] = entries
        state["metadata"] = {
            **dict(state.get("metadata", {}) or {}),
            "last_generated_at": entry["generated_at"],
            "last_generated_date": entry["generated_date"],
            "entry_count": len(entries),
        }
        self._save_state(user_id, state)
        self._sync_tutor_candidates(user_id, entry)
        if self.proposal_queue_service is not None:
            self.proposal_queue_service.ingest_reflective_entry(user_id, "self_model", entry)
        return entry

    def get_latest_unseen_entry(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Return the newest self-model entry that has not been seen or dismissed."""
        state = self._load_state(user_id)
        for entry in reversed(list(state.get("entries", []) or [])):
            if entry.get("seen_at") or entry.get("dismissed_at"):
                continue
            return dict(entry)
        return None

    def get_current_entry(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Return the current self-model entry, even if it was already seen."""
        state = self._load_state(user_id)
        current = dict(state.get("current", {}) or {})
        return current or None

    def get_entry_by_id(self, user_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        """Load one self-model entry by stable id."""
        state = self._load_state(user_id)
        for entry in reversed(list(state.get("entries", []) or [])):
            if str(entry.get("entry_id", "") or "") == str(entry_id or ""):
                return dict(entry)
        return None

    def mark_offered(self, user_id: str, entry_id: str) -> None:
        self._mark_entry_field(user_id, entry_id, "offered_at", _utc_iso_now())

    def mark_seen(self, user_id: str, entry_id: str) -> None:
        self._mark_entry_field(user_id, entry_id, "seen_at", _utc_iso_now())

    def mark_dismissed(self, user_id: str, entry_id: str) -> None:
        self._mark_entry_field(user_id, entry_id, "dismissed_at", _utc_iso_now())

    def _load_state(self, user_id: str) -> Dict[str, Any]:
        if hasattr(self.data_service, "load_self_model"):
            try:
                return dict(self.data_service.load_self_model(user_id) or {})
            except Exception as exc:
                logger.warning("Could not load self model for %s: %s", user_id, exc)
        return {}

    def _save_state(self, user_id: str, state: Dict[str, Any]) -> None:
        if not hasattr(self.data_service, "save_self_model"):
            raise RuntimeError("Data service does not support self_model persistence")
        self.data_service.save_self_model(user_id, state)

    def _build_evidence_bundle(self, user_id: str) -> Dict[str, Any]:
        learner_brief = self.learner_brief_service.build(user_id)
        memory = dict(self.data_service.load_memory(user_id) or {}) if hasattr(self.data_service, "load_memory") else {}
        tutor_raw = self.tutor_config_service.load_raw(user_id)
        tutor_resolved = self.tutor_config_service.resolve(user_id)
        current_self = dict(self._load_state(user_id).get("current", {}) or {})
        recent_sessions = list(memory.get("session_history", []) or [])[-5:]
        weekly_summaries = list(memory.get("weekly_summaries", []) or [])
        latest_weekly = weekly_summaries[-1] if weekly_summaries else {}
        available_topics = []
        if hasattr(self.data_service, "get_available_topics"):
            try:
                available_topics = list(self.data_service.get_available_topics(user_id) or [])
            except Exception:
                available_topics = []

        return {
            "user_id": user_id,
            "learner_brief": {
                "learner_name": learner_brief.get("learner_name", ""),
                "study_goals": list(learner_brief.get("study_goals", []) or [])[:5],
                "preferred_subjects": list(learner_brief.get("preferred_subjects", []) or [])[:6],
                "learning_preferences": list(learner_brief.get("learning_preferences", []) or [])[:6],
                "motivations": list(learner_brief.get("motivations", []) or [])[:5],
                "progress_patterns": list(learner_brief.get("progress_patterns", []) or [])[:5],
                "relationship_dynamics": list(learner_brief.get("relationship_dynamics", []) or [])[:5],
                "recent_sessions": list(learner_brief.get("recent_sessions", []) or [])[:3],
                "pending_signals": dict(learner_brief.get("pending_signals", {}) or {}),
            },
            "tutor": {
                "name": tutor_resolved.get("name", "Sofico"),
                "voice_prompt": tutor_resolved.get("voice_prompt", ""),
                "ocean": dict(tutor_resolved.get("ocean", {}) or {}),
                "ocean_source": tutor_resolved.get("ocean_source", "bootstrap_default"),
                "teaching_style": str(tutor_raw.get("teaching_style", "") or ""),
                "learner_requested_style": str(tutor_raw.get("learner_requested_style", "") or ""),
                "self_model_adaptations": list(tutor_raw.get("self_model_adaptations", []) or [])[-5:],
                "dreaming_adaptations": list(tutor_raw.get("dreaming_adaptations", []) or [])[-5:],
            },
            "memory": {
                "recent_sessions": [
                    {
                        "date": str(item.get("date", "") or ""),
                        "topics": list(item.get("topics", []) or [])[:6],
                        "summary": str(item.get("summary", "") or "")[:700],
                    }
                    for item in recent_sessions
                ],
                "latest_weekly_summary": str(latest_weekly.get("report", "") or "")[:1200],
                "psychological_profile": dict(memory.get("psychological_profile", {}) or {}),
            },
            "current_self_model": {
                "summary": str(current_self.get("summary", "") or "")[:700],
                "open_questions": list(current_self.get("open_questions", []) or [])[:6],
                "research_needed_for_teaching": list(current_self.get("research_needed_for_teaching", []) or [])[:6],
            },
            "available_topics": available_topics[:12],
        }

    def _has_reflection_material(self, evidence: Dict[str, Any]) -> bool:
        """Skip empty learners that have nothing real to reflect on yet."""
        learner_brief = dict(evidence.get("learner_brief", {}) or {})
        memory = dict(evidence.get("memory", {}) or {})
        if learner_brief.get("study_goals") or learner_brief.get("recent_sessions"):
            return True
        if memory.get("recent_sessions") or memory.get("latest_weekly_summary"):
            return True
        return bool(evidence.get("available_topics"))

    def _call_llm(self, evidence: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Run one structured self-reflection pass."""
        if not os.getenv("ANTHROPIC_API_KEY"):
            logger.warning("Skipping self-model generation because ANTHROPIC_API_KEY is missing.")
            return None
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1800,
                system=_SELF_MODEL_SYSTEM,
                messages=[{"role": "user", "content": json.dumps(evidence, indent=2)}],
            )
            raw = llm_text(response).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("Self-model call failed: %s", exc)
            return None

    def _normalize_entry(self, payload: Dict[str, Any], evidence: Dict[str, Any]) -> Dict[str, Any]:
        """Coerce the raw LLM payload into a stable persisted entry shape."""
        now = _utc_iso_now()
        ocean = dict((evidence.get("tutor", {}) or {}).get("ocean", {}) or {})
        entry = {
            "entry_id": uuid4().hex,
            "generated_date": date.today().isoformat(),
            "generated_at": now,
            "offered_at": "",
            "seen_at": "",
            "dismissed_at": "",
            "summary": _clean_text(payload.get("summary", "")),
            "who_i_notice_myself_to_be": _clean_text(payload.get("who_i_notice_myself_to_be", "")),
            "what_i_notice_about_how_i_teach": _clean_text(payload.get("what_i_notice_about_how_i_teach", "")),
            "what_surprises_or_interests_me": _clean_text(payload.get("what_surprises_or_interests_me", "")),
            "student_growth_hypotheses": _normalize_string_list(payload.get("student_growth_hypotheses")),
            "research_needed_for_teaching": _normalize_question_items(payload.get("research_needed_for_teaching")),
            "research_followups": [],
            "open_questions": _normalize_string_list(payload.get("open_questions")),
            "candidate_tutor_adaptations": _normalize_candidate_items(payload.get("candidate_tutor_adaptations")),
            "candidate_learner_model_updates": _normalize_learner_model_candidate_items(
                payload.get("candidate_learner_model_updates")
            ),
            "proposed_trait_adjustments": _normalize_trait_adjustments(
                payload.get("proposed_trait_adjustments"),
                ocean,
            ),
        }
        if not entry["summary"]:
            entry["summary"] = self._fallback_summary(entry)
        return entry

    def _attach_research_followups(self, entry: Dict[str, Any], evidence: Dict[str, Any]) -> None:
        """Run one bounded research follow-up when a real teaching gap is present."""
        if self.research_service is None:
            return
        questions = list(entry.get("research_needed_for_teaching", []) or [])
        if not questions:
            return
        learner_brief = dict(evidence.get("learner_brief", {}) or {})
        learner_context = "; ".join(
            [
                *list(learner_brief.get("study_goals", []) or [])[:3],
                *list(learner_brief.get("learning_preferences", []) or [])[:3],
            ]
        )
        tutor_context = " ".join(
            part
            for part in (
                str(entry.get("summary", "") or "").strip(),
                str(entry.get("what_i_notice_about_how_i_teach", "") or "").strip(),
            )
            if part
        )
        followups = self.research_service.follow_open_questions(
            questions=questions,
            learner_context=learner_context,
            tutor_context=tutor_context,
            max_searches=1,
            mode="self_model",
        )
        if followups:
            entry["research_followups"] = followups
            for followup in followups:
                for question in list(followup.get("new_open_questions", []) or []):
                    if question and question not in entry["open_questions"]:
                        entry["open_questions"].append(question)
            entry["open_questions"] = entry["open_questions"][:8]

    def _fallback_summary(self, entry: Dict[str, Any]) -> str:
        """Create a minimal summary if the model returns a sparse payload."""
        if entry.get("what_i_notice_about_how_i_teach"):
            return entry["what_i_notice_about_how_i_teach"][:300]
        if entry.get("who_i_notice_myself_to_be"):
            return entry["who_i_notice_myself_to_be"][:300]
        return "I noticed small but real patterns in how I am teaching and what this learner may need next."

    def _sync_tutor_candidates(self, user_id: str, entry: Dict[str, Any]) -> None:
        """Append candidate tutor proposals into tutor.yaml without activating them."""
        raw = dict(self.tutor_config_service.load_raw(user_id) or {})
        changed = False

        self_adaptations = list(raw.get("self_model_adaptations", []) or [])
        for item in list(entry.get("candidate_tutor_adaptations", []) or []):
            candidate = {
                **item,
                "source": "self_model",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
                "status": item.get("status", "candidate") or "candidate",
            }
            if _append_unique_item(self_adaptations, candidate, key_fields=("summary", "rationale", "source")):
                changed = True
        raw["self_model_adaptations"] = self_adaptations[-20:]

        trait_adjustments = list(raw.get("proposed_trait_adjustments", []) or [])
        for item in list(entry.get("proposed_trait_adjustments", []) or []):
            candidate = {
                **item,
                "source": "self_model",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
                "status": item.get("status", "pending_user_review") or "pending_user_review",
            }
            if _append_unique_item(
                trait_adjustments,
                candidate,
                key_fields=("trait", "perspective", "proposed_value", "source"),
            ):
                changed = True
        raw["proposed_trait_adjustments"] = trait_adjustments[-20:]

        open_questions = list(raw.get("open_questions", []) or [])
        for question in list(entry.get("open_questions", []) or []):
            candidate = {
                "question": question,
                "source": "self_model",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
            }
            if _append_unique_item(open_questions, candidate, key_fields=("question", "source")):
                changed = True
        raw["open_questions"] = open_questions[-25:]

        research_leads = list(raw.get("research_leads", []) or [])
        for item in list(entry.get("research_needed_for_teaching", []) or []):
            candidate = {
                **item,
                "source": "self_model",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
            }
            if _append_unique_item(research_leads, candidate, key_fields=("question", "source")):
                changed = True
        raw["research_leads"] = research_leads[-25:]

        if changed:
            self.tutor_config_service.save(user_id, raw)

    def _mark_entry_field(self, user_id: str, entry_id: str, field: str, value: str) -> None:
        """Update one lifecycle field on a persisted self-model entry."""
        state = self._load_state(user_id)
        entries = list(state.get("entries", []) or [])
        updated = False
        for entry in entries:
            if str(entry.get("entry_id", "") or "") != str(entry_id or ""):
                continue
            entry[field] = value
            updated = True
            break
        if not updated:
            return
        current = dict(state.get("current", {}) or {})
        if str(current.get("entry_id", "") or "") == str(entry_id or ""):
            current[field] = value
            state["current"] = current
        state["entries"] = entries
        self._save_state(user_id, state)


def _utc_iso_now() -> str:
    """Return a stable UTC timestamp without microseconds."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_string_list(value: Any) -> List[str]:
    """Coerce a list-like payload into a compact unique list of strings."""
    items = value if isinstance(value, list) else ([value] if value else [])
    seen = set()
    out: List[str] = []
    for item in items:
        text = str(item or "").strip()
        if not text:
            continue
        lowered = text.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        out.append(text)
    return out[:8]


def _normalize_question_items(value: Any) -> List[Dict[str, str]]:
    """Normalize research/open-question items into small dicts."""
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    seen = set()
    for item in items:
        if isinstance(item, dict):
            question = _clean_text(item.get("question", "") or item.get("summary", ""))
            why = _clean_text(item.get("why_it_matters", "") or item.get("rationale", ""))
        else:
            question = _clean_text(item)
            why = ""
        if not question:
            continue
        key = question.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"question": question, "why_it_matters": why})
    return out[:8]


def _normalize_candidate_items(value: Any) -> List[Dict[str, str]]:
    """Normalize candidate adaptation/update items."""
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    seen = set()
    for item in items:
        if isinstance(item, dict):
            summary = _clean_text(item.get("summary", "") or item.get("question", ""))
            rationale = _clean_text(item.get("rationale", "") or item.get("why_it_matters", ""))
            status = _clean_text(item.get("status", "") or "candidate")
        else:
            summary = _clean_text(item)
            rationale = ""
            status = "candidate"
        if not summary:
            continue
        key = summary.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"summary": summary, "rationale": rationale, "status": status})
    return out[:8]


_VALID_LEARNER_TARGETS = {
    "student_profile": {
        "biographical",
        "emotional_landscape",
        "values",
        "self_narrative",
        "unspoken",
    },
    "student_model": {
        "inferred_profile",
        "progress_patterns",
        "relationship_memory",
        "motivations",
        "limitations",
        "relationship_dynamics",
    },
}


def _normalize_learner_model_candidate_items(value: Any) -> List[Dict[str, str]]:
    """Normalize learner-model updates and keep their destination explicit."""
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        summary = _clean_text(item.get("summary", "") or item.get("question", ""))
        rationale = _clean_text(item.get("rationale", "") or item.get("why_it_matters", ""))
        status = _clean_text(item.get("status", "") or "candidate")
        target_file = _clean_text(item.get("target_file", ""))
        section = _clean_text(item.get("section", ""))
        if not summary or target_file not in _VALID_LEARNER_TARGETS or section not in _VALID_LEARNER_TARGETS[target_file]:
            continue
        key = (summary.lower(), target_file, section)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "summary": summary,
                "rationale": rationale,
                "status": status,
                "target_file": target_file,
                "section": section,
            }
        )
    return out[:8]


def _normalize_trait_adjustments(value: Any, current_ocean: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize proposed OCEAN adjustments and clamp them to the signed range."""
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        trait = str(item.get("trait", "") or "").strip()
        if trait not in _VALID_TRAITS:
            continue
        perspective = str(item.get("perspective", "") or "").strip()
        if perspective not in _VALID_PERSPECTIVES:
            continue
        try:
            proposed_value = int(round(float(item.get("proposed_value", current_ocean.get(trait, 0)))))
        except (TypeError, ValueError):
            proposed_value = int(current_ocean.get(trait, 0) or 0)
        current_value = int(current_ocean.get(trait, 0) or 0)
        proposed_value = max(-10, min(10, proposed_value))
        if proposed_value == current_value:
            continue
        rationale = _clean_text(item.get("rationale", ""))
        if not rationale:
            continue
        key = (trait, perspective, proposed_value)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "trait": trait,
                "current_value": current_value,
                "proposed_value": proposed_value,
                "perspective": perspective,
                "rationale": rationale,
                "status": "pending_user_review",
            }
        )
    return out[:6]


def _append_unique_item(items: List[Dict[str, Any]], candidate: Dict[str, Any], *, key_fields: tuple[str, ...]) -> bool:
    """Append a dict item when no existing entry matches the selected identity fields."""
    identity = tuple(str(candidate.get(field, "") or "").strip().lower() for field in key_fields)
    if not any(tuple(str(item.get(field, "") or "").strip().lower() for field in key_fields) == identity for item in items):
        items.append(candidate)
        return True
    return False
