"""Executor for learner-initiated student model updates."""

from __future__ import annotations

import json
import logging

from llm_utils import llm_call
from .base import ExecutionResult

logger = logging.getLogger(__name__)

_UPDATE_PARSE_PROMPT = """
You are a parser for a learner profile update system.

The learner has stated something about themselves that should be saved.
Extract what they want to update and return JSON only.

Updatable fields:
- "learner_name": the learner's actual name (single string in values list)
- "preferred_form_of_address": what the tutor should call them (single string in values list)
- "study_goals": what they want to learn or achieve (list of strings)
- "preferred_subjects": domains or difficulty level they prefer (list of strings)
- "current_priorities": what they're focused on right now (list of strings)
- "learning_preferences": how they like to learn (list of strings)

Rules:
- If the message updates one of the above fields, return: {"field": "<field_name>", "values": ["..."]}
- If values should REPLACE existing ones (user is setting a new goal), set action="replace"
- If values should ADD to existing ones, set action="add"
- Default action is "replace" for goals and identity, "add" for preferences
- learner_name and preferred_form_of_address are ALWAYS action="replace" with one value
- If unsure what was stated, return: {"field": null, "values": []}
- Return JSON only, no prose.

Examples:
- "My name is Anna" -> {"field": "learner_name", "action": "replace", "values": ["Anna"]}
- "Call me Annie" -> {"field": "preferred_form_of_address", "action": "replace", "values": ["Annie"]}
- "My study goals are to understand consciousness" -> {"field": "study_goals", "action": "replace", "values": ["understand consciousness"]}
- "I prefer to learn with diagrams" -> {"field": "learning_preferences", "action": "add", "values": ["with diagrams"]}
- "I want to focus on neuroscience right now" -> {"field": "current_priorities", "action": "replace", "values": ["neuroscience"]}
- "I'm interested in both philosophy and cognitive science" -> {"field": "preferred_subjects", "action": "replace", "values": ["philosophy", "cognitive science"]}
""".strip()


class UpdateUserModelExecutor:
    """Apply a learner-stated preference or goal update to the student model."""

    capability_name = "update_user_model"

    _FIELD_TO_SECTION = {
        "study_goals": "goals_and_constraints",
        "preferred_subjects": "goals_and_constraints",
        "current_priorities": "goals_and_constraints",
        "learning_preferences": "stated_preferences_about_self",
    }
    # Identity fields live on student_profile.yaml (the personhood file), not
    # student_model.yaml (the learning-mechanics file). They are always
    # single-string scalars, not lists.
    _IDENTITY_FIELDS = {"learner_name", "preferred_form_of_address"}

    def execute(self, ctx, decision):
        user_id = ctx.turn.user_id
        message = ctx.turn.message

        update = self._parse_update(ctx, message)
        field = update.get("field")
        values = update.get("values") or []
        action = update.get("action", "replace")

        confirmation = self._apply_and_confirm(ctx, user_id, field, values, action, message)
        ctx.memory_service.add_message(user_id, "assistant", confirmation)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[confirmation],
            messages_recorded=True,
        )

    def _parse_update(self, ctx, message: str) -> dict:
        try:
            resp = llm_call(
                model=ctx.session_response_service.model,
                max_tokens=200,
                system=_UPDATE_PARSE_PROMPT,
                messages=[{"role": "user", "content": message}],
                label="update-user-model-parse",
            )
            raw = "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("UpdateUserModelExecutor: parse failed: %s", exc)
            return {"field": None, "values": []}

    def _apply_and_confirm(
        self, ctx, user_id: str, field: str | None, values: list, action: str, original_message: str
    ) -> str:
        if not field or not values:
            return self._llm_confirm(ctx, user_id, None, [], original_message)

        if field in self._IDENTITY_FIELDS:
            return self._apply_identity_update(ctx, user_id, field, values, original_message)

        bootstrap = ctx.bootstrap
        student = bootstrap.student_model
        section = self._FIELD_TO_SECTION.get(field)
        if not section:
            return self._llm_confirm(ctx, user_id, None, [], original_message)

        section_data = getattr(student, section, {}) or {}
        existing = list(section_data.get(field, []) or [])

        if action == "add":
            merged = existing + [v for v in values if v not in existing]
        else:
            merged = values

        section_data[field] = merged
        setattr(student, section, section_data)

        try:
            ctx.hooks.save_student_model(student)
        except Exception as exc:
            logger.warning("UpdateUserModelExecutor: save failed: %s", exc)
            return "Got it, but I hit a snag saving that — try again?"

        return self._llm_confirm(ctx, user_id, field, merged, original_message)

    def _apply_identity_update(
        self, ctx, user_id: str, field: str, values: list, original_message: str
    ) -> str:
        """Write learner_name / preferred_form_of_address to student_profile.yaml.

        Identity is single source of truth: setting learner_name without an
        explicit preferred_form_of_address mirrors it, so the tutor always
        addresses the learner correctly until they say otherwise.
        """
        new_value = str(values[0] or "").strip()
        if not new_value:
            return self._llm_confirm(ctx, user_id, None, [], original_message)

        profile = ctx.bootstrap.student_profile
        identity = dict(getattr(profile, "identity", {}) or {})
        identity[field] = new_value
        # When the learner gives us their name without a separate preferred
        # form, sync the two so the tutor doesn't fall back to a stale alias.
        if field == "learner_name" and not identity.get("preferred_form_of_address"):
            identity["preferred_form_of_address"] = new_value
        profile.identity = identity

        try:
            ctx.hooks.save_student_profile(profile)
        except Exception as exc:
            logger.warning("UpdateUserModelExecutor: profile save failed: %s", exc)
            return "Got it, but I hit a snag saving that — try again?"

        return self._llm_confirm(ctx, user_id, field, [new_value], original_message)

    def _llm_confirm(
        self, ctx, user_id: str, field: str | None, saved_values: list, original_message: str
    ) -> str:
        bootstrap = ctx.bootstrap
        resolved_tutor = ctx.tutor_config_service.resolve(user_id, bootstrap=bootstrap)
        tutor_name = str(resolved_tutor.get("name", "") or "Sofico").strip()
        voice_prompt = str(resolved_tutor.get("voice_prompt", "") or "").strip()
        identity_block = (
            f"{bootstrap.teacher_soul}\n\n## Tutor Voice\n{voice_prompt}"
            if voice_prompt
            else bootstrap.teacher_soul
        )

        if field and saved_values:
            context = f"The learner said: {original_message!r}\nYou just saved their {field.replace('_', ' ')} as: {', '.join(saved_values)}"
            instruction = "Confirm what you saved in one short sentence in your own voice. Don't be sycophantic. Be direct."
        else:
            context = f"The learner said: {original_message!r}\nYou couldn't extract a specific field to update."
            instruction = "Briefly ask what they'd like to change and what they'd like it changed to. One or two sentences."

        system = f"{identity_block}\n\nRules:\n- Sound like {tutor_name}.\n- {instruction}\n- No stage directions, no JSON."
        try:
            resp = llm_call(
                model=ctx.session_response_service.model,
                max_tokens=150,
                system=system,
                messages=[{"role": "user", "content": context}],
            )
            return "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
        except Exception:
            if field and saved_values:
                return f"Got it — I've updated your {field.replace('_', ' ')} to: {', '.join(saved_values)}."
            return "What would you like to change, and what would you like it changed to?"
