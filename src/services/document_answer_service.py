"""Own exact-document answer flow outside the runtime shell."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class DocumentAnswerOutcome:
    """One grounded document answer plus the runtime changes it implies."""

    messages: List[str] = field(default_factory=list)
    state_delta: Dict[str, Any] = field(default_factory=dict)


class DocumentAnswerService:
    """Resolve saved-document questions into grounded answers."""

    def __init__(
        self,
        *,
        document_resolver: Any,
        learning_workflow_service: Any,
        focus_service: Any,
        reply_composer_service: Any,
        explanation_handler: Any,
        memory_service: Any,
    ):
        self.document_resolver = document_resolver
        self.learning_workflow_service = learning_workflow_service
        self.focus_service = focus_service
        self.reply_composer_service = reply_composer_service
        self.explanation_handler = explanation_handler
        self.memory_service = memory_service

    def try_answer(
        self,
        *,
        user_id: str,
        user_input: str,
        capability: str,
        bootstrap: Any,
        current_focus: Any,
        turn_decision: Optional[Dict[str, Any]] = None,
    ) -> Optional[DocumentAnswerOutcome]:
        """Return a grounded answer when one exact saved document matches the turn.

        We only fire when the TurnInterpreter signaled that a saved document
        was actually referenced — either via a non-empty ``document_hint``,
        a topic+author target, or an explicit ``answer_from_saved_document``
        intent. Speculative matching on every ``?``-ending message lets
        stop-word-stripped queries pull the wrong paper into focus.
        """
        if not self._interpreter_signaled_document(turn_decision):
            return None
        if not self._should_answer_from_document(user_input, capability):
            return None

        query_text = user_input
        target = (turn_decision or {}).get("target", {}) if isinstance(turn_decision, dict) else {}
        if isinstance(target, dict):
            target_hint = " ".join(str(value or "") for value in target.values())
            query_text = f"{user_input} {target_hint}".strip()

        artifact = self.document_resolver.select_document_artifact(
            self.document_resolver.matching_artifacts(user_id, query_text)
        )
        if not artifact:
            return None

        notes = self.learning_workflow_service.load_artifact_notes(user_id, artifact)
        if not notes:
            return None

        title = self.learning_workflow_service.artifact_title(artifact)
        doc_name = self.learning_workflow_service.artifact_doc_name(artifact)
        topic = (artifact.topic or "").strip()

        reply = self.reply_composer_service.compose_document_answer(
            user_id=user_id,
            user_input=user_input,
            artifact_title=title,
            artifact_topic=topic,
            notes=notes,
            bootstrap=bootstrap,
        )
        learner_brief = self.learning_workflow_service.build_learner_brief(user_id, bootstrap)
        self.explanation_handler.activate_document_session(
            user_id,
            artifact_title=title,
            topic=topic,
            doc_name=doc_name,
            notes_only=notes,
            learner_brief=learner_brief,
            history=[
                {"role": "user", "content": user_input},
                {"role": "assistant", "content": reply},
            ],
        )
        self.memory_service.add_message(user_id, "assistant", reply)

        focus = self.focus_service.artifact_focus(artifact, user_input)
        state_delta: Dict[str, Any] = {
            "clear_learning_modes": True,
            "activity": {
                "kind": "document_answer",
                "summary": f"Answered from {title}.",
                "topic": topic,
            },
        }
        if focus:
            state_delta["focus"] = self.learning_workflow_service._focus_to_dict(focus)

        return DocumentAnswerOutcome(
            messages=[reply],
            state_delta=state_delta,
        )

    def _interpreter_signaled_document(self, turn_decision: Optional[Dict[str, Any]]) -> bool:
        """True when the TurnInterpreter pointed at a saved document.

        Signals (any one is enough):
        - ``target.document_hint`` is non-empty (interpreter named a paper)
        - ``target.author`` is non-empty (interpreter scoped to an author)
        - ``intent`` is one of the document-grounded intents

        If none of these are set, the interpreter was telling us the turn
        isn't about a specific saved doc — don't override that by string-
        matching the raw message.
        """
        if not isinstance(turn_decision, dict):
            return False
        target = turn_decision.get("target", {}) or {}
        if isinstance(target, dict):
            if str(target.get("document_hint", "") or "").strip():
                return True
            if str(target.get("author", "") or "").strip():
                return True
        intent = str(turn_decision.get("intent", "") or "")
        document_grounded_intents = {
            "answer_from_saved_document",
            "show_saved_notes",
            "show_saved_document_profile",
        }
        return intent in document_grounded_intents

    def _should_answer_from_document(self, user_input: str, capability: str) -> bool:
        """Return True when a turn asks for content rather than material inventory."""
        lowered = user_input.lower()
        answer_signals = (
            "according to",
            "look into",
            "look at",
            "what does",
            "what do they say",
            "what he says",
            "what she says",
            "what it says",
            "what does it say",
            "see what",
            "from the paper",
            "from this paper",
            "from the article",
            "from this article",
            "in the paper",
            "in this paper",
            "in the article",
            "in this article",
            "specifically asked",
            "explain how",
            "explain why",
        )
        wants_answer = self.focus_service.looks_like_learning_question(user_input) or any(
            signal in lowered for signal in answer_signals
        )
        if not wants_answer:
            return False
        if capability not in {"converse", "explain", "show_artifacts"}:
            return False
        if self._is_material_inventory_request(lowered) and not any(
            signal in lowered for signal in answer_signals
        ):
            return False
        return True

    def _is_material_inventory_request(self, text: str) -> bool:
        direct_patterns = [
            "what materials",
            "which materials",
            "materials do i have",
            "available for explanation",
            "available for quiz",
            "what can you explain",
            "what can i quiz",
            "what files",
            "uploaded files",
            "what did you create",
            "what notes",
            "show notes",
            "show my notes",
            "what questions",
            "show questions",
            "what have we uploaded",
            "uploaded recently",
            "key concepts",
            "what did you save",
            "what topics",
            "list topics",
            "list materials",
        ]
        if any(pattern in text for pattern in direct_patterns):
            return True

        material_terms = ("paper", "article", "document", "file", "upload", "uploaded", "material", "topic")
        inventory_terms = ("what about", "do i have", "you have", "have available", "saved", "uploaded")
        return any(term in text for term in material_terms) and any(term in text for term in inventory_terms)
