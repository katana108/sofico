"""Own current-focus and recent-activity logic for Sofico runtime sessions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from orchestrator.models import CurrentFocus, FocusKind


@dataclass
class FocusChange:
    """One focus update plus any paired runtime effects."""

    focus: Optional[CurrentFocus] = None
    activity: Optional[Dict[str, Any]] = None
    clear_learning_modes: bool = False


class FocusService:
    """Centralize focus resolution, focus object creation, and activity breadcrumbs."""

    _ACTIVITY_PRIORITY = {
        "explain": 3,
        "review": 3,
        "curriculum": 3,
        "research": 2,
        "document_answer": 1,
        "document_inventory": 1,
        "document_profile": 1,
    }

    def __init__(
        self,
        data_service: Any,
        artifact_store: Any,
        document_resolver: Any,
        session_response_service: Any,
    ):
        self.data_service = data_service
        self.artifact_store = artifact_store
        self.document_resolver = document_resolver
        self.session_response_service = session_response_service

    def focused_topic(self, current_focus: Optional[CurrentFocus]) -> Optional[str]:
        """Return the topic currently held in focus, if any."""
        topic = (current_focus.topic or "").strip() if current_focus else ""
        return topic or None

    def resolve_topic(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> Optional[str]:
        """Find the most relevant saved topic for this message when possible."""
        available_topics = self.data_service.get_available_topics(user_id)
        lowered = user_input.lower()
        if any(token in lowered for token in ("this", "it", "that", "article", "paper", "text", "section")):
            focused_topic = self.focused_topic(current_focus)
            if focused_topic:
                return focused_topic
        for topic in available_topics:
            if topic.lower() in lowered:
                return topic
        if len(available_topics) == 1 and self.looks_like_learning_question(user_input):
            return available_topics[0]
        if not available_topics:
            return None
        try:
            return self.session_response_service.resolve_topic(user_input, available_topics)
        except Exception:
            return None

    def refresh_focus_from_message(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> Optional[CurrentFocus]:
        """Keep focus aligned with the latest named topic in natural conversation."""
        resolved_topic = self.resolve_topic(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
        )
        if not resolved_topic:
            return None
        return self.topic_focus(
            user_id=user_id,
            topic=resolved_topic,
            source_message=user_input,
            metadata={"manually_set": True},
        )

    def focus_from_interpreter_target(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        target: Optional[Dict[str, Any]],
    ) -> Optional[CurrentFocus]:
        """Build focus directly from the interpreter's structured target.

        This avoids a second topic-classification pass after the interpreter
        already picked a concrete topic or document. Think of it as trusting
        the signed delivery label instead of reopening the package and asking
        the room what it might contain.
        """
        if not isinstance(target, dict):
            return None

        document_hint = str(target.get("document_hint") or target.get("artifact_hint") or "").strip()
        if document_hint:
            artifact = self.document_resolver.resolve_for_explanation(
                user_id=user_id,
                user_input=user_input,
                focus=current_focus or CurrentFocus(),
                target=target,
                references_current_material=False,
                bare_explain_request=False,
            )
            if artifact:
                return self.artifact_focus(artifact, user_input)

        named_topic = str(target.get("topic", "") or "").strip()
        if not named_topic:
            return None

        for topic in self.data_service.get_available_topics(user_id) or []:
            if topic.lower() == named_topic.lower():
                return self.topic_focus(
                    user_id=user_id,
                    topic=topic,
                    source_message=user_input,
                    metadata={"from_interpreter": True},
                )
        return None

    def topic_focus(
        self,
        *,
        user_id: str,
        topic: str,
        source_message: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[CurrentFocus]:
        """Build a topic or topic-document focus object."""
        topic = (topic or "").strip()
        if not topic:
            return None
        focus_metadata = dict(metadata or {})
        notes_artifact_id = ""
        requested_doc_name = str(focus_metadata.get("doc_name", "") or "").strip()
        topic_artifacts = self.artifact_store.find_by_topic(user_id, topic)

        if requested_doc_name:
            for artifact in reversed(topic_artifacts):
                if artifact.artifact_type.value != "notes":
                    continue
                artifact_doc_name = self.document_resolver.artifact_doc_name(artifact)
                if artifact_doc_name == requested_doc_name or Path(artifact_doc_name).stem == Path(requested_doc_name).stem:
                    notes_artifact_id = artifact.artifact_id
                    break

        if not notes_artifact_id:
            for artifact in reversed(topic_artifacts):
                if artifact.artifact_type.value == "notes":
                    notes_artifact_id = artifact.artifact_id
                    break

        return CurrentFocus(
            kind=FocusKind.ARTIFACT if notes_artifact_id else FocusKind.TOPIC,
            artifact_id=notes_artifact_id,
            topic=topic,
            source_message=source_message[:200],
            updated_at=self._now_iso(),
            metadata=focus_metadata,
        )

    def artifact_focus(self, artifact: Any, source_message: str) -> Optional[CurrentFocus]:
        """Build a document-scoped focus object from one artifact."""
        topic = (artifact.topic or "").strip()
        if not topic:
            return None
        doc_name = self.document_resolver.artifact_doc_name(artifact)
        return CurrentFocus(
            kind=FocusKind.ARTIFACT,
            artifact_id=artifact.artifact_id,
            topic=topic,
            source_message=source_message[:200],
            updated_at=self._now_iso(),
            metadata={
                "document_title": self.document_resolver.artifact_title(artifact),
                "doc_name": doc_name,
                "source_path": artifact.source_path or f"{topic}/{doc_name}.md",
                "matched_document_answer": True,
            },
        )

    def focus_to_dict(self, focus: Optional[CurrentFocus]) -> Dict[str, Any]:
        """Serialize a focus object for state_delta payloads."""
        if not focus:
            return {}
        return {
            "kind": focus.kind.value if isinstance(focus.kind, FocusKind) else str(focus.kind or FocusKind.NONE.value),
            "artifact_id": focus.artifact_id,
            "topic": focus.topic,
            "lesson_id": focus.lesson_id,
            "curriculum_id": focus.curriculum_id,
            "source_message": focus.source_message,
            "updated_at": focus.updated_at,
            "metadata": focus.metadata,
        }

    def focus_from_ingest(
        self,
        *,
        user_id: str,
        ingest_result: Optional[Dict[str, Any]],
        source_message: str,
    ) -> FocusChange:
        """Return the focus and activity change implied by a saved ingest result."""
        if not ingest_result or ingest_result.get("status") not in {"saved", "duplicate"}:
            return FocusChange()
        topic = (ingest_result.get("topic") or "").strip()
        focus = self.topic_focus(
            user_id=user_id,
            topic=topic,
            source_message=source_message,
            metadata={
                "from_ingest": True,
                "question_count": ingest_result.get("question_count", 0),
                "doc_name": ingest_result.get("doc_name", ""),
            },
        )
        question_count = ingest_result.get("question_count")
        count_text = f" with {question_count} questions" if question_count else ""
        return FocusChange(
            focus=focus,
            activity={
                "kind": "ingest",
                "summary": f"Saved new study material under {topic}{count_text}.",
                "topic": topic,
            },
            clear_learning_modes=True,
        )

    def apply_activity_metadata(
        self,
        metadata: Dict[str, Any],
        *,
        kind: str,
        summary: str,
        topic: str = "",
    ) -> bool:
        """Update recent activity metadata with priority protection."""
        current_kind = metadata.get("last_activity_kind", "")
        current_priority = self._ACTIVITY_PRIORITY.get(current_kind, 0)
        new_priority = self._ACTIVITY_PRIORITY.get(kind, 0)
        if new_priority < current_priority:
            return False
        metadata["last_activity_kind"] = kind
        metadata["last_activity_summary"] = summary
        metadata["last_activity_topic"] = topic
        metadata["last_activity_at"] = self._now_iso()
        return True

    def looks_like_learning_question(self, user_input: str) -> bool:
        """Heuristic for learner turns that are probably asking for understanding."""
        text = user_input.strip()
        lowered = text.lower()
        if "?" in text:
            return True
        starters = (
            "why",
            "how",
            "what",
            "can you",
            "could you",
            "please explain",
            "tell me more",
            "go deeper",
            "say more",
            "walk me through",
            "help me understand",
            "i don't understand",
            "i dont understand",
        )
        return any(lowered.startswith(starter) for starter in starters)

    def _now_iso(self) -> str:
        return datetime.now().isoformat(timespec="seconds")
