"""Own ingest, auto-capture, and pending-upload workflow logic for Sofico."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from orchestrator.models import CurrentFocus
from services.focus_service import FocusChange, FocusService


@dataclass
class IngestWorkflowOutcome:
    """Structured result of one ingest workflow step."""

    messages: List[str] = field(default_factory=list)
    ingest_result: Optional[Dict[str, Any]] = None
    focus_change: Optional[FocusChange] = None
    pending_followup_update: Optional[str] = None
    clear_pending_followup: bool = False
    continue_topic: str = ""
    wait_for_pending_confirmation: bool = False


class IngestWorkflowService:
    """Centralize the ingest/capture workflow that used to live in SessionController."""

    def __init__(
        self,
        data_service: Any,
        session_response_service: Any,
        upload_handler: Any,
        artifact_store: Any,
        document_resolver: Any,
        focus_service: FocusService,
    ):
        self.data_service = data_service
        self.session_response_service = session_response_service
        self.upload_handler = upload_handler
        self.artifact_store = artifact_store
        self.document_resolver = document_resolver
        self.focus_service = focus_service

    def infer_capture_intent(self, user_input: str) -> str:
        """Infer whether the next pasted block is mainly for explanation or ingestion."""
        lowered = user_input.lower()
        if any(phrase in lowered for phrase in ("explain this article", "explain this text", "explain this paper")):
            return "explain"
        return "ingest_material"

    def should_start_capture(
        self,
        *,
        user_id: str,
        user_input: str,
        capability: str,
        current_focus: Optional[CurrentFocus],
    ) -> bool:
        """Return True when the learner is clearly asking about a text they have not yet provided."""
        lowered = user_input.lower()
        if capability != "explain":
            return False
        if self.document_resolver.matching_artifacts(user_id, user_input):
            return False
        if self.focus_service.focused_topic(current_focus) and self.references_current_material(lowered):
            return False
        article_signals = (
            "this article",
            "this text",
            "this paper",
            "this essay",
            "the article",
            "the paper",
            "the text",
        )
        return any(signal in lowered for signal in article_signals)

    def should_auto_capture(self, *, user_id: str, user_input: str, capability: str) -> bool:
        """Return True when a turn looks like a partial pasted article or essay chunk."""
        text = user_input.strip()
        lowered = text.lower()
        if capability not in {"converse", "explain", "ingest_material"}:
            return False
        if lowered.startswith("/"):
            return False
        if self.document_resolver.matching_artifacts(user_id, user_input):
            return False

        truncated_endings = (
            text.endswith(",")
            or text.endswith(";")
            or text.endswith(":")
            or text.endswith("-")
            or (text and text[-1].isalnum() and not text.endswith((".", "!", "?", "\"", "'", "`", ")", "]")))
        )

        article_cues = (
            "introduction:",
            "part i",
            "part ii",
            "abstract:",
            "this article",
            "looking back",
            "the results were remarkable",
        )

        article_heading = (
            any(lowered.startswith(cue) for cue in ("introduction:", "part i", "part ii", "abstract:", "conclusion:"))
            or (
                len(text) >= 20
                and len(text) <= 120
                and text == text.strip()
                and text.count(".") <= 1
                and text.count("\n") == 0
                and any(cue in lowered for cue in article_cues)
            )
        )

        if article_heading:
            return True
        if capability == "ingest_material" and len(text) >= 250:
            return True
        if len(text) < 350:
            return False

        sentence_markers = text.count(". ") + text.count("?\n") + text.count("!\n") + text.count("\n\n")
        if sentence_markers < 2:
            return False

        return truncated_endings or any(cue in lowered for cue in article_cues)

    def extract_ingest_content(self, user_input: str) -> str:
        """Strip common ingestion prefixes while keeping the main content."""
        lowered = user_input.lower()
        prefixes = [
            "process this:",
            "process this",
            "make notes from this:",
            "make notes from this",
            "turn this into study materials:",
            "turn this into study materials",
            "create a study doc:",
            "create a study doc",
        ]
        for prefix in prefixes:
            if lowered.startswith(prefix):
                return user_input[len(prefix):].strip()
        return user_input

    def execute_ingest(
        self,
        *,
        user_id: str,
        user_input: str,
        requested_followup: Optional[str],
    ) -> IngestWorkflowOutcome:
        """Run pasted-text ingestion and return the resulting workflow state change."""
        content = self.extract_ingest_content(user_input)
        if len(content.strip()) < 80:
            return IngestWorkflowOutcome(
                messages=[
                    "I need more text to turn that into notes and study questions. Paste a larger block, or use /paste and finish with a line containing only END."
                ]
            )

        outcome = self._process_text(
            user_id=user_id,
            content=content,
            source_message=user_input,
            requested_followup=requested_followup,
        )
        if outcome.ingest_result and outcome.ingest_result.get("status") == "pending_confirmation":
            outcome.messages.append("I’m waiting for a save-location answer before I can continue with this document.")
            outcome.wait_for_pending_confirmation = True
        return outcome

    def outcome_from_ingest_result(
        self,
        *,
        user_id: str,
        ingest_result: Optional[Dict[str, Any]],
        source_message: str,
        requested_followup: Optional[str],
    ) -> IngestWorkflowOutcome:
        """Build the same workflow state from an ingest result produced outside this service."""
        outcome = IngestWorkflowOutcome(ingest_result=ingest_result)
        self._apply_ingest_result(outcome, user_id, ingest_result, source_message, requested_followup)
        return outcome

    def finalize_capture(
        self,
        *,
        user_id: str,
        capture_intent: str,
        source_request: str,
        lines: List[str],
    ) -> IngestWorkflowOutcome:
        """Process the current capture buffer once the learner finishes pasting."""
        content = "\n".join(lines).strip()
        if not content:
            return IngestWorkflowOutcome(messages=["I didn’t receive any text in that paste buffer."])

        followup = "explain" if capture_intent == "explain" else None
        return self._process_text(
            user_id=user_id,
            content=content,
            source_message=source_request or content[:120],
            requested_followup=followup,
        )

    def handle_pending_confirmation(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        pending_followup: str,
    ) -> IngestWorkflowOutcome:
        """Continue an upload workflow that is waiting on folder/topic confirmation."""
        requested_followup = self.extract_pending_followup_intent(user_input)
        if requested_followup:
            return IngestWorkflowOutcome(
                messages=[
                    "I still need to save this document first. Say yes to merge, no to create a new topic, or tell me the folder name. After that I’ll explain it."
                ],
                pending_followup_update=requested_followup,
            )

        pending_question = self.answer_pending_topic_question(user_id=user_id, user_input=user_input)
        if pending_question:
            return IngestWorkflowOutcome(messages=[pending_question])

        before_artifacts = self.artifact_store.list_artifacts(user_id)
        before_ids = {artifact.artifact_id for artifact in before_artifacts}
        before_topics = set(self.data_service.get_available_topics(user_id))

        raw_outputs: List[str] = []
        self.upload_handler.handle_pending(user_id, user_input, self._collector(raw_outputs))

        outcome = IngestWorkflowOutcome(messages=raw_outputs)
        if self.upload_handler.has_pending(user_id):
            return outcome

        saved_topic = self._infer_saved_topic_after_pending(
            user_id=user_id,
            before_ids=before_ids,
            before_topics=before_topics,
            current_focus=current_focus,
        )
        outcome.clear_pending_followup = True
        if not saved_topic:
            return outcome

        outcome.focus_change = FocusChange(
            focus=self.focus_service.topic_focus(
                user_id=user_id,
                topic=saved_topic,
                source_message=user_input,
                metadata={"resolved_after_pending_confirmation": True},
            ),
            activity={
                "kind": "ingest",
                "summary": f"Saved new study material under {saved_topic}.",
                "topic": saved_topic,
            },
            clear_learning_modes=True,
        )
        if pending_followup == "explain":
            outcome.continue_topic = saved_topic
        return outcome

    def references_current_material(self, lowered_input: str) -> bool:
        """Return True when the learner refers to already-provided material."""
        current_signals = (
            "just gave you",
            "just uploaded",
            "just saved",
            "article i gave",
            "paper i gave",
            "document i gave",
            "from the article",
            "from this article",
            "from the paper",
            "from this paper",
            "from the document",
            "from this document",
        )
        return any(signal in lowered_input for signal in current_signals)

    def extract_pending_followup_intent(self, user_input: str) -> Optional[str]:
        """Detect a follow-up request made before the pending document is saved."""
        lowered = user_input.lower().strip()
        explain_signals = (
            "explain it",
            "explain this",
            "explain the paper",
            "explain the article",
            "first explain",
            "then explain",
            "and then explain",
        )
        if any(signal in lowered for signal in explain_signals):
            return "explain"
        return None

    def answer_pending_topic_question(self, *, user_id: str, user_input: str) -> str:
        """Answer conversational questions while a save-location decision is pending."""
        lowered = user_input.lower().strip()
        question_signals = (
            "what do you think",
            "same topic",
            "is it the same",
            "does it belong",
            "should i",
            "where should",
            "what would you",
            "do you think",
        )
        if not any(signal in lowered for signal in question_signals):
            return ""

        pending = self.upload_handler.pending_uploads.get(user_id)
        if not pending and hasattr(self.upload_handler, "_load_pending_state"):
            pending = self.upload_handler._load_pending_state(user_id) or {}
            if pending:
                self.upload_handler.pending_uploads[user_id] = pending
        if not pending:
            return ""

        result = pending.get("result", {}) or {}
        suggested_topic = (pending.get("suggested_topic") or "").strip()
        document_topic = (result.get("topic") or "").strip()
        tags = result.get("tags", []) or []
        existing_notes = self.data_service.get_topic_notes(user_id, suggested_topic) if suggested_topic else ""

        recommendation = self._pending_topic_recommendation(
            document_topic=document_topic,
            suggested_topic=suggested_topic,
            tags=tags,
            existing_notes=existing_notes,
        )
        return (
            recommendation
            + "\n\nSay `yes` to merge, `no` to create a new topic, or tell me a different folder name."
        )

    def _process_text(
        self,
        *,
        user_id: str,
        content: str,
        source_message: str,
        requested_followup: Optional[str],
    ) -> IngestWorkflowOutcome:
        raw_outputs: List[str] = []
        ingest_result = self.upload_handler.process_text(content, user_id, self._collector(raw_outputs))
        outcome = IngestWorkflowOutcome(messages=raw_outputs, ingest_result=ingest_result)
        self._apply_ingest_result(outcome, user_id, ingest_result, source_message, requested_followup)
        return outcome

    def _apply_ingest_result(
        self,
        outcome: IngestWorkflowOutcome,
        user_id: str,
        ingest_result: Optional[Dict[str, Any]],
        source_message: str,
        requested_followup: Optional[str],
    ) -> None:
        """Fill one workflow outcome from an ingest result."""
        if not ingest_result:
            return

        outcome.focus_change = self.focus_service.focus_from_ingest(
            user_id=user_id,
            ingest_result=ingest_result,
            source_message=source_message,
        )
        if requested_followup:
            if ingest_result.get("status") == "pending_confirmation":
                outcome.pending_followup_update = requested_followup
            elif ingest_result.get("status") == "saved":
                outcome.clear_pending_followup = True
        if requested_followup == "explain" and ingest_result.get("status") == "saved":
            topic = str(ingest_result.get("topic") or "").strip()
            if topic:
                outcome.continue_topic = topic

    def _infer_saved_topic_after_pending(
        self,
        *,
        user_id: str,
        before_ids: set[str],
        before_topics: set[str],
        current_focus: Optional[CurrentFocus],
    ) -> Optional[str]:
        after_artifacts = self.artifact_store.list_artifacts(user_id)
        new_artifacts = [artifact for artifact in after_artifacts if artifact.artifact_id not in before_ids]
        notes_artifacts = [
            artifact for artifact in new_artifacts if artifact.artifact_type.value == "notes" and artifact.topic
        ]
        if notes_artifacts:
            notes_artifacts.sort(key=lambda artifact: artifact.created_at or "")
            return notes_artifacts[-1].topic

        after_topics = set(self.data_service.get_available_topics(user_id))
        new_topics = sorted(after_topics - before_topics)
        if new_topics:
            return new_topics[-1]

        focused_topic = self.focus_service.focused_topic(current_focus)
        return focused_topic or None

    def _pending_topic_recommendation(
        self,
        *,
        document_topic: str,
        suggested_topic: str,
        tags: List[str],
        existing_notes: str,
    ) -> str:
        tags_text = ", ".join(tags) if tags else "no extracted tags"
        existing_preview = existing_notes[:2500] if existing_notes else "No existing notes preview available."
        prompt = f"""
You are Sofico deciding where to save newly processed study material.

Existing folder suggested by the system: {suggested_topic}
New document topic: {document_topic}
New document tags: {tags_text}

Existing notes preview from suggested folder:
{existing_preview}

Give a concise recommendation: should the learner merge this document into the suggested folder, or create a new topic?
Be direct. Mention uncertainty if needed. Do not pretend you know more than these signals.
Do not finalize the save; the learner still must choose.
""".strip()
        try:
            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=180,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(
                block.text for block in response.content if hasattr(block, "text") and block.text
            ).strip()
            if text:
                return text
        except Exception:
            pass

        if suggested_topic and document_topic and (
            suggested_topic in document_topic
            or document_topic in suggested_topic
            or bool(set(suggested_topic.split("-")) & set(document_topic.split("-")))
        ):
            return (
                f"My recommendation: merge it into *{suggested_topic}*. "
                f"The new topic name *{document_topic}* overlaps enough that it looks like the same study area."
            )
        if suggested_topic:
            return (
                "I am not fully sure from the saved metadata alone. "
                f"The parser saw the new topic as *{document_topic or 'unknown'}* and the closest existing folder is *{suggested_topic}*."
            )
        return "I am not fully sure from the saved metadata alone. Creating a new topic is safer if you want separation."

    def _collector(self, outputs: List[str]):
        def say(message: str, **_: object):
            outputs.append(message)

        return say
