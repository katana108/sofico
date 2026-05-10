"""Own review/explanation workflow logic outside the runtime shell."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from orchestrator.models import CurrentFocus, FocusKind


@dataclass
class LearningWorkflowOutcome:
    """Messages plus the runtime state changes implied by a workflow step."""

    messages: List[str] = field(default_factory=list)
    state_delta: Dict[str, Any] = field(default_factory=dict)


class LearningWorkflowService:
    """Coordinate explanation/review workflows using handlers plus shared services."""

    def __init__(
        self,
        *,
        data_service: Any,
        memory_service: Any,
        artifact_store: Any,
        explanation_handler: Any,
        study_handler: Any,
        topic_corpus_service: Any,
        document_resolver: Any,
        focus_service: Any,
        learner_brief_service: Any,
    ):
        self.data_service = data_service
        self.memory_service = memory_service
        self.artifact_store = artifact_store
        self.explanation_handler = explanation_handler
        self.study_handler = study_handler
        self.topic_corpus_service = topic_corpus_service
        self.document_resolver = document_resolver
        self.focus_service = focus_service
        self.learner_brief_service = learner_brief_service

    def build_learner_brief(self, user_id: str, bootstrap: Any) -> Dict[str, Any]:
        """Build the shared learner brief for one workflow action."""
        return self.learner_brief_service.build(
            user_id,
            student_model=bootstrap.student_model,
            bootstrap=bootstrap,
        )

    def artifact_doc_name(self, artifact: Any) -> str:
        """Return the saved study-document name for one artifact."""
        return self.document_resolver.artifact_doc_name(artifact)

    def artifact_title(self, artifact: Any) -> str:
        """Return a readable title for one artifact."""
        return self.document_resolver.artifact_title(artifact)

    def resolve_artifact_doc_id(self, user_id: str, artifact: Any) -> str:
        """Resolve canonical doc_id for an artifact, with legacy fallbacks."""
        doc_id = str((artifact.metadata or {}).get("doc_id", "") or "").strip()
        if doc_id:
            return doc_id

        source_path = str(artifact.source_path or "").strip()
        if source_path:
            for companion in self.artifact_store.list_artifacts(user_id):
                if companion.artifact_id == artifact.artifact_id:
                    continue
                if str(companion.source_path or "").strip() != source_path:
                    continue
                candidate = str((companion.metadata or {}).get("doc_id", "") or "").strip()
                if candidate:
                    return candidate

        doc_name = self.artifact_doc_name(artifact)
        if doc_name and hasattr(self.data_service, "list_document_manifests"):
            source_path_norm = str(artifact.source_path or "").strip()
            for manifest in self.data_service.list_document_manifests(user_id):
                storage = manifest.get("storage") or {}
                manifest_legacy = str(storage.get("legacy_topic_document_path", "") or "").strip()
                manifest_slug = str(manifest.get("slug", "") or "").strip()
                legacy_doc_name = Path(manifest_legacy).stem if manifest_legacy else ""
                matches = (
                    (source_path_norm and manifest_legacy == f"topics/{source_path_norm}")
                    or (legacy_doc_name and legacy_doc_name.lower() == doc_name.lower())
                    or (manifest_slug and manifest_slug.lower() == doc_name.lower())
                )
                if matches:
                    found = str(manifest.get("doc_id", "") or "").strip()
                    if found:
                        return found
        return ""

    def load_artifact_notes(self, user_id: str, artifact: Any) -> str:
        """Load notes for the exact saved document represented by an artifact."""
        doc_id = self.resolve_artifact_doc_id(user_id, artifact)
        if doc_id and hasattr(self.data_service, "get_document_notes"):
            notes = self.data_service.get_document_notes(user_id, doc_id) or ""
            if notes:
                return notes

        topic = (artifact.topic or "").strip()
        doc_name = self.artifact_doc_name(artifact)
        if not topic or not doc_name:
            return ""

        if hasattr(self.data_service, "get_study_document_notes"):
            notes = self.data_service.get_study_document_notes(user_id, topic, doc_name)
            if notes:
                return notes

        topic_notes = self.data_service.get_topic_notes(user_id, topic)
        if not topic_notes:
            return ""

        marker = f"### {Path(doc_name).stem}"
        if marker not in topic_notes:
            return topic_notes
        section = topic_notes.split(marker, 1)[1].strip()
        next_section = section.find("\n### ")
        return section[:next_section].strip() if next_section != -1 else section

    def load_artifact_questions(self, user_id: str, artifact: Any) -> List[Dict[str, Any]]:
        """Load review questions for the exact saved document represented by an artifact."""
        doc_id = self.resolve_artifact_doc_id(user_id, artifact)
        if doc_id and hasattr(self.data_service, "get_document_questions"):
            questions = self.data_service.get_document_questions(user_id, doc_id) or []
            if questions:
                return questions

        topic = (artifact.topic or "").strip()
        doc_name = self.artifact_doc_name(artifact)
        if not topic or not doc_name:
            return []

        index_data = self.data_service.get_topic_index(user_id, topic)
        if not isinstance(index_data, dict):
            return []

        doc_prefixes = {
            f"{doc_name}.md#",
            f"{Path(doc_name).stem}.md#",
        }
        questions: List[Dict[str, Any]] = []
        for question in index_data.get("questions", []):
            question_id = str(question.get("id", "") or "")
            if any(question_id.startswith(prefix) for prefix in doc_prefixes):
                questions.append(question)
        return questions

    def run_review_turn(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        bootstrap: Any,
    ) -> LearningWorkflowOutcome:
        """Start or continue a review session using one shared policy."""
        active = user_id in self.study_handler.active_sessions
        if active:
            if self._is_review_restart_request(user_input):
                self.study_handler.cancel_session(user_id)
                return self._start_review_session(
                    user_id=user_id,
                    user_input=user_input,
                    current_focus=current_focus,
                    bootstrap=bootstrap,
                )
            if not self._should_escape_active_review(user_id, user_input, current_focus):
                return self._continue_active_review(
                    user_id=user_id,
                    user_input=user_input,
                    bootstrap=bootstrap,
                )
            return self._start_review_session(
                user_id=user_id,
                user_input=user_input,
                current_focus=current_focus,
                bootstrap=bootstrap,
            )

        return self._start_review_session(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
            bootstrap=bootstrap,
        )

    def maybe_continue_active_explanation(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        bootstrap: Any,
        target: Optional[Dict[str, Any]] = None,
    ) -> Optional[LearningWorkflowOutcome]:
        """Continue an active explanation if the learner is still on the same material."""
        if not self.explanation_handler.is_active(user_id):
            return None
        if self._should_escape_active_explanation(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
            target=target,
        ):
            return None
        return self._continue_active_explanation(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
            bootstrap=bootstrap,
        )

    def try_start_explanation(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        bootstrap: Any,
        target: Optional[Dict[str, Any]] = None,
    ) -> Optional[LearningWorkflowOutcome]:
        """Start explanation from a resolved document/topic when possible."""
        artifact = self._resolve_explanation_artifact(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
            target=target,
        )
        if artifact:
            return self._start_document_explanation_session(
                user_id=user_id,
                artifact=artifact,
                user_input=user_input,
                bootstrap=bootstrap,
            )

        resolved_topic = self.focus_service.resolve_topic(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
        )

        if not resolved_topic and target:
            hint = str((target.get("topic") or target.get("document_hint") or "")).strip()
            if hint:
                resolved_topic = self.focus_service.resolve_topic(
                    user_id=user_id,
                    user_input=hint,
                    current_focus=current_focus,
                )

        lowered = user_input.lower()
        if not resolved_topic and (
            any(token in lowered for token in ("this", "it", "that", "article", "paper", "text", "notes"))
            or self._is_bare_explain_request(lowered)
        ):
            resolved_topic = self.focus_service.focused_topic(current_focus)

        if not resolved_topic:
            return None

        return self.start_explanation_for_topic(
            user_id=user_id,
            topic=resolved_topic,
            bootstrap=bootstrap,
        )

    def should_continue_from_focus(
        self,
        *,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> bool:
        """Treat natural follow-up questions as explanation on the focused topic."""
        if not self.focus_service.focused_topic(current_focus):
            return False
        lowered = user_input.lower()
        follow_up_signals = (
            "why",
            "how",
            "what",
            "can you",
            "could you",
            "explain",
            "go deeper",
            "say more",
            "what about",
            "i don't get",
            "i dont get",
            "i still don't understand",
            "i still dont understand",
            "this",
            "it",
            "that",
            "part",
            "section",
        )
        return any(signal in lowered for signal in follow_up_signals) and self.focus_service.looks_like_learning_question(user_input)

    def start_explanation_for_topic(
        self,
        *,
        user_id: str,
        topic: str,
        bootstrap: Any,
    ) -> LearningWorkflowOutcome:
        """Start an explanation session for one saved topic."""
        raw_outputs: List[str] = []
        self.explanation_handler.start(
            user_id,
            topic,
            self._collector(raw_outputs),
            learner_brief=self.build_learner_brief(user_id, bootstrap),
        )
        self._record_messages(user_id, raw_outputs)
        return LearningWorkflowOutcome(
            messages=raw_outputs,
            state_delta=self._state_delta_for_focus(
                self.focus_service.topic_focus(
                    user_id=user_id,
                    topic=topic,
                    source_message=f"explain {topic}",
                    metadata={"manually_set": True},
                ),
                kind="explain",
                summary=f"Started explaining {topic}.",
                topic=topic,
            ),
        )

    def _continue_active_review(
        self,
        *,
        user_id: str,
        user_input: str,
        bootstrap: Any,
    ) -> LearningWorkflowOutcome:
        raw_outputs: List[str] = []
        self.study_handler.handle(
            {"user": user_id, "text": user_input},
            self._collector(raw_outputs),
            learner_brief=self.build_learner_brief(user_id, bootstrap),
        )
        self._record_messages(user_id, raw_outputs)
        if user_id not in self.study_handler.active_sessions:
            self.memory_service.end_session(user_id)
        return LearningWorkflowOutcome(messages=raw_outputs)

    def _start_review_session(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        bootstrap: Any,
    ) -> LearningWorkflowOutcome:
        artifact = self._resolve_review_artifact(user_id, user_input, current_focus)
        learner_brief = self.build_learner_brief(user_id, bootstrap)
        if artifact:
            questions = self.load_artifact_questions(user_id, artifact)
            if questions:
                raw_outputs: List[str] = []
                title = self.artifact_title(artifact)
                topic = (artifact.topic or "").strip()
                doc_name = self.artifact_doc_name(artifact)
                self.study_handler.start_document_session(
                    user_id,
                    artifact_title=title,
                    topic=topic,
                    doc_name=doc_name,
                    questions=questions,
                    say=self._collector(raw_outputs),
                    learner_brief=learner_brief,
                )
                self._record_messages(user_id, raw_outputs)
                if user_id not in self.study_handler.active_sessions:
                    self.memory_service.end_session(user_id)
                return LearningWorkflowOutcome(
                    messages=raw_outputs,
                    state_delta=self._state_delta_for_focus(
                        self.focus_service.artifact_focus(artifact, user_input),
                        kind="review",
                        summary=f"Started a quiz on {title}.",
                        topic=topic,
                    ),
                )

        topic = self._resolve_review_topic(user_id, user_input, current_focus)
        if topic:
            category_filter = self.study_handler._extract_category_filter(user_input)
            corpus_questions = self.topic_corpus_service.review_questions(
                user_id,
                topic,
                due_only=True,
                category_filter=category_filter,
            )
            corpus = self.topic_corpus_service.load_corpus(user_id, topic)
            if corpus_questions and corpus.document_count:
                raw_outputs = []
                self.study_handler.start_topic_corpus_session(
                    user_id,
                    topic=topic,
                    questions=corpus_questions,
                    document_titles=self.topic_corpus_service.topic_titles(corpus),
                    say=self._collector(raw_outputs),
                    learner_brief=learner_brief,
                )
                self._record_messages(user_id, raw_outputs)
                if user_id not in self.study_handler.active_sessions:
                    self.memory_service.end_session(user_id)
                return LearningWorkflowOutcome(
                    messages=raw_outputs,
                    state_delta=self._state_delta_for_focus(
                        self.focus_service.topic_focus(
                            user_id=user_id,
                            topic=topic,
                            source_message=user_input,
                            metadata={"manually_set": True},
                        ),
                        kind="review",
                        summary=f"Started a topic-corpus quiz on {topic}.",
                        topic=topic,
                    ),
                )

        event_text = f"quiz me on {topic}" if topic else user_input
        raw_outputs = []
        self.study_handler.handle(
            {"user": user_id, "text": event_text},
            self._collector(raw_outputs),
            learner_brief=learner_brief,
        )
        self._record_messages(user_id, raw_outputs)
        if user_id not in self.study_handler.active_sessions:
            self.memory_service.end_session(user_id)

        state_delta: Dict[str, Any] = {}
        if topic:
            state_delta = self._state_delta_for_focus(
                self.focus_service.topic_focus(
                    user_id=user_id,
                    topic=topic,
                    source_message=user_input,
                    metadata={"manually_set": True},
                ),
                kind="review",
                summary=f"Started a quiz on {topic}.",
                topic=topic,
            )
        return LearningWorkflowOutcome(messages=raw_outputs, state_delta=state_delta)

    def _continue_active_explanation(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        bootstrap: Any,
    ) -> LearningWorkflowOutcome:
        raw_outputs: List[str] = []
        post_action = self.explanation_handler.handle(
            user_id,
            user_input,
            self._collector(raw_outputs),
        )
        self._record_messages(user_id, raw_outputs)

        if post_action and post_action.get("action") == "end":
            topic = post_action.get("topic", "")
            return LearningWorkflowOutcome(
                messages=raw_outputs,
                state_delta=self._state_delta_for_focus(
                    self.focus_service.topic_focus(
                        user_id=user_id,
                        topic=topic,
                        source_message=user_input,
                        metadata={"manually_set": True},
                    )
                ),
            )

        if post_action and post_action.get("action") == "quiz":
            if post_action.get("scope_type") == "document":
                review_outcome = self._start_review_session(
                    user_id=user_id,
                    user_input="quiz me on this paper",
                    current_focus=current_focus,
                    bootstrap=bootstrap,
                )
            else:
                review_outcome = self._start_review_session(
                    user_id=user_id,
                    user_input=f"quiz me on {post_action.get('topic') or self.focus_service.focused_topic(current_focus) or ''}",
                    current_focus=current_focus,
                    bootstrap=bootstrap,
                )
            return self._merge_outcomes(
                LearningWorkflowOutcome(messages=raw_outputs),
                review_outcome,
            )

        if post_action and post_action.get("action") == "customize":
            customize_message = "Tell me what you want me to change about how I teach."
            self.memory_service.add_message(user_id, "assistant", customize_message)
            raw_outputs.append(customize_message)

        return LearningWorkflowOutcome(messages=raw_outputs)

    def _start_document_explanation_session(
        self,
        *,
        user_id: str,
        artifact: Any,
        user_input: str,
        bootstrap: Any,
    ) -> Optional[LearningWorkflowOutcome]:
        notes = self.load_artifact_notes(user_id, artifact)
        if not notes:
            return None

        raw_outputs: List[str] = []
        title = self.artifact_title(artifact)
        topic = (artifact.topic or "").strip()
        doc_name = self.artifact_doc_name(artifact)
        lowered = user_input.lower().strip()
        initial_message = "" if self._is_bare_explain_request(lowered) else user_input

        self.explanation_handler.start_document(
            user_id,
            artifact_title=title,
            topic=topic,
            doc_name=doc_name,
            notes_only=notes,
            say=self._collector(raw_outputs),
            initial_user_message=initial_message,
            learner_brief=self.build_learner_brief(user_id, bootstrap),
        )
        self._record_messages(user_id, raw_outputs)
        return LearningWorkflowOutcome(
            messages=raw_outputs,
            state_delta=self._state_delta_for_focus(
                self.focus_service.artifact_focus(artifact, user_input),
                kind="explain",
                summary=f"Started explaining {title}.",
                topic=topic,
            ),
        )

    def _resolve_review_artifact(
        self,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> Optional[Any]:
        return self.document_resolver.resolve_for_review(
            user_id,
            user_input,
            current_focus,
        )

    def _resolve_review_topic(
        self,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> Optional[str]:
        resolved_topic = self.focus_service.resolve_topic(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
        )
        if resolved_topic:
            return resolved_topic

        lowered = user_input.lower()
        focus_signals = (
            "quiz me",
            "test me",
            "review this",
            "review it",
            "practice this",
            "practice it",
        )
        if any(signal in lowered for signal in focus_signals):
            return self.focus_service.focused_topic(current_focus)
        return None

    def _resolve_explanation_artifact(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        target: Optional[Dict[str, Any]] = None,
    ) -> Optional[Any]:
        return self.document_resolver.resolve_for_explanation(
            user_id,
            user_input,
            current_focus,
            target=target,
            references_current_material=self._references_current_material(user_input.lower()),
            bare_explain_request=self._is_bare_explain_request(user_input.lower()),
        )

    def _is_review_restart_request(self, user_input: str) -> bool:
        lowered = user_input.lower()
        restart_signals = (
            "quiz me",
            "test me",
            "give me",
            "ask me",
            "ask questions",
            "now ask questions",
            "now questions",
            "recall questions",
            "explain questions",
            "apply questions",
            "connect questions",
        )
        return any(signal in lowered for signal in restart_signals)

    def _should_escape_active_explanation(
        self,
        *,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
        target: Optional[Dict[str, Any]] = None,
    ) -> bool:
        active = self.explanation_handler.active_explanations.get(user_id, {})
        if not active:
            return False
        active_topic = (active.get("topic") or "").strip()
        active_doc_name = str(active.get("doc_name", "") or "").strip()

        if target:
            target_topic = str(target.get("topic") or target.get("document_hint") or "").strip()
            target_doc = str(target.get("artifact_hint") or "").strip()
            if target_topic and target_topic != active_topic:
                self.explanation_handler.cancel(user_id)
                return True
            if target_doc and active_doc_name and target_doc != active_doc_name:
                self.explanation_handler.cancel(user_id)
                return True

        resolved_artifact = self._resolve_explanation_artifact(
            user_id=user_id,
            user_input=user_input,
            current_focus=current_focus,
        )
        if resolved_artifact:
            resolved_doc_name = self.artifact_doc_name(resolved_artifact)
            if resolved_doc_name and resolved_doc_name != active_doc_name:
                self.explanation_handler.cancel(user_id)
                return True

        focused_topic = self.focus_service.focused_topic(current_focus)
        if active_topic == focused_topic and active.get("scope_type", "topic") != "document":
            return False

        lowered = user_input.lower()
        escape_signals = (
            "wrong paper",
            "wrong document",
            "article i just gave",
            "paper i just gave",
            "document i just gave",
            "just gave you",
            "just uploaded",
        )
        if any(signal in lowered for signal in escape_signals):
            self.explanation_handler.cancel(user_id)
            return True
        return False

    def _should_escape_active_review(
        self,
        user_id: str,
        user_input: str,
        current_focus: Optional[CurrentFocus],
    ) -> bool:
        if not self.focus_service.focused_topic(current_focus):
            return False
        lowered = user_input.lower()
        escape_signals = (
            "only this paper",
            "only about this paper",
            "just this paper",
            "just this document",
            "not all topics",
            "not this topic",
            "now ask questions",
            "ask questions about this",
            "questions for this paper",
            "quiz me on this",
            "first explain",
            "explain it",
            "explain this",
            "from the article",
            "from this article",
            "article i just gave",
            "not the old",
            "just gave you",
            "just uploaded",
        )
        should_escape = any(signal in lowered for signal in escape_signals)
        if should_escape:
            self.study_handler.cancel_session(user_id)
        return should_escape

    def _references_current_material(self, lowered_input: str) -> bool:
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

    def _is_bare_explain_request(self, lowered_input: str) -> bool:
        text = lowered_input.strip()
        return text in {
            "explain",
            "explain it",
            "explain this",
            "first explain",
            "start explaining",
            "walk me through it",
            "walk me through this",
            "notes",
            "notes please",
            "show notes",
            "show me notes",
            "show me the notes",
            "give me notes",
            "give me the notes",
        }

    def _record_messages(self, user_id: str, messages: List[str]) -> None:
        for message in messages:
            self.memory_service.add_message(user_id, "assistant", message)

    def _collector(self, outputs: List[str]):
        def say(message: str, **_: object):
            outputs.append(message)

        return say

    def _state_delta_for_focus(
        self,
        focus: Optional[CurrentFocus],
        *,
        kind: str = "",
        summary: str = "",
        topic: str = "",
    ) -> Dict[str, Any]:
        state_delta: Dict[str, Any] = {}
        if focus:
            state_delta["focus"] = self._focus_to_dict(focus)
        if kind and summary:
            state_delta["activity"] = {
                "kind": kind,
                "summary": summary,
                "topic": topic,
            }
        return state_delta

    def _focus_to_dict(self, focus: CurrentFocus) -> Dict[str, Any]:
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

    def _merge_outcomes(
        self,
        first: LearningWorkflowOutcome,
        second: LearningWorkflowOutcome,
    ) -> LearningWorkflowOutcome:
        state_delta = dict(first.state_delta or {})
        for key, value in (second.state_delta or {}).items():
            state_delta[key] = value
        return LearningWorkflowOutcome(
            messages=[*(first.messages or []), *(second.messages or [])],
            state_delta=state_delta,
        )
