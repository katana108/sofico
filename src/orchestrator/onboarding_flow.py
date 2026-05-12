"""Lightweight onboarding workflow for the first live Sofico slice.

This is intentionally narrow. It asks only the minimum structured questions
needed to populate the existing student model for a new learner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Dict, Optional

import yaml

from .student_model import StudentModel, StudentModelStore, utc_now_iso
from .student_profile import StudentProfile, StudentProfileStore


ONBOARDING_FLOW_VERSION = "sofico-v2-essential-ocean-2026-05-12"
OCEAN_SKIP_WORDS = {
    "skip",
    "default",
    "neutral",
    "keep it neutral",
    "leave it neutral",
    "no",
    "no thanks",
    "not now",
}


@dataclass
class OnboardingSession:
    """In-progress onboarding state for one learner."""

    step_index: int = 0
    draft: Dict[str, Any] = field(default_factory=dict)
    flow_version: str = ONBOARDING_FLOW_VERSION


class SoficoOnboardingFlow:
    """Guide a new learner through a short structured onboarding workflow."""

    def __init__(
        self,
        student_model_store: Optional[StudentModelStore] = None,
        student_profile_store: Optional[StudentProfileStore] = None,
        tutor_config_service: Optional[Any] = None,
    ):
        self.student_model_store = student_model_store or StudentModelStore()
        self.student_profile_store = student_profile_store or StudentProfileStore()
        self.tutor_config_service = tutor_config_service
        self._sessions: Dict[str, OnboardingSession] = {}

    # ── session persistence ──────────────────────────────────────────────────

    def _session_path(self, user_id: str) -> Path:
        return self.student_model_store.get_path(user_id).parent / "onboarding_state.yaml"

    def _load_session(self, user_id: str) -> Optional[OnboardingSession]:
        """Load a persisted mid-onboarding session from disk if one exists."""
        path = self._session_path(user_id)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            if "step_index" not in data or "draft" not in data:
                return None
            if data.get("flow_version") != ONBOARDING_FLOW_VERSION:
                path.unlink(missing_ok=True)
                return None
            return OnboardingSession(
                step_index=int(data.get("step_index", 0)),
                draft=dict(data.get("draft", {})),
                flow_version=ONBOARDING_FLOW_VERSION,
            )
        except Exception:
            return None

    def _save_session(self, user_id: str, session: OnboardingSession) -> None:
        path = self._session_path(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            yaml.dump(
                {
                    "flow_version": ONBOARDING_FLOW_VERSION,
                    "step_index": session.step_index,
                    "draft": session.draft,
                },
                fh,
            )

    def _clear_session(self, user_id: str) -> None:
        self._sessions.pop(user_id, None)
        path = self._session_path(user_id)
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

    # ── public interface ─────────────────────────────────────────────────────

    def clear(self, user_id: str) -> None:
        """Clear any in-progress onboarding state for a learner."""
        self._clear_session(user_id)

    def is_active(self, user_id: str) -> bool:
        """Return True when the learner is mid-onboarding (memory or disk)."""
        if user_id in self._sessions:
            return True
        session = self._load_session(user_id)
        if session is not None:
            self._sessions[user_id] = session
            return True
        return False

    def needs_onboarding(
        self,
        model: StudentModel,
        profile: Optional[StudentProfile] = None,
    ) -> bool:
        """Return True when the learner model lacks the first working slice essentials."""
        profile = profile or self.student_profile_store.load(
            (getattr(model, "metadata", {}) or {}).get("user_id", "")
        )
        metadata = model.metadata or {}
        if metadata.get("requires_v2_onboarding"):
            return True

        identity = getattr(profile, "identity", {}) or {}
        name = (identity.get("learner_name") or identity.get("preferred_form_of_address") or "").strip()
        goals = (model.goals_and_constraints or {}).get("study_goals", []) or []
        subjects = (model.goals_and_constraints or {}).get("preferred_subjects", []) or []
        preferences = (model.stated_preferences_about_self or {}).get("learning_preferences", []) or []
        essentials_present = bool(name and (goals or subjects) and preferences)
        if essentials_present:
            return False
        return True

    def start(self, user_id: str) -> str:
        """Start onboarding and return the first prompt."""
        model = self.student_model_store.load(user_id)
        profile = self.student_profile_store.load(user_id)
        if not self.needs_onboarding(model, profile):
            self._clear_session(user_id)
            name = (
                (profile.identity or {}).get("preferred_form_of_address")
                or (profile.identity or {}).get("learner_name")
                or "there"
            )
            return f"Welcome back, {name}. I already have your learner profile loaded."

        session = OnboardingSession()
        self._sessions[user_id] = session
        self._save_session(user_id, session)
        return (
            "I'm Sofico. Before we start, I want a quick setup so I can teach you coherently over time, not like a goldfish with a laptop.\n\n"
            + self._prompt_for_step(0, {})
        )

    def handle(self, user_id: str, message: str) -> Dict[str, Any]:
        """Consume one learner answer and return the next onboarding state."""
        if user_id not in self._sessions:
            session = self._load_session(user_id)
            if session is None:
                session = OnboardingSession()
            self._sessions[user_id] = session

        session = self._sessions[user_id]
        cleaned = message.strip()
        normalized = cleaned.lower()

        if normalized in {"restart", "start over"}:
            new_session = OnboardingSession()
            self._sessions[user_id] = new_session
            self._save_session(user_id, new_session)
            return {
                "completed": False,
                "reply": "Okay. We'll restart the setup.\n\n" + self._prompt_for_step(0, {}),
            }

        if normalized in {"cancel", "stop"}:
            self._clear_session(user_id)
            return {
                "completed": False,
                "reply": "Okay. I stopped setup. When you're ready, say hi and I'll start again.",
            }

        validation_error = self._validation_error(session.step_index, cleaned)
        if validation_error:
            return {
                "completed": False,
                "reply": validation_error + "\n\n" + self._prompt_for_step(session.step_index, session.draft),
            }

        if session.step_index == 0:
            name = self._extract_name(cleaned)
            session.draft["learner_name"] = name
            session.draft["preferred_form_of_address"] = name
        elif session.step_index == 1:
            session.draft["study_goal"] = cleaned
            session.draft["preferred_subject"] = cleaned
        elif session.step_index == 2:
            session.draft["topic_proficiency"] = cleaned
        elif session.step_index == 3:
            session.draft["learning_preference"] = cleaned
        elif session.step_index == 4:
            ocean, ocean_source = self._parse_ocean_answer(cleaned)
            session.draft["ocean"] = ocean
            session.draft["ocean_source"] = ocean_source
            model = self._persist(user_id, session.draft)
            self._clear_session(user_id)
            identity = self.student_profile_store.load(user_id).identity
            return {
                "completed": True,
                "reply": (
                    f"Good. I've saved your setup, {identity.get('preferred_form_of_address') or identity.get('learner_name') or 'there'}.\n\n"
                    "Now upload a file or paste text, and I'll turn it into notes and study questions."
                ),
                "student_model": model,
            }

        session.step_index += 1
        self._save_session(user_id, session)
        return {
            "completed": False,
            "reply": self._prompt_for_step(session.step_index, session.draft),
        }

    def _persist(self, user_id: str, draft: Dict[str, Any]) -> StudentModel:
        """Write the onboarding answers into the existing student model."""
        model = self.student_model_store.load(user_id)
        profile = self.student_profile_store.load(user_id)
        subject = draft.get("preferred_subject", "").strip()
        proficiency = draft.get("topic_proficiency", "").strip()
        learning_preference = draft.get("learning_preference", "").strip()
        learner_name = draft.get("learner_name", "").strip()
        preferred_name = draft.get("preferred_form_of_address", "").strip()

        profile.identity["learner_name"] = learner_name
        profile.identity["preferred_form_of_address"] = preferred_name or learner_name
        profile.identity.setdefault("user_id", user_id)
        profile.identity.setdefault("learner_folder", self.student_model_store.get_learner_folder(user_id))

        if subject and proficiency:
            topic_proficiency = dict(profile.identity.get("topic_proficiency", {}) or {})
            topic_proficiency[subject] = proficiency
            profile.identity["topic_proficiency"] = topic_proficiency

        goals = model.goals_and_constraints
        study_goal = draft.get("study_goal", "").strip()
        if study_goal:
            goals["study_goals"] = [study_goal]
            goals["current_priorities"] = [study_goal]
        if subject:
            goals["preferred_subjects"] = [subject]

        preferences = model.stated_preferences_about_self
        if learning_preference:
            preferences["direct_statements"] = [learning_preference]
            preferences["learning_preferences"] = [learning_preference]

        if subject:
            interests = dict(profile.interests or {})
            known_subjects = list(interests.get("subjects", []) or [])
            if subject not in known_subjects:
                known_subjects.append(subject)
            interests["subjects"] = known_subjects
            profile.interests = interests

        completed_at = utc_now_iso()
        model.metadata["onboarding_completed_at"] = completed_at
        model.metadata["requires_v2_onboarding"] = False
        model.metadata["legacy_profile_needs_review"] = False
        self.student_model_store.save(user_id, model)
        profile.metadata["onboarding_completed_at"] = completed_at
        self._sync_profile_name(user_id, profile, completed_at)
        if self.tutor_config_service is not None:
            default_ocean = self._default_ocean()
            teaching_style = (
                f"Teach {profile.identity.get('preferred_form_of_address') or profile.identity.get('learner_name') or 'the learner'} "
                f"with this preference in mind: {learning_preference}."
                if learning_preference
                else "Teach clearly, directly, and adapt to the learner's pace."
            )
            ocean = self._normalize_ocean(draft.get("ocean"))
            ocean_source = str(draft.get("ocean_source", "") or "default").strip().lower() or "default"
            self.tutor_config_service.save(
                user_id,
                {
                    "name": "Sofico",
                    "persona": "",
                    "voice_preset": "",
                    "teaching_style": teaching_style,
                    "learner_requested_style": learning_preference,
                    "ocean": ocean or default_ocean,
                    "ocean_source": ocean_source,
                    "customized_at": completed_at,
                    "source": "structured_onboarding",
                },
            )
        return self.student_model_store.load(user_id)

    def _sync_profile_name(self, user_id: str, profile: StudentProfile, completed_at: str) -> None:
        """Keep compatibility readers from using a stale learner name."""
        name = (
            (profile.identity or {}).get("preferred_form_of_address")
            or (profile.identity or {}).get("learner_name")
            or ""
        ).strip()
        if not name:
            return

        try:
            metadata = dict(profile.metadata or {})
            metadata["learner_name"] = name
            metadata["last_updated"] = completed_at
            metadata["v2_onboarding_synced_at"] = completed_at
            profile.metadata = metadata
            self.student_profile_store.save(user_id, profile)
        except Exception:
            return

    def _prompt_for_step(self, step_index: int, draft: Dict[str, Any]) -> str:
        """Return the prompt for one onboarding step."""
        if step_index == 0:
            return "What should I call you?"
        if step_index == 1:
            name = draft.get("preferred_form_of_address") or draft.get("learner_name") or "you"
            return f"Good to meet you, {name}. What do you want to study right now? You can answer with the subject or the goal."
        if step_index == 2:
            subject = draft.get("preferred_subject", "that subject")
            return f"Good. Where would you place yourself in {subject} right now? Beginner, intermediate, advanced, or your own words."
        if step_index == 3:
            return (
                "That helps. How should I teach you? You can answer in your own words, or say things like "
                "`examples first`, `big picture first`, `step by step`, `direct feedback`, or `concise`."
            )
        return (
            "Optional: do you want to tune my tutor personality with five OCEAN traits on a signed -10..10 scale? "
            "Positive numbers lean toward the named trait; negative numbers lean toward the opposite pole.\n\n"
            "- openness: + exploratory, - conservative\n"
            "- conscientiousness: + structured, - improvisational\n"
            "- extraversion: + outward, - quiet\n"
            "- agreeableness: + warm/cooperative, - harder-edged/challenging\n"
            "- emotional_stability: + steady, - volatile\n\n"
            "You can say `skip` to keep me neutral, or answer like "
            "`openness 6, conscientiousness -2, extraversion -2, agreeableness 7, emotional_stability 5`."
        )

    def _validation_error(self, step_index: int, message: str) -> str:
        """Reject obvious non-answers so onboarding cannot corrupt the student model."""
        text = message.strip()
        lowered = text.lower()
        if not text:
            return "I need an answer before I can save this part."

        if lowered in {"hi", "hello", "hey", "yo", "hiya", "good morning", "good afternoon", "good evening"}:
            return "That was a greeting, not setup information."

        if step_index == 0:
            if self._looks_like_question(text):
                return "I do not have a reliable name answer from that."
            extracted = self._extract_name(text)
            if len(extracted) < 2:
                return "That name is too short for me to save confidently."
            if len(extracted.split()) > 4 or len(extracted) > 80:
                return "That looks too long to be a name."
            if any(word in lowered.split() for word in {"study", "learn", "explain", "quiz", "plan"}):
                return "That sounds like a learning request, not your name."
            return ""

        if step_index in {1, 2, 3, 4} and self._looks_like_question(text):
            return "That sounds like a question rather than an answer to this setup step."

        if step_index == 4:
            ocean, _ocean_source = self._parse_ocean_answer(text)
            if ocean is None:
                return (
                    "For this optional step, either say `skip` to keep me neutral, "
                    "or give one or more signed trait values like `openness 6, agreeableness 7`."
                )

        return ""

    def _looks_like_question(self, message: str) -> bool:
        """Return True for obvious questions that should not be saved as setup fields."""
        lowered = message.strip().lower()
        if "?" in lowered:
            return True
        question_starters = (
            "what ",
            "who ",
            "why ",
            "how ",
            "when ",
            "where ",
            "can you ",
            "could you ",
            "do you ",
            "are you ",
            "is this ",
            "what is ",
            "what's ",
        )
        return lowered.startswith(question_starters)

    def _extract_name(self, message: str) -> str:
        """Extract a likely preferred name from common name-answer forms."""
        text = message.strip()
        patterns = [
            r"^(?:my name is|i am|i'm|call me|you can call me)\s+(.+)$",
            r"^(.+?)\s+(?:is fine|works|please)$",
        ]
        for pattern in patterns:
            match = re.match(pattern, text, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip(" .,!?:;\"'")
        return text.strip(" .,!?:;\"'")

    def _default_ocean(self) -> Dict[str, int]:
        """Return the neutral tutor OCEAN defaults for official Sofico Tutor."""
        if self.tutor_config_service is not None and hasattr(self.tutor_config_service, "default_ocean"):
            return dict(self.tutor_config_service.default_ocean())
        return {
            "openness": 0,
            "conscientiousness": 0,
            "extraversion": 0,
            "agreeableness": 0,
            "emotional_stability": 0,
        }

    def _normalize_ocean(self, raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, int]]:
        """Coerce onboarding OCEAN values into the signed -10..10 scale."""
        if raw is None:
            return None
        values = dict(self._default_ocean())
        values.update(dict(raw or {}))
        normalized: Dict[str, int] = {}
        for key, fallback in values.items():
            try:
                value = int(round(float(values.get(key, fallback))))
            except (TypeError, ValueError):
                value = int(fallback)
            normalized[key] = max(-10, min(10, value))
        return normalized

    def _parse_ocean_answer(self, message: str) -> tuple[Optional[Dict[str, int]], str]:
        """Parse optional OCEAN tuning from a compact learner answer."""
        lowered = " ".join(message.strip().lower().split())
        if lowered in OCEAN_SKIP_WORDS:
            return dict(self._default_ocean()), "default"

        aliases = {
            "openness": ("openness", "open"),
            "conscientiousness": ("conscientiousness", "conscientious"),
            "extraversion": ("extraversion", "extroversion", "extraverted", "introverted", "introversion"),
            "agreeableness": ("agreeableness", "agreeable"),
            "emotional_stability": ("emotional_stability", "emotional stability", "stability", "neuroticism"),
        }
        found: Dict[str, int] = {}
        for trait, names in aliases.items():
            for name in names:
                pattern = rf"{re.escape(name)}\s*(?:=|:|to|at)?\s*(-?\d{{1,2}})"
                match = re.search(pattern, lowered)
                if not match:
                    continue
                try:
                    found[trait] = max(-10, min(10, int(match.group(1))))
                except ValueError:
                    continue
                break

        if not found:
            return None, "default"

        values = dict(self._default_ocean())
        values.update(found)
        return values, "explicit"
