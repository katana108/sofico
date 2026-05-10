"""Compose conversational and document-grounded replies for Sofico."""

from __future__ import annotations

from typing import Any, Optional

from orchestrator.models import CurrentFocus


class ReplyComposerService:
    """Own LLM-facing reply composition that should not live in SessionController."""

    def __init__(
        self,
        data_service: Any,
        memory_service: Any,
        session_response_service: Any,
        learner_brief_service: Any,
        focus_service: Any,
    ):
        self.data_service = data_service
        self.memory_service = memory_service
        self.session_response_service = session_response_service
        self.learner_brief_service = learner_brief_service
        self.focus_service = focus_service

    def compose_teacher_reply(
        self,
        *,
        user_id: str,
        user_input: str,
        capability: str,
        bootstrap: Any,
        current_focus: Optional[CurrentFocus] = None,
    ) -> str:
        """Generate a general Sofico reply using the current teacher and learner context."""
        history = self.memory_service.get_history(user_id)[-10:]
        available_topics = self.data_service.get_available_topics(user_id)
        matched_topic = self.focus_service.resolve_topic(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
        )
        topic_notes = self.data_service.get_topic_notes(user_id, matched_topic) if matched_topic else ""
        memory_context = self.memory_service.get_memory_context(user_id)

        learner_brief = self.learner_brief_service.build(
            user_id,
            student_model=bootstrap.student_model,
            bootstrap=bootstrap,
        )
        prompt_block = str(learner_brief.get("prompt_block", "") or "").strip()
        style = dict(learner_brief.get("style", {}) or {})
        tutor_name = str(style.get("tutor_name", "") or "Sofico").strip() or "Sofico"
        voice_prompt = str(style.get("voice_prompt", "") or "").strip()
        tutor_customized = bool(style.get("tutor_customized"))

        available_topics_text = ", ".join(available_topics) if available_topics else "none yet"
        mode_instruction = (
            "The learner is explicitly asking for an explanation. Teach clearly and directly."
            if capability == "explain"
            else "Respond naturally and conversationally. Help them think, clarify, and learn."
        )

        notes_block = ""
        if topic_notes:
            notes_block = f"\n## Relevant Saved Notes ({matched_topic})\n{topic_notes[:5000]}\n"

        identity_block = (
            voice_prompt
            if tutor_customized and voice_prompt
            else f"{bootstrap.teacher_soul}\n\n## Identity Layer\n{bootstrap.identity_text}"
        )

        system_prompt = f"""
{identity_block}

## Teaching Layer
{bootstrap.teaching_text}

## Learner Brief
{prompt_block or "No learner brief available yet."}

## Session Memory
{memory_context or "No summarized session memory yet."}

## Learner Library
- available_topics: {available_topics_text}

{mode_instruction}

Rules:
- Sound like {tutor_name}, not like a menu or a customer support script.
- You are a general conversational tutor. You can engage with any subject the learner asks about — not just topics in their saved library.
- Use the learner context naturally when it helps.
- If the learner mentions or implies a saved topic and relevant notes are available, use them.
- If you are uncertain, say so plainly.
- Be concise by default, but not abrupt.
- No stage directions, no JSON, no backend talk.
{notes_block}
""".strip()

        try:
            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=700,
                system=system_prompt,
                messages=history or [{"role": "user", "content": user_input}],
            )
            return "".join(
                block.text for block in response.content if hasattr(block, "text") and block.text
            ).strip()
        except Exception as exc:
            return f"I hit a runtime error while trying to answer that: {exc}"

    def compose_document_answer(
        self,
        *,
        user_id: str,
        user_input: str,
        artifact_title: str,
        artifact_topic: str,
        notes: str,
        bootstrap: Any,
    ) -> str:
        """Generate a grounded answer from one saved document."""
        history = self.memory_service.get_history(user_id)[-8:]
        learner_brief = self.learner_brief_service.build(
            user_id,
            student_model=bootstrap.student_model,
            bootstrap=bootstrap,
        )
        prompt_block = str(learner_brief.get("prompt_block", "") or "").strip()
        style = dict(learner_brief.get("style", {}) or {})
        tutor_name = str(style.get("tutor_name", "") or "Sofico").strip() or "Sofico"
        voice_prompt = str(style.get("voice_prompt", "") or "").strip()
        tutor_customized = bool(style.get("tutor_customized"))
        identity_block = (
            voice_prompt
            if tutor_customized and voice_prompt
            else f"{bootstrap.teacher_soul}\n\n## Identity Layer\n{bootstrap.identity_text}"
        )

        system_prompt = f"""
{identity_block}

## Teaching Layer
{bootstrap.teaching_text}

## Learner Brief
{prompt_block or "No learner brief available yet."}

You are answering from one saved study document.
Document title: {artifact_title}
Topic folder: {artifact_topic or "unknown topic"}

Use the document notes below as the primary evidence.
If the notes do not contain enough detail, say that plainly, then separate any reasonable inference from the saved notes.
Answer the learner's exact question directly. Do not list files or tell the learner to ask again.
If the learner misspells a technical term, infer the likely intended term.
Sound like {tutor_name}.

## Saved Document Notes
{notes[:6500]}
""".strip()

        try:
            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=800,
                system=system_prompt,
                messages=history or [{"role": "user", "content": user_input}],
            )
            text = "".join(
                block.text for block in response.content if hasattr(block, "text") and block.text
            ).strip()
            if text:
                return text
        except Exception as exc:
            return f"I found the saved document, but hit a runtime error while answering from it: {exc}"

        return "I found the saved document, but I could not generate a grounded answer from its notes."
