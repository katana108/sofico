"""Recall/profile context helpers for Sofico."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from orchestrator.models import CurrentFocus

logger = logging.getLogger(__name__)


class RecallService:
    """Own learner-facing and internal recall composition."""

    _GARBLED_SLUG_WORDS = frozenset({"wait", "let", "re", "hmm", "ok", "actually", "carefully", "note"})

    def __init__(
        self,
        data_service: Any,
        session_response_service: Any,
        tutor_config_service: Any,
        learner_brief_service: Any,
    ):
        self.data_service = data_service
        self.session_response_service = session_response_service
        self.tutor_config_service = tutor_config_service
        self.learner_brief_service = learner_brief_service

    def recent_context(
        self,
        *,
        user_id: str,
        current_focus: CurrentFocus,
        state_metadata: Dict[str, Any],
    ) -> str:
        """Return a compact internal breadcrumb of recent learner activity."""
        metadata = state_metadata or {}
        memory = self.data_service.load_memory(user_id)
        sessions = memory.get("session_history", []) if isinstance(memory, dict) else []

        parts: List[str] = []
        last_summary = metadata.get("last_activity_summary", "")
        if last_summary:
            parts.append(last_summary)
        if current_focus and current_focus.topic:
            doc_title = (current_focus.metadata or {}).get("document_title", "")
            if doc_title and doc_title.lower() not in (last_summary or "").lower():
                parts.append(f"We were looking at {doc_title}.")
            elif not doc_title and not last_summary:
                parts.append(f"Last topic: {current_focus.topic}.")
        if not parts and sessions:
            latest_session = sessions[-1]
            summary = (latest_session.get("summary") or "").strip()
            if summary:
                topics_str = ", ".join(latest_session.get("topics", []) or [])
                label = f"From last session ({topics_str})" if topics_str else "From last session"
                parts.append(f"{label}: {summary}")
        return " ".join(parts)

    def compose_reply(
        self,
        *,
        user_id: str,
        user_message: str,
        intent: str,
        bootstrap: Any,
        current_focus: CurrentFocus,
        state_metadata: Dict[str, Any],
    ) -> str:
        """Compose a Sofico-voiced reply to recall / profile / identity questions."""
        learner_brief = self.learner_brief_service.build(
            user_id,
            student_model=bootstrap.student_model,
            bootstrap=bootstrap,
        )
        learner_block = str(learner_brief.get("prompt_block", "") or "").strip()

        metadata = state_metadata or {}
        memory = self.data_service.load_memory(user_id) or {}
        sessions = (memory.get("session_history") or [])[-3:]

        available_topics = [
            t for t in (self.data_service.get_available_topics(user_id) or [])
            if len(t) <= 60 and self._is_clean_topic_slug(t)
        ][-10:]

        resolved_tutor = self.tutor_config_service.resolve(user_id, bootstrap=bootstrap)
        tutor_name = str(resolved_tutor.get("name", "") or "Sofico").strip() or "Sofico"
        resolved_voice = str(resolved_tutor.get("voice_prompt", "") or "").strip()
        voice_block = (
            f"{bootstrap.teacher_soul}\n\n## Tutor Voice\n{resolved_voice}"
            if resolved_voice
            else bootstrap.teacher_soul
        )

        ctx_parts: List[str] = []
        ctx_parts.append(f"Your name: {tutor_name}")
        if learner_block:
            ctx_parts.append(f"What you know about the learner:\n{learner_block}")
        if current_focus and current_focus.topic:
            doc_title = (current_focus.metadata or {}).get("document_title", "")
            ctx_parts.append(
                f"Current focus: {current_focus.topic}" + (f" (looking at: {doc_title})" if doc_title else "")
            )
        last_activity = metadata.get("last_activity_summary", "")
        if last_activity:
            ctx_parts.append(f"Last activity: {last_activity}")
        if sessions:
            recent = []
            for session in sessions:
                date = str(session.get("date", "") or "")
                summary = str(session.get("summary", "") or "")[:200]
                if summary:
                    recent.append(f"  {date}: {summary}")
            if recent:
                ctx_parts.append("Recent sessions:\n" + "\n".join(recent))
        if available_topics:
            ctx_parts.append("Saved topics: " + ", ".join(available_topics))
        if intent:
            ctx_parts.append(f"Router hint (not authoritative): {intent}")

        context_block = "\n\n".join(ctx_parts)
        system = (
            f"{voice_block}\n\n"
            f"You are {tutor_name}. The learner has asked something about themselves, "
            f"about you, or about your shared history. Compose a natural, conversational "
            f"reply using the context below.\n\n"
            f"Rules:\n"
            f"- Speak in your own voice. Don't recite the context as a database dump.\n"
            f"- READ THE LEARNER'S MESSAGE CAREFULLY. If they share emotional content "
            f"(overwhelm, exhaustion, grief, gratitude, struggle, fear), acknowledge it "
            f"FIRST, briefly and warmly, like a real person would — not therapy-speak, "
            f"not 'I hear you' boilerplate. Then answer their question.\n"
            f"- If they ask your name, say your name.\n"
            f"- If they ask what makes you special, what you are, or who you are — describe "
            f"YOURSELF (your personality, what you're built for, what you're good at). Don't "
            f"answer with the current topic of study.\n"
            f"- If they ask what you know about them, synthesize honestly from the context.\n"
            f"- If they ask what you were doing together, draw from focus / last activity / sessions.\n"
            f"- If they ask several things at once, answer all of them naturally.\n"
            f"- Don't append boilerplate menus or 'Say X, Y, or Z' suggestions.\n"
            f"- If you don't know something, say so plainly.\n"
            f"- No stage directions, no JSON, no meta-commentary.\n\n"
            f"Context:\n{context_block}"
        )

        try:
            resp = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=400,
                system=system,
                messages=[{"role": "user", "content": user_message or "(no message provided)"}],
            )
            return "".join(block.text for block in resp.content if hasattr(block, "text")).strip()
        except Exception as exc:
            logger.warning("RecallService.compose_reply failed: %s", exc)
            fallback: List[str] = [f"I'm {tutor_name}."]
            breadcrumb = self.recent_context(
                user_id=user_id,
                current_focus=current_focus,
                state_metadata=metadata,
            )
            if breadcrumb:
                fallback.append(breadcrumb)
            if learner_block:
                fallback.append("Here's what I have on you:")
                fallback.append(learner_block)
            else:
                fallback.append("I don't have much on you yet — tell me what you're working on.")
            return "\n\n".join(fallback)

    def _is_clean_topic_slug(self, topic: str) -> bool:
        """Return False when a topic slug appears to include LLM reasoning leakage."""
        words = topic.split("-")
        return not any(word in self._GARBLED_SLUG_WORDS for word in words)
