"""Lightweight onboarding workflow for the first live Sofico slice.

This is intentionally narrow. It asks only the minimum structured questions
needed to populate the existing student model for a new learner.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from .student_model import StudentModel, StudentModelStore, utc_now_iso


@dataclass
class OnboardingSession:
    """In-memory draft state for one learner onboarding run."""

    step_index: int = 0
    draft: Dict[str, Any] = field(default_factory=dict)


class SoficoOnboardingFlow:
    """Guide a new learner through a short structured onboarding workflow."""

    def __init__(self, student_model_store: Optional[StudentModelStore] = None):
        self.student_model_store = student_model_store or StudentModelStore()
        self.active_sessions: Dict[str, OnboardingSession] = {}

    def is_active(self, user_id: str) -> bool:
        """Return True when the learner is mid-onboarding."""
        return user_id in self.active_sessions

    def needs_onboarding(self, model: StudentModel) -> bool:
        """Return True when the learner model lacks the first working slice essentials."""
        name = (model.identity or {}).get("learner_name", "").strip()
        goals = (model.goals_and_constraints or {}).get("study_goals", []) or []
        subjects = (model.goals_and_constraints or {}).get("preferred_subjects", []) or []
        preferences = (model.stated_preferences_about_self or {}).get("learning_preferences", []) or []
        return not (name and (goals or subjects) and preferences)

    def start(self, user_id: str) -> str:
        """Start onboarding and return the first prompt."""
        self.active_sessions[user_id] = OnboardingSession()
        return (
            "I’m Sofico. Before we start, I want a quick setup so I can teach you coherently over time, not like a goldfish with a laptop.\n\n"
            + self._prompt_for_step(0, {})
        )

    def handle(self, user_id: str, message: str) -> Dict[str, Any]:
        """Consume one learner answer and return the next onboarding state."""
        session = self.active_sessions.setdefault(user_id, OnboardingSession())
        cleaned = message.strip()
        normalized = cleaned.lower()

        if normalized in {"restart", "start over"}:
            self.active_sessions[user_id] = OnboardingSession()
            return {
                "completed": False,
                "reply": "Okay. We’ll restart the setup.\n\n" + self._prompt_for_step(0, {}),
            }

        if normalized in {"cancel", "stop"}:
            self.active_sessions.pop(user_id, None)
            return {
                "completed": False,
                "reply": "Okay. I stopped setup. When you’re ready, say hi and I’ll start again.",
            }

        if session.step_index == 0:
            session.draft["learner_name"] = cleaned
            session.draft["preferred_form_of_address"] = cleaned
        elif session.step_index == 1:
            session.draft["study_goal"] = cleaned
            session.draft["preferred_subject"] = cleaned
        elif session.step_index == 2:
            session.draft["topic_proficiency"] = cleaned
        elif session.step_index == 3:
            session.draft["learning_preference"] = cleaned
            model = self._persist(user_id, session.draft)
            self.active_sessions.pop(user_id, None)
            return {
                "completed": True,
                "reply": (
                    f"Good. I’ve saved your setup, {model.identity.get('preferred_form_of_address') or model.identity.get('learner_name') or 'there'}.\n\n"
                    "Now upload a file or paste text, and I’ll turn it into notes and study questions."
                ),
                "student_model": model,
            }

        session.step_index += 1
        return {
            "completed": False,
            "reply": self._prompt_for_step(session.step_index, session.draft),
        }

    def _persist(self, user_id: str, draft: Dict[str, Any]) -> StudentModel:
        """Write the onboarding answers into the existing student model."""
        model = self.student_model_store.load(user_id)
        subject = draft.get("preferred_subject", "").strip()

        model.identity["learner_name"] = draft.get("learner_name", "").strip()
        model.identity["preferred_form_of_address"] = draft.get("preferred_form_of_address", "").strip()

        if subject:
            topic_proficiency = dict(model.identity.get("topic_proficiency", {}) or {})
            topic_proficiency[subject] = draft.get("topic_proficiency", "").strip()
            model.identity["topic_proficiency"] = topic_proficiency

        goals = model.goals_and_constraints
        study_goal = draft.get("study_goal", "").strip()
        if study_goal:
            goals["study_goals"] = [study_goal]
            goals["current_priorities"] = [study_goal]
        if subject:
            goals["preferred_subjects"] = [subject]

        preferences = model.stated_preferences_about_self
        learning_preference = draft.get("learning_preference", "").strip()
        if learning_preference:
            preferences["direct_statements"] = [learning_preference]
            preferences["learning_preferences"] = [learning_preference]

        model.metadata["onboarding_completed_at"] = utc_now_iso()
        self.student_model_store.save(user_id, model)
        return self.student_model_store.load(user_id)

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
        return (
            "That helps. How should I teach you? You can answer in your own words, or say things like "
            "`examples first`, `big picture first`, `step by step`, `direct feedback`, or `concise`."
        )
