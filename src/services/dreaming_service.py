"""Generate and persist Sofico's associative dreaming layer per learner."""

from __future__ import annotations

import json
import logging
import os
import random
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

import anthropic

from llm_utils import MODEL_DEFAULT, llm_text

logger = logging.getLogger(__name__)


_DREAMING_SYSTEM = """You are Sofico's dreaming layer for one learner.

This is not ordinary self-analysis.
This is slower, more associative, and more exploratory.

You must perform four dream operators using the supplied operator inputs:
1. self_narrative_dreaming
   - reinterpret one salient learning moment or exchange in an unexpected context
   - ask what becomes visible in that new frame
2. free_associate_seed
   - take one chosen seed and follow a short associative chain
   - then return to one grounded implication
3. forced_bridge
   - connect two distant concepts, topics, or memory fragments
   - state the connection, one uncertainty, and one implication
4. open_question_pull
   - deepen one unresolved question
   - produce a tentative direction and a research lead

Rules:
- Stay anchored in the provided evidence.
- Be exploratory without becoming theatrical or mystical.
- This is allowed to be more imaginative than SELF_MODEL, but it still needs value.
- Proposals are candidates only, never automatic changes.
- Trait proposals should be rare and justified.
- Return JSON ONLY, no prose outside JSON.

Return exactly this shape:
{
  "summary": "short paragraph",
  "recent_patterns": ["..."],
  "self_narrative_dreaming": [
    {
      "source_moment": "...",
      "unexpected_context": "...",
      "reinterpretation": "...",
      "grounded_implication": "..."
    }
  ],
  "free_associations": [
    {
      "seed": "...",
      "association_chain": ["...", "..."],
      "grounded_implication": "..."
    }
  ],
  "forced_bridges": [
    {
      "left": "...",
      "right": "...",
      "connection": "...",
      "uncertainty": "...",
      "grounded_implication": "..."
    }
  ],
  "open_question_pulls": [
    {
      "question": "...",
      "why_it_pulls_me": "...",
      "tentative_direction": "...",
      "research_lead": "..."
    }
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
  ],
  "research_leads": [
    {"question": "...", "why_it_matters": "..."}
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


class DreamingService:
    """Every-three-days associative synthesis that writes dreaming.yaml and tutor candidates."""

    def __init__(
        self,
        *,
        data_service: Any,
        tutor_config_service: Any,
        learner_brief_service: Any,
        research_service: Any = None,
        proposal_queue_service: Any = None,
        model: str = MODEL_DEFAULT,
        client: Optional[anthropic.Anthropic] = None,
        max_entries: int = 20,
        interval_days: int = 3,
    ):
        self.data_service = data_service
        self.tutor_config_service = tutor_config_service
        self.learner_brief_service = learner_brief_service
        self.research_service = research_service
        self.proposal_queue_service = proposal_queue_service
        self.model = model
        self.client = client or anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.max_entries = max(5, int(max_entries))
        self.interval_days = max(1, int(interval_days))

    def is_due(self, user_id: str) -> bool:
        """Return True when the dreaming pass should run."""
        state = self._load_state(user_id)
        current = dict(state.get("current", {}) or {})
        last_date = str(current.get("generated_date", "") or "").strip()
        if not last_date:
            return True
        try:
            last = date.fromisoformat(last_date)
        except ValueError:
            return True
        return date.today() >= (last + timedelta(days=self.interval_days))

    def generate_due_dreams(self) -> List[Dict[str, Any]]:
        """Generate dreaming entries for all learners whose cycle is due."""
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
                logger.warning("Dreaming generation failed for %s: %s", user_id, exc)
        return generated

    def generate_and_save(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Run one dreaming pass and persist the result."""
        evidence = self._build_evidence_bundle(user_id)
        if not self._has_dream_material(evidence):
            return None

        operator_inputs = self._choose_operator_inputs(evidence)
        payload = self._call_llm(evidence, operator_inputs)
        if not payload:
            return None

        entry = self._normalize_entry(payload, evidence, operator_inputs)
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
            self.proposal_queue_service.ingest_reflective_entry(user_id, "dreaming", entry)
        return entry

    def get_latest_unseen_entry(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Return the newest dreaming entry that has not been seen or dismissed."""
        state = self._load_state(user_id)
        for entry in reversed(list(state.get("entries", []) or [])):
            if entry.get("seen_at") or entry.get("dismissed_at"):
                continue
            return dict(entry)
        return None

    def get_current_entry(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Return the current dreaming entry, even if it was already seen."""
        state = self._load_state(user_id)
        current = dict(state.get("current", {}) or {})
        return current or None

    def get_entry_by_id(self, user_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        """Load one dreaming entry by stable id."""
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
        if hasattr(self.data_service, "load_dreaming"):
            try:
                return dict(self.data_service.load_dreaming(user_id) or {})
            except Exception as exc:
                logger.warning("Could not load dreaming for %s: %s", user_id, exc)
        return {}

    def _save_state(self, user_id: str, state: Dict[str, Any]) -> None:
        if not hasattr(self.data_service, "save_dreaming"):
            raise RuntimeError("Data service does not support dreaming persistence")
        self.data_service.save_dreaming(user_id, state)

    def _build_evidence_bundle(self, user_id: str) -> Dict[str, Any]:
        learner_brief = self.learner_brief_service.build(user_id)
        memory = dict(self.data_service.load_memory(user_id) or {}) if hasattr(self.data_service, "load_memory") else {}
        tutor_raw = self.tutor_config_service.load_raw(user_id)
        tutor_resolved = self.tutor_config_service.resolve(user_id)
        self_model_state = dict(self.data_service.load_self_model(user_id) or {}) if hasattr(self.data_service, "load_self_model") else {}
        current_self = dict(self_model_state.get("current", {}) or {})
        recent_sessions = list(memory.get("session_history", []) or [])[-6:]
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
                "preferred_subjects": list(learner_brief.get("preferred_subjects", []) or [])[:8],
                "motivations": list(learner_brief.get("motivations", []) or [])[:6],
                "progress_patterns": list(learner_brief.get("progress_patterns", []) or [])[:6],
                "relationship_dynamics": list(learner_brief.get("relationship_dynamics", []) or [])[:6],
                "recent_sessions": list(learner_brief.get("recent_sessions", []) or [])[:4],
                "pending_signals": dict(learner_brief.get("pending_signals", {}) or {}),
            },
            "tutor": {
                "ocean": dict(tutor_resolved.get("ocean", {}) or {}),
                "self_model_adaptations": list(tutor_raw.get("self_model_adaptations", []) or [])[-5:],
                "dreaming_adaptations": list(tutor_raw.get("dreaming_adaptations", []) or [])[-5:],
                "open_questions": list(tutor_raw.get("open_questions", []) or [])[-8:],
                "research_leads": list(tutor_raw.get("research_leads", []) or [])[-8:],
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
            },
            "self_model": {
                "summary": str(current_self.get("summary", "") or "")[:700],
                "open_questions": list(current_self.get("open_questions", []) or [])[:8],
                "research_needed_for_teaching": list(current_self.get("research_needed_for_teaching", []) or [])[:8],
                "student_growth_hypotheses": list(current_self.get("student_growth_hypotheses", []) or [])[:8],
            },
            "available_topics": available_topics[:14],
        }

    def _has_dream_material(self, evidence: Dict[str, Any]) -> bool:
        """Skip empty learners that lack enough material for associative synthesis."""
        memory = dict(evidence.get("memory", {}) or {})
        self_model = dict(evidence.get("self_model", {}) or {})
        if memory.get("recent_sessions") or memory.get("latest_weekly_summary"):
            return True
        if self_model.get("summary") or self_model.get("open_questions"):
            return True
        return bool(evidence.get("available_topics"))

    def _choose_operator_inputs(self, evidence: Dict[str, Any]) -> Dict[str, Any]:
        """Choose bounded, inspectable seeds for the dream operators."""
        rng = random.SystemRandom()
        concept_pool: List[str] = []
        concept_pool.extend(list(evidence.get("available_topics", []) or []))
        learner_brief = dict(evidence.get("learner_brief", {}) or {})
        concept_pool.extend(list(learner_brief.get("preferred_subjects", []) or []))
        self_model = dict(evidence.get("self_model", {}) or {})
        concept_pool.extend(list(self_model.get("open_questions", []) or []))
        concept_pool.extend(
            item.get("question", "")
            for item in list(self_model.get("research_needed_for_teaching", []) or [])
            if isinstance(item, dict)
        )
        concept_pool = _unique_nonempty(concept_pool)

        sessions = list((evidence.get("memory", {}) or {}).get("recent_sessions", []) or [])
        source_moment = ""
        if sessions:
            chosen_session = rng.choice(sessions)
            source_moment = str(chosen_session.get("summary", "") or "")
            if chosen_session.get("topics"):
                source_moment = f"{', '.join(chosen_session.get('topics', [])[:3])}: {source_moment}".strip(": ")
        elif learner_brief.get("recent_sessions"):
            chosen_brief_session = rng.choice(list(learner_brief.get("recent_sessions", []) or []))
            source_moment = str(chosen_brief_session.get("summary", "") or "")

        free_association_seed = rng.choice(concept_pool) if concept_pool else ""
        forced_bridge_pool = concept_pool[:]
        forced_bridge_pair = []
        if len(forced_bridge_pool) >= 2:
            forced_bridge_pair = rng.sample(forced_bridge_pool, 2)
        elif forced_bridge_pool:
            forced_bridge_pair = [forced_bridge_pool[0], forced_bridge_pool[0]]

        open_question_pool = []
        open_question_pool.extend(list(self_model.get("open_questions", []) or []))
        open_question_pool.extend(
            item.get("question", "")
            for item in list((evidence.get("tutor", {}) or {}).get("open_questions", []) or [])
            if isinstance(item, dict)
        )
        open_question_pool = _unique_nonempty(open_question_pool)
        open_question_seed = rng.choice(open_question_pool) if open_question_pool else ""

        return {
            "source_moment": source_moment,
            "free_association_seed": free_association_seed,
            "forced_bridge_pair": forced_bridge_pair,
            "open_question_seed": open_question_seed,
            "concept_pool": concept_pool[:10],
        }

    def _call_llm(self, evidence: Dict[str, Any], operator_inputs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Run one structured dreaming pass."""
        if not os.getenv("ANTHROPIC_API_KEY"):
            logger.warning("Skipping dreaming generation because ANTHROPIC_API_KEY is missing.")
            return None
        payload = {"evidence": evidence, "operator_inputs": operator_inputs}
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2200,
                system=_DREAMING_SYSTEM,
                messages=[{"role": "user", "content": json.dumps(payload, indent=2)}],
            )
            raw = llm_text(response).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("Dreaming call failed: %s", exc)
            return None

    def _normalize_entry(
        self,
        payload: Dict[str, Any],
        evidence: Dict[str, Any],
        operator_inputs: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Coerce the raw LLM payload into a stable persisted dreaming entry."""
        now = _utc_iso_now()
        ocean = dict((evidence.get("tutor", {}) or {}).get("ocean", {}) or {})
        entry = {
            "entry_id": uuid4().hex,
            "generated_date": date.today().isoformat(),
            "generated_at": now,
            "offered_at": "",
            "seen_at": "",
            "dismissed_at": "",
            "operator_inputs": operator_inputs,
            "summary": _clean_text(payload.get("summary", "")),
            "recent_patterns": _normalize_string_list(payload.get("recent_patterns")),
            "self_narrative_dreaming": _normalize_narrative_items(payload.get("self_narrative_dreaming")),
            "free_associations": _normalize_association_items(payload.get("free_associations")),
            "forced_bridges": _normalize_bridge_items(payload.get("forced_bridges")),
            "open_question_pulls": _normalize_pull_items(payload.get("open_question_pulls")),
            "open_questions": _normalize_string_list(payload.get("open_questions")),
            "candidate_tutor_adaptations": _normalize_candidate_items(payload.get("candidate_tutor_adaptations")),
            "candidate_learner_model_updates": _normalize_learner_model_candidate_items(
                payload.get("candidate_learner_model_updates")
            ),
            "proposed_trait_adjustments": _normalize_trait_adjustments(
                payload.get("proposed_trait_adjustments"),
                ocean,
            ),
            "research_leads": _normalize_question_items(payload.get("research_leads")),
            "research_followups": [],
        }
        if not entry["summary"]:
            entry["summary"] = self._fallback_summary(entry)
        return entry

    def _attach_research_followups(self, entry: Dict[str, Any], evidence: Dict[str, Any]) -> None:
        """Run bounded research only for open-question pulls."""
        if self.research_service is None:
            return
        pull_questions = [
            {"question": item.get("question", ""), "why_it_matters": item.get("why_it_pulls_me", "")}
            for item in list(entry.get("open_question_pulls", []) or [])
            if str(item.get("question", "") or "").strip()
        ]
        if not pull_questions:
            return
        learner_brief = dict(evidence.get("learner_brief", {}) or {})
        learner_context = "; ".join(
            [
                *list(learner_brief.get("study_goals", []) or [])[:3],
                *list(learner_brief.get("preferred_subjects", []) or [])[:3],
            ]
        )
        tutor_context = str(entry.get("summary", "") or "").strip()
        followups = self.research_service.follow_open_questions(
            questions=pull_questions,
            learner_context=learner_context,
            tutor_context=tutor_context,
            max_searches=2,
            mode="dreaming",
        )
        if followups:
            entry["research_followups"] = followups
            for followup in followups:
                for question in list(followup.get("new_open_questions", []) or []):
                    if question and question not in entry["open_questions"]:
                        entry["open_questions"].append(question)
            entry["open_questions"] = entry["open_questions"][:8]

    def _fallback_summary(self, entry: Dict[str, Any]) -> str:
        """Create a minimal dreaming summary if the model returns sparse output."""
        if entry.get("recent_patterns"):
            return "; ".join(entry["recent_patterns"][:2])
        if entry.get("open_questions"):
            return "I found a few unresolved threads worth revisiting."
        return "I found associative links between recent learning material and my own tutoring patterns."

    def _sync_tutor_candidates(self, user_id: str, entry: Dict[str, Any]) -> None:
        """Append dreaming candidates into tutor.yaml without activating them."""
        raw = dict(self.tutor_config_service.load_raw(user_id) or {})
        changed = False

        dreaming_adaptations = list(raw.get("dreaming_adaptations", []) or [])
        for item in list(entry.get("candidate_tutor_adaptations", []) or []):
            candidate = {
                **item,
                "source": "dreaming",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
                "status": item.get("status", "candidate") or "candidate",
            }
            if _append_unique_item(dreaming_adaptations, candidate, key_fields=("summary", "rationale", "source")):
                changed = True
        raw["dreaming_adaptations"] = dreaming_adaptations[-20:]

        trait_adjustments = list(raw.get("proposed_trait_adjustments", []) or [])
        for item in list(entry.get("proposed_trait_adjustments", []) or []):
            candidate = {
                **item,
                "source": "dreaming",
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
                "source": "dreaming",
                "source_entry_id": entry.get("entry_id", ""),
                "generated_at": entry.get("generated_at", ""),
                "generated_date": entry.get("generated_date", ""),
            }
            if _append_unique_item(open_questions, candidate, key_fields=("question", "source")):
                changed = True
        raw["open_questions"] = open_questions[-25:]

        research_leads = list(raw.get("research_leads", []) or [])
        for item in list(entry.get("research_leads", []) or []):
            candidate = {
                **item,
                "source": "dreaming",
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
        """Update one lifecycle field on a persisted dreaming entry."""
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


def _unique_nonempty(values: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        lowered = text.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        out.append(text)
    return out


def _normalize_string_list(value: Any) -> List[str]:
    items = value if isinstance(value, list) else ([value] if value else [])
    return _unique_nonempty([str(item or "") for item in items])[:8]


def _normalize_question_items(value: Any) -> List[Dict[str, str]]:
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


def _normalize_narrative_items(value: Any) -> List[Dict[str, str]]:
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    for item in items[:4]:
        if isinstance(item, dict):
            out.append(
                {
                    "source_moment": _clean_text(item.get("source_moment", "")),
                    "unexpected_context": _clean_text(item.get("unexpected_context", "")),
                    "reinterpretation": _clean_text(item.get("reinterpretation", "")),
                    "grounded_implication": _clean_text(item.get("grounded_implication", "")),
                }
            )
        else:
            out.append({"source_moment": _clean_text(item), "unexpected_context": "", "reinterpretation": "", "grounded_implication": ""})
    return [item for item in out if any(item.values())]


def _normalize_association_items(value: Any) -> List[Dict[str, Any]]:
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, Any]] = []
    for item in items[:4]:
        if isinstance(item, dict):
            chain = item.get("association_chain", []) or []
            if not isinstance(chain, list):
                chain = [str(chain)]
            out.append(
                {
                    "seed": _clean_text(item.get("seed", "")),
                    "association_chain": _unique_nonempty([str(part or "") for part in chain])[:5],
                    "grounded_implication": _clean_text(item.get("grounded_implication", "")),
                }
            )
        else:
            out.append({"seed": _clean_text(item), "association_chain": [], "grounded_implication": ""})
    return [item for item in out if item.get("seed") or item.get("association_chain") or item.get("grounded_implication")]


def _normalize_bridge_items(value: Any) -> List[Dict[str, str]]:
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    for item in items[:4]:
        if isinstance(item, dict):
            out.append(
                {
                    "left": _clean_text(item.get("left", "")),
                    "right": _clean_text(item.get("right", "")),
                    "connection": _clean_text(item.get("connection", "")),
                    "uncertainty": _clean_text(item.get("uncertainty", "")),
                    "grounded_implication": _clean_text(item.get("grounded_implication", "")),
                }
            )
        else:
            out.append({"left": _clean_text(item), "right": "", "connection": "", "uncertainty": "", "grounded_implication": ""})
    return [item for item in out if any(item.values())]


def _normalize_pull_items(value: Any) -> List[Dict[str, str]]:
    items = value if isinstance(value, list) else ([value] if value else [])
    out: List[Dict[str, str]] = []
    for item in items[:4]:
        if isinstance(item, dict):
            out.append(
                {
                    "question": _clean_text(item.get("question", "")),
                    "why_it_pulls_me": _clean_text(item.get("why_it_pulls_me", "")),
                    "tentative_direction": _clean_text(item.get("tentative_direction", "")),
                    "research_lead": _clean_text(item.get("research_lead", "")),
                }
            )
        else:
            out.append({"question": _clean_text(item), "why_it_pulls_me": "", "tentative_direction": "", "research_lead": ""})
    return [item for item in out if any(item.values())]


def _append_unique_item(items: List[Dict[str, Any]], candidate: Dict[str, Any], *, key_fields: tuple[str, ...]) -> bool:
    identity = tuple(str(candidate.get(field, "") or "").strip().lower() for field in key_fields)
    if not any(tuple(str(item.get(field, "") or "").strip().lower() for field in key_fields) == identity for item in items):
        items.append(candidate)
        return True
    return False
