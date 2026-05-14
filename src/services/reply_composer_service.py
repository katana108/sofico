"""Compose conversational and document-grounded replies for Sofico."""

from __future__ import annotations

from typing import Any, Dict, Optional

from llm_utils import llm_call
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
        target: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Generate a general Sofico reply using the current teacher and learner context.

        Topic notes are loaded ONLY when the TurnInterpreter named a saved
        topic in ``target.topic``. We do not run a second LLM classifier here
        — the interpreter already saw the full library context and decided.
        Off-topic chit-chat and general-knowledge questions therefore receive
        no library notes in the system prompt.
        """
        history = self.memory_service.get_history(user_id)[-10:]
        available_topics = self.data_service.get_available_topics(user_id)

        matched_topic = self._topic_from_interpreter(target, available_topics)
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
            f"{bootstrap.teacher_soul}\n\n## Tutor Voice\n{voice_prompt}"
            if voice_prompt
            else bootstrap.teacher_soul
        )

        system_prompt = f"""
{identity_block}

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
            response = llm_call(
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
        identity_block = (
            f"{bootstrap.teacher_soul}\n\n## Tutor Voice\n{voice_prompt}"
            if voice_prompt
            else bootstrap.teacher_soul
        )

        system_prompt = f"""
{identity_block}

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
            response = llm_call(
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

    def _topic_from_interpreter(
        self,
        target: Optional[Dict[str, Any]],
        available_topics: list,
    ) -> Optional[str]:
        """Return a saved topic only if the TurnInterpreter named one.

        Trust the interpreter's structured decision instead of running a
        second LLM classifier on the raw message. The interpreter already
        had the full library + focus + learner context when it picked.
        """
        if not target or not isinstance(target, dict):
            return None
        named = str(target.get("topic", "") or "").strip()
        if not named:
            return None
        lowered = named.lower()
        for topic in available_topics:
            if topic.lower() == lowered:
                return topic
        return None
