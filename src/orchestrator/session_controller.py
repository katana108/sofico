"""Reusable local session controller for Sofico conversation workflows.

This module owns conversation workflow state that should not live in a specific
transport like the terminal harness or Slack adapter.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from handlers.curriculum_handler import CurriculumHandler
from handlers.explanation_handler import ExplanationHandler
from handlers.progress_handler import ProgressHandler
from handlers.study_handler import StudyHandler
from handlers.upload_handler import UploadHandler
from services.sm2_service import SM2Service
from services.conversation_memory_service import ConversationMemoryService
from services.artifact_view_service import ArtifactViewService
from services.consolidator_service import ConsolidatorService
from services.document_library_service import DocumentLibraryService
from services.document_resolver_service import DocumentResolverService
from services.artifact_generation_service import ArtifactGenerationService
from services.document_answer_service import DocumentAnswerService
from services.focus_service import FocusService
from services.ingest_workflow_service import IngestWorkflowOutcome, IngestWorkflowService
from services.library_maintenance_service import LibraryMaintenanceService
from services.learning_workflow_service import LearningWorkflowService
from services.local_file_service import LocalFileService
from services.recall_service import RecallService
from services.reply_composer_service import ReplyComposerService
from services.research_service import ResearchService
from services.self_model_service import SelfModelService
from services.proposal_application_service import ProposalApplicationService
from services.proposal_queue_service import ProposalQueueService
from services.reflective_maintenance_service import ReflectiveMaintenanceService
from services.session_response_service import SessionResponseService
from services.dreaming_service import DreamingService
from services.learner_brief_service import LearnerBriefService
from services.observation_service import ObservationService
from services.topic_corpus_service import TopicCorpusService
from services.topic_synthesis_service import TopicSynthesisService
from services.tutor_config_service import TutorConfigService

from .artifact_store import ArtifactStore
from .bootstrap_loader import OrchestratorBootstrapContext
from .executors.base import ControllerHooks, ExecutorContext
from .models import ConversationState, CurrentFocus, FocusKind, TurnContext
from .onboarding_flow import SoficoOnboardingFlow
from .orchestrator import SofiOrchestrator


@dataclass
class PasteCaptureState:
    """Temporary buffer for a multi-line pasted document."""

    intent: str = "ingest_material"
    lines: List[str] = field(default_factory=list)
    source_request: str = ""


class SessionController:
    """Own one learner session across onboarding, ingest, focus, and explanation."""

    def __init__(
        self,
        project_root: Path,
        user_id: str,
        data_service: Optional[Any] = None,
        memory_service: Optional[ConversationMemoryService] = None,
        session_response_service: Optional[SessionResponseService] = None,
        artifact_store: Optional[ArtifactStore] = None,
        orchestrator: Optional[SofiOrchestrator] = None,
        onboarding_flow: Optional[SoficoOnboardingFlow] = None,
        upload_handler: Optional[UploadHandler] = None,
        explanation_handler: Optional[ExplanationHandler] = None,
        study_handler: Optional[StudyHandler] = None,
        progress_handler: Optional[ProgressHandler] = None,
        curriculum_handler: Optional[CurriculumHandler] = None,
        tutor_config_service: Optional[TutorConfigService] = None,
        observation_service: Optional[ObservationService] = None,
        research_service: Optional[ResearchService] = None,
        self_model_service: Optional[Any] = None,
        dreaming_service: Optional[Any] = None,
        source: str = "cli",
        include_debug: bool = True,
    ):
        self.project_root = Path(project_root)
        self.user_id = user_id
        self.source = source
        self.include_debug = include_debug

        self.data_service = data_service or LocalFileService()
        self.memory_service = memory_service or ConversationMemoryService(self.data_service)
        shared_tutor_config = tutor_config_service or getattr(session_response_service, "tutor_config_service", None)
        self.tutor_config_service = shared_tutor_config or TutorConfigService(self.data_service)
        shared_learner_brief = getattr(session_response_service, "learner_brief_service", None)
        self.learner_brief_service = shared_learner_brief or LearnerBriefService(
            data_service=self.data_service,
            tutor_config_service=self.tutor_config_service,
        )
        self.session_response_service = session_response_service or SessionResponseService(
            data_service=self.data_service,
            memory_service=self.memory_service,
            tutor_config_service=self.tutor_config_service,
            learner_brief_service=self.learner_brief_service,
        )
        if not getattr(self.session_response_service, "tutor_config_service", None):
            self.session_response_service.tutor_config_service = self.tutor_config_service
        if not getattr(self.session_response_service, "learner_brief_service", None):
            self.session_response_service.learner_brief_service = self.learner_brief_service
        self.artifact_store = artifact_store or ArtifactStore(self.project_root)
        self.orchestrator = orchestrator or SofiOrchestrator(
            data_service=self.data_service,
            memory_service=self.memory_service,
            session_response_service=self.session_response_service,
            learner_brief_service=self.learner_brief_service,
            tutor_config_service=self.tutor_config_service,
            project_root=self.project_root,
        )
        if not getattr(self.orchestrator, "learner_brief_service", None):
            self.orchestrator.learner_brief_service = self.learner_brief_service
        if getattr(self.orchestrator, "context_engine", None):
            self.orchestrator.context_engine.learner_brief_service = self.learner_brief_service
            self.orchestrator.context_engine.tutor_config_service = self.tutor_config_service
        self.onboarding_flow = onboarding_flow or SoficoOnboardingFlow(
            student_model_store=self.orchestrator.bootstrap_loader.student_model_store,
            student_profile_store=self.orchestrator.bootstrap_loader.student_profile_store,
            tutor_config_service=self.tutor_config_service,
        )
        self.upload_handler = upload_handler or UploadHandler(
            gitlab_service=self.data_service,
            slack_app=None,
            session_response_service=self.session_response_service,
            artifact_store=self.artifact_store,
        )
        self.explanation_handler = explanation_handler or ExplanationHandler(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
        )
        self.study_handler = study_handler or StudyHandler(
            gitlab_service=self.data_service,
            sm2_service=SM2Service(),
            session_response_service=self.session_response_service,
        )
        self.progress_handler = progress_handler or ProgressHandler(
            gitlab_service=self.data_service,
        )
        self.curriculum_handler = curriculum_handler or CurriculumHandler(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            artifact_store=self.artifact_store,
        )
        self.document_resolver = DocumentResolverService(self.artifact_store)
        self.focus_service = FocusService(
            data_service=self.data_service,
            artifact_store=self.artifact_store,
            document_resolver=self.document_resolver,
            session_response_service=self.session_response_service,
        )
        self.artifact_view_service = ArtifactViewService(
            data_service=self.data_service,
            artifact_store=self.artifact_store,
            document_resolver=self.document_resolver,
            focus_service=self.focus_service,
        )
        self.document_library_service = DocumentLibraryService(
            data_service=self.data_service,
            artifact_store=self.artifact_store,
            document_resolver=self.document_resolver,
        )
        self.artifact_generation_service = ArtifactGenerationService(
            data_service=self.data_service,
            artifact_store=self.artifact_store,
        )
        self.topic_corpus_service = TopicCorpusService(
            data_service=self.data_service,
        )
        self.topic_synthesis_service = TopicSynthesisService(
            session_response_service=self.session_response_service,
        )
        self.library_maintenance_service = LibraryMaintenanceService(
            data_service=self.data_service,
            artifact_store=self.artifact_store,
            topic_corpus_service=self.topic_corpus_service,
        )
        self.research_service = research_service or ResearchService(
            model=self.session_response_service.model,
        )
        self.proposal_queue_service = ProposalQueueService(self.data_service)
        self.reflective_maintenance_service = ReflectiveMaintenanceService(self.data_service)
        self.proposal_application_service = ProposalApplicationService(
            data_service=self.data_service,
            tutor_config_service=self.tutor_config_service,
            proposal_queue_service=self.proposal_queue_service,
        )
        self.recall_service = RecallService(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            tutor_config_service=self.tutor_config_service,
            learner_brief_service=self.learner_brief_service,
        )
        self.reply_composer_service = ReplyComposerService(
            data_service=self.data_service,
            memory_service=self.memory_service,
            session_response_service=self.session_response_service,
            learner_brief_service=self.learner_brief_service,
            focus_service=self.focus_service,
        )
        self.ingest_workflow_service = IngestWorkflowService(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            upload_handler=self.upload_handler,
            artifact_store=self.artifact_store,
            document_resolver=self.document_resolver,
            focus_service=self.focus_service,
        )
        self.learning_workflow_service = LearningWorkflowService(
            data_service=self.data_service,
            memory_service=self.memory_service,
            artifact_store=self.artifact_store,
            explanation_handler=self.explanation_handler,
            study_handler=self.study_handler,
            topic_corpus_service=self.topic_corpus_service,
            document_resolver=self.document_resolver,
            focus_service=self.focus_service,
            learner_brief_service=self.learner_brief_service,
        )
        self.document_answer_service = DocumentAnswerService(
            document_resolver=self.document_resolver,
            learning_workflow_service=self.learning_workflow_service,
            focus_service=self.focus_service,
            reply_composer_service=self.reply_composer_service,
            explanation_handler=self.explanation_handler,
            memory_service=self.memory_service,
        )
        self.self_model_service = self_model_service or SelfModelService(
            data_service=self.data_service,
            tutor_config_service=self.tutor_config_service,
            learner_brief_service=self.learner_brief_service,
            memory_service=self.memory_service,
            research_service=self.research_service,
            proposal_queue_service=self.proposal_queue_service,
            model=self.session_response_service.model,
        )
        self.dreaming_service = dreaming_service or DreamingService(
            data_service=self.data_service,
            tutor_config_service=self.tutor_config_service,
            learner_brief_service=self.learner_brief_service,
            research_service=self.research_service,
            proposal_queue_service=self.proposal_queue_service,
            model=self.session_response_service.model,
        )
        self.observation_service = observation_service or ObservationService(
            data_service=self.data_service,
        )
        self.consolidator_service = ConsolidatorService(
            student_model_store=self.orchestrator.bootstrap_loader.student_model_store,
            student_profile_store=self.orchestrator.bootstrap_loader.student_profile_store,
            observation_service=self.observation_service,
            tutor_config_service=self.tutor_config_service,
            data_service=self.data_service,
        )

        self.state = self._load_conversation_state()
        self.capture_state: Optional[PasteCaptureState] = None

    def startup_messages(self) -> List[str]:
        """Return the initial greeting for this learner session."""
        model = self.orchestrator.bootstrap_loader.load_student_model(self.user_id)
        profile = self.orchestrator.bootstrap_loader.load_student_profile(self.user_id)
        if self.onboarding_flow.needs_onboarding(model, profile):
            return [f"Sofico: {self.onboarding_flow.start(self.user_id)}"]

        name = (
            (profile.identity or {}).get("preferred_form_of_address")
            or (profile.identity or {}).get("learner_name")
            or "there"
        )
        messages = [
            f"Sofico: Welcome back, {name}. You can ask me to explain something, "
            "paste text with /paste, or say what you want to learn."
        ]
        if self.source != "slack":
            messages.extend(self._startup_reflective_update_offer())
        return messages

    def prompt(self) -> str:
        """Prompt depends on whether we are collecting a multi-line paste buffer."""
        return "" if self.capture_state else "You: "

    def start_manual_paste(self) -> List[str]:
        """Manually enter buffered paste mode from the transport layer."""
        return self._start_capture(
            intent=self.ingest_workflow_service.infer_capture_intent(""),
            source_request="",
        )

    def register_external_ingest_result(
        self,
        ingest_result: Optional[dict],
        source_message: str = "",
        requested_followup: Optional[str] = None,
    ) -> List[str]:
        """Record an ingest result produced by a transport-specific file upload.

        Slack file extraction is transport-specific, but the resulting document
        state should still flow through the shared session controller.
        """
        outcome = self.ingest_workflow_service.outcome_from_ingest_result(
            user_id=self.user_id,
            ingest_result=ingest_result,
            source_message=source_message,
            requested_followup=requested_followup,
        )
        self._apply_ingest_outcome(outcome)
        self._persist_conversation_state()
        if outcome.continue_topic:
            bootstrap = self.orchestrator.bootstrap_loader.load_context(self.user_id)
            explanation = self.learning_workflow_service.start_explanation_for_topic(
                user_id=self.user_id,
                topic=outcome.continue_topic,
                bootstrap=bootstrap,
            )
            self._apply_execution_state(explanation.state_delta)
            return self._render_executor_messages(explanation.messages)
        return []

    def ingest_text(
        self,
        text: str,
        *,
        topic_hint: Optional[str] = None,
        user_instructions: Optional[str] = None,
        source_label: str = "pasted material",
    ) -> List[str]:
        """Process pasted text through the shared upload/document pipeline.

        This keeps the new Streamlit surface thin: the transport supplies text,
        the controller runs the real Sofico ingest machinery and persists the
        same artifacts/notes/questions the Slack path would have produced.
        """
        cleaned = str(text or "").strip()
        if not cleaned:
            return self._render_sofico_messages(["There wasn't any material to ingest."])

        outputs: List[str] = []

        def say(message: str) -> None:
            clean = self._strip_transport_prefix(str(message or "").strip())
            if not clean:
                return
            outputs.append(clean)
            self.memory_service.add_message(self.user_id, "assistant", clean)

        self.memory_service.add_message(self.user_id, "user", f"[ingest] {source_label}".strip())
        self.upload_handler.process_text(
            cleaned,
            self.user_id,
            say,
            topic_hint=topic_hint,
            user_instructions=user_instructions,
        )
        self.state.metadata["stored_messages"] = self.memory_service.get_history(self.user_id)
        self.state.metadata["active_workflows"] = self._active_workflow_context()
        self._persist_conversation_state()
        if not outputs:
            outputs.append("I processed that material, but I didn't get a visible ingest result back.")
        return self._render_sofico_messages(outputs)

    def ingest_file_bytes(
        self,
        *,
        file_name: str,
        content: bytes,
        topic_hint: Optional[str] = None,
        user_instructions: Optional[str] = None,
    ) -> List[str]:
        """Extract text from an uploaded file, then route it through ingest_text."""
        try:
            extracted = self.upload_handler.extractor.extract_from_upload(file_name, content)
        except Exception as exc:
            return self._render_sofico_messages(
                [f"I couldn't extract text from `{file_name}`. Runtime error: {exc}"]
            )
        return self.ingest_text(
            extracted,
            topic_hint=topic_hint,
            user_instructions=user_instructions,
            source_label=file_name,
        )

    def update_user_model_profile(self) -> List[str]:
        """Fold pending observations and medium-memory evidence into learner files."""
        outcome = self.consolidator_service.consolidate(self.user_id)
        pending_count = int(outcome.get("pending_count", 0) or 0)
        applied_count = int(outcome.get("applied_count", 0) or 0)
        sections = list(outcome.get("sections_touched", []) or [])

        if pending_count == 0 and applied_count == 0 and not sections:
            return self._render_sofico_messages(
                ["I don't have any pending learner-model evidence to fold in right now."]
            )

        lines = ["User Model / Profile Update"]
        lines.append(f"- pending observations seen: {pending_count}")
        lines.append(f"- applied updates: {applied_count}")
        if sections:
            lines.append("- sections touched: " + ", ".join(sections))
        if applied_count == 0 and sections:
            lines.append("- I mostly refreshed existing structure or style guidance; no new canonical entries were added.")
        return self._render_sofico_messages(["\n".join(lines)])

    def collect_reflective_updates(self, prefer_unseen: bool = True) -> Dict[str, Optional[dict]]:
        """Gather weekly/self/dream updates for the current learner.

        This is the controller-level clipboard for Playground updates. It keeps
        the transport thin: the controller decides what exists, the adapter only
        chooses how to show it.
        """
        weekly = None
        if prefer_unseen and hasattr(self.memory_service, "get_latest_unseen_weekly_report"):
            weekly = self.memory_service.get_latest_unseen_weekly_report(self.user_id)
        if weekly is None and hasattr(self.memory_service, "get_latest_weekly_report"):
            weekly = self.memory_service.get_latest_weekly_report(self.user_id)

        self_entry = None
        if prefer_unseen and hasattr(self.self_model_service, "get_latest_unseen_entry"):
            self_entry = self.self_model_service.get_latest_unseen_entry(self.user_id)
        if self_entry is None and hasattr(self.self_model_service, "get_current_entry"):
            self_entry = self.self_model_service.get_current_entry(self.user_id)

        dream_entry = None
        if prefer_unseen and hasattr(self.dreaming_service, "get_latest_unseen_entry"):
            dream_entry = self.dreaming_service.get_latest_unseen_entry(self.user_id)
        if dream_entry is None and hasattr(self.dreaming_service, "get_current_entry"):
            dream_entry = self.dreaming_service.get_current_entry(self.user_id)

        return {
            "weekly_report": weekly,
            "self_model": self_entry,
            "dreaming": dream_entry,
        }

    def list_pending_proposals(self) -> List[dict]:
        """Return pending reflective proposals, newest first."""
        return list(self.proposal_queue_service.list_proposals(self.user_id, status="pending"))

    def show_pending_proposals(self) -> List[str]:
        """Render pending reflective proposals for human review."""
        proposals = self.list_pending_proposals()
        if not proposals:
            return self._render_sofico_messages(["There are no pending reflective proposals right now."])

        lines = ["Pending Reflective Proposals"]
        for proposal in proposals[:8]:
            lines.append(
                f"- {proposal.get('proposal_id', '')} | {proposal.get('created_at', '')} | "
                f"{proposal.get('kind', '')} -> {proposal.get('target_file', '')}.{proposal.get('section', '')}"
            )
            lines.append(f"  - {proposal.get('summary', '')}")
            rationale = str(proposal.get("rationale", "") or "").strip()
            if rationale:
                lines.append(f"  - why: {rationale}")
        lines.append("Use `/approve <id>` or `/reject <id>`.")
        return self._render_sofico_messages(["\n".join(lines)])

    def approve_reflective_proposal(self, proposal_id: str) -> List[str]:
        """Approve one pending reflective proposal and apply it immediately."""
        outcome = self.proposal_application_service.approve(self.user_id, proposal_id)
        return self._render_sofico_messages([outcome["message"]])

    def reject_reflective_proposal(self, proposal_id: str) -> List[str]:
        """Reject one pending reflective proposal."""
        outcome = self.proposal_application_service.reject(self.user_id, proposal_id)
        return self._render_sofico_messages([outcome["message"]])

    def show_reflective_maintenance(self) -> List[str]:
        """Render the reflective maintenance notebook for this learner."""
        state = self.reflective_maintenance_service.summary(self.user_id)
        lines = ["Reflective Maintenance"]
        last_runs = dict(state.get("last_runs", {}) or {})
        if last_runs:
            lines.append("Last runs:")
            for key, value in last_runs.items():
                lines.append(f"- {key}: {value}")
        last_results = dict(state.get("last_results", {}) or {})
        if last_results:
            lines.append("Last results:")
            for key, value in last_results.items():
                lines.append(f"- {key}: {value}")
        last_failures = dict(state.get("last_failures", {}) or {})
        if last_failures:
            lines.append("Last failures:")
            for key, value in last_failures.items():
                lines.append(f"- {key}: {value}")
        return self._render_sofico_messages(["\n".join(lines)])

    def render_reflective_updates(self, prefer_unseen: bool = True, mark_seen: bool = True) -> List[str]:
        """Render one compact bundle of weekly, self, and dream updates."""
        updates = self.collect_reflective_updates(prefer_unseen=prefer_unseen)
        outputs = self._render_update_bundle(updates)
        if mark_seen:
            self._mark_update_bundle_seen(updates)
        return outputs

    def show_self_insight(self, prefer_unseen: bool = True, mark_seen: bool = True) -> List[str]:
        """Render the latest self-model entry for this learner."""
        entry = None
        if prefer_unseen and hasattr(self.self_model_service, "get_latest_unseen_entry"):
            entry = self.self_model_service.get_latest_unseen_entry(self.user_id)
        if entry is None and hasattr(self.self_model_service, "get_current_entry"):
            entry = self.self_model_service.get_current_entry(self.user_id)
        if not entry:
            return self._render_sofico_messages(["I don't have a self-insight entry yet."])
        if mark_seen and entry.get("entry_id"):
            self.self_model_service.mark_seen(self.user_id, str(entry.get("entry_id", "") or ""))
        return self._render_sofico_messages([self._format_self_model_update(entry)])

    def show_dream_insight(self, prefer_unseen: bool = True, mark_seen: bool = True) -> List[str]:
        """Render the latest dreaming entry for this learner."""
        entry = None
        if prefer_unseen and hasattr(self.dreaming_service, "get_latest_unseen_entry"):
            entry = self.dreaming_service.get_latest_unseen_entry(self.user_id)
        if entry is None and hasattr(self.dreaming_service, "get_current_entry"):
            entry = self.dreaming_service.get_current_entry(self.user_id)
        if not entry:
            return self._render_sofico_messages(["I don't have a dream-insight entry yet."])
        if mark_seen and entry.get("entry_id"):
            self.dreaming_service.mark_seen(self.user_id, str(entry.get("entry_id", "") or ""))
        return self._render_sofico_messages([self._format_dreaming_update(entry)])

    def generate_self_insight(self) -> List[str]:
        """Generate one self-model entry immediately and render it."""
        entry = self.self_model_service.generate_and_save(self.user_id)
        if not entry:
            return self._render_sofico_messages(
                ["I couldn't generate a self-insight yet because there isn't enough reflective material."]
            )
        if entry.get("entry_id"):
            self.self_model_service.mark_seen(self.user_id, str(entry.get("entry_id", "") or ""))
        return self._render_sofico_messages([self._format_self_model_update(entry)])

    def generate_dream_insight(self) -> List[str]:
        """Generate one dreaming entry immediately and render it."""
        entry = self.dreaming_service.generate_and_save(self.user_id)
        if not entry:
            return self._render_sofico_messages(
                ["I couldn't generate a dream-insight yet because there isn't enough material to recombine."]
            )
        if entry.get("entry_id"):
            self.dreaming_service.mark_seen(self.user_id, str(entry.get("entry_id", "") or ""))
        return self._render_sofico_messages([self._format_dreaming_update(entry)])

    def generate_reflective_updates(self) -> List[str]:
        """Generate both self and dream updates immediately and render what exists."""
        outputs: List[str] = []
        self_entry = self.self_model_service.generate_and_save(self.user_id)
        dream_entry = self.dreaming_service.generate_and_save(self.user_id)
        if self_entry:
            if self_entry.get("entry_id"):
                self.self_model_service.mark_seen(self.user_id, str(self_entry.get("entry_id", "") or ""))
            outputs.append(self._format_self_model_update(self_entry))
        if dream_entry:
            if dream_entry.get("entry_id"):
                self.dreaming_service.mark_seen(self.user_id, str(dream_entry.get("entry_id", "") or ""))
            outputs.append(self._format_dreaming_update(dream_entry))
        if not outputs:
            outputs.append("I couldn't generate reflective updates yet because there isn't enough material.")
        return self._render_sofico_messages(outputs)

    def handle_input(self, raw_input_text: str) -> List[str]:
        """Process one user input and return transport-ready output lines."""
        user_input = raw_input_text.strip()

        if self.capture_state:
            if user_input.lower() in {"end", "done", "finish", "process now"}:
                return self._finalize_capture()
            if user_input.lower() in {"/cancel", "cancel"}:
                self.capture_state = None
                return ["Sofico: Okay. I cleared the current paste buffer."]
            self.capture_state.lines.append(raw_input_text)
            return []

        if self.source != "slack":
            reflective_outputs = self._handle_reflective_command(user_input)
            if reflective_outputs is not None:
                return reflective_outputs

        # Intercept before TurnInterpreter when a batch confirmation is pending.
        if self.state.metadata.get("pending_batch_ops"):
            lowered = user_input.lower().strip()
            if self._is_batch_confirmation(lowered):
                self.memory_service.add_message(self.user_id, "user", user_input)
                results = self._execute_pending_batch_ops()
                self.state.metadata["stored_messages"] = self.memory_service.get_history(self.user_id)
                self._persist_conversation_state()
                return results
            if self._is_batch_cancellation(lowered):
                self.memory_service.add_message(self.user_id, "user", user_input)
                self.state.metadata.pop("pending_batch_ops", None)
                self._persist_conversation_state()
                msg = "Got it — I've cancelled those pending changes."
                self.memory_service.add_message(self.user_id, "assistant", msg)
                return [f"Sofico: {msg}"]

        self.memory_service.check_timeout(self.user_id)
        self.memory_service.add_message(self.user_id, "user", user_input)

        turn = TurnContext(
            user_id=self.user_id,
            message=user_input,
            normalized_message=user_input.lower(),
            source=self.source,
        )
        self.state.metadata["stored_messages"] = self.memory_service.get_history(self.user_id)
        self.state.metadata["active_workflows"] = self._active_workflow_context()
        bootstrap = self.orchestrator.bootstrap_loader.load_context(self.user_id)
        if not self.onboarding_flow.needs_onboarding(
            bootstrap.student_model,
            bootstrap.student_profile,
        ):
            self.onboarding_flow.clear(self.user_id)

        executor_context = self._build_executor_context(turn, bootstrap)
        execution = self.orchestrator.run_turn(turn, self.state, executor_context)
        self._apply_execution_state(execution.state_delta)

        if not execution.messages_recorded:
            for message in execution.messages:
                clean = self._strip_transport_prefix(message)
                if clean:
                    self.memory_service.add_message(self.user_id, "assistant", clean)

        self.state.metadata["stored_messages"] = self.memory_service.get_history(self.user_id)
        self.state.metadata["active_workflows"] = self._active_workflow_context()
        self._persist_conversation_state()

        outputs = [f"[capability] {execution.capability}"] if self.include_debug else []
        outputs.extend(self._render_executor_messages(execution.messages))
        outputs.extend(execution.extra_outputs)

        self._fire_observer_async(user_input, execution.messages)
        return outputs

    def _fire_observer_async(self, user_message: str, assistant_messages: List[str]) -> None:
        """Run the per-turn observer in a daemon thread so it never blocks the reply.

        Failures are logged but never propagate — observation is best-effort.
        """
        message = (user_message or "").strip()
        if not message:
            return
        joined_reply = "\n\n".join(
            self._strip_transport_prefix(msg) for msg in (assistant_messages or []) if msg
        )

        def _run():
            try:
                self.observation_service.observe(
                    user_id=self.user_id,
                    user_message=message,
                    assistant_reply=joined_reply,
                )
            except Exception as exc:
                logger.warning(f"observation_service failed: {exc}")

        threading.Thread(target=_run, daemon=True, name="sofico-observer").start()

    def _build_executor_context(
        self,
        turn: TurnContext,
        bootstrap: OrchestratorBootstrapContext,
    ) -> ExecutorContext:
        """Assemble the per-turn executor context for the agent loop."""
        return ExecutorContext(
            turn=turn,
            state=self.state,
            bootstrap=bootstrap,
            active_workflows=self._active_workflow_context(),
            data_service=self.data_service,
            memory_service=self.memory_service,
            session_response_service=self.session_response_service,
            artifact_store=self.artifact_store,
            onboarding_flow=self.onboarding_flow,
            upload_handler=self.upload_handler,
            explanation_handler=self.explanation_handler,
            study_handler=self.study_handler,
            progress_handler=self.progress_handler,
            curriculum_handler=self.curriculum_handler,
            document_resolver_service=self.document_resolver,
            document_answer_service=self.document_answer_service,
            document_library_service=self.document_library_service,
            artifact_view_service=self.artifact_view_service,
            artifact_generation_service=self.artifact_generation_service,
            research_service=self.research_service,
            topic_corpus_service=self.topic_corpus_service,
            topic_synthesis_service=self.topic_synthesis_service,
            library_maintenance_service=self.library_maintenance_service,
            recall_service=self.recall_service,
            reply_composer_service=self.reply_composer_service,
            ingest_workflow_service=self.ingest_workflow_service,
            learning_workflow_service=self.learning_workflow_service,
            focus_service=self.focus_service,
            learner_brief_service=self.learner_brief_service,
            tutor_config_service=self.tutor_config_service,
            self_model_service=self.self_model_service,
            dreaming_service=self.dreaming_service,
            proposal_queue_service=self.proposal_queue_service,
            proposal_application_service=self.proposal_application_service,
            reflective_maintenance_service=self.reflective_maintenance_service,
            controller=self,
            hooks=self._build_controller_hooks(),
        )

    def _apply_execution_state(self, state_delta: Dict[str, Any]):
        """Apply executor-supplied focus/activity updates in one standard place."""
        if not state_delta:
            return

        if state_delta.get("clear_learning_modes"):
            self._clear_active_learning_modes()

        focus_payload = state_delta.get("focus")
        if isinstance(focus_payload, dict) and focus_payload:
            self.state.current_focus = self._focus_from_dict(focus_payload)

        activity_payload = state_delta.get("activity")
        if isinstance(activity_payload, dict) and activity_payload:
            self.focus_service.apply_activity_metadata(
                self.state.metadata,
                kind=str(activity_payload.get("kind") or "").strip(),
                summary=str(activity_payload.get("summary") or "").strip(),
                topic=str(activity_payload.get("topic") or "").strip(),
            )

        # BatchConfirmExecutor parks operations here; session controller executes on confirmation.
        pending_ops = state_delta.get("pending_batch_ops")
        if pending_ops is not None:
            self.state.metadata["pending_batch_ops"] = list(pending_ops)
            self._persist_conversation_state()

    def _apply_focus(self, focus: Optional[CurrentFocus], persist: bool = True) -> None:
        """Install a new current focus object in state."""
        if not focus:
            return
        self.state.current_focus = focus
        if persist:
            self._persist_conversation_state()

    def _record_activity(self, kind: str, summary: str, topic: str = "", persist: bool = True) -> None:
        """Store one recent-activity breadcrumb using priority protection."""
        changed = self.focus_service.apply_activity_metadata(
            self.state.metadata,
            kind=kind,
            summary=summary,
            topic=topic,
        )
        if changed and persist:
            self._persist_conversation_state()

    def _render_sofico_messages(self, messages: List[str]) -> List[str]:
        """Apply the transport prefix expected by the CLI/Slack shell."""
        return [f"Sofico: {message}" for message in messages]

    def _apply_ingest_outcome(self, outcome: IngestWorkflowOutcome) -> None:
        """Apply state/metadata changes produced by the ingest workflow service."""
        if outcome.ingest_result is not None:
            self.state.metadata["last_ingest_result"] = outcome.ingest_result

        if outcome.pending_followup_update:
            self.state.metadata["pending_ingest_followup"] = outcome.pending_followup_update
        elif outcome.clear_pending_followup:
            self.state.metadata.pop("pending_ingest_followup", None)

        if outcome.focus_change:
            if outcome.focus_change.clear_learning_modes:
                self._clear_active_learning_modes()
            self._apply_focus(outcome.focus_change.focus, persist=False)
            if outcome.focus_change.activity:
                self._record_activity(
                    kind=str(outcome.focus_change.activity.get("kind") or "").strip(),
                    summary=str(outcome.focus_change.activity.get("summary") or "").strip(),
                    topic=str(outcome.focus_change.activity.get("topic") or "").strip(),
                    persist=False,
                )

    def _build_controller_hooks(self) -> ControllerHooks:
        """Expose controller helpers without leaking transport formatting."""
        return ControllerHooks(
            start_capture=lambda intent, source_request, initial_lines=None: self._strip_transport_prefixes(
                self._start_capture(intent, source_request, initial_lines)
            ),
            execute_ingest=lambda user_input, requested_followup=None: self._strip_transport_prefixes(
                self._execute_ingest(user_input, requested_followup=requested_followup)
            ),
            handle_pending_ingest_confirmation=lambda user_input: self._strip_transport_prefixes(
                self._handle_pending_ingest_confirmation(user_input)
            ),
            refresh_focus_from_message=self._refresh_focus_from_message,
            save_student_model=lambda model: self.orchestrator.bootstrap_loader.save_student_model(
                self.user_id, model
            ),
            save_student_profile=lambda profile: self.orchestrator.bootstrap_loader.save_student_profile(
                self.user_id, profile
            ),
        )

    def _render_executor_messages(self, messages: List[str]) -> List[str]:
        """Render raw executor messages into transport-ready output lines."""
        return [self._render_assistant_message(message) for message in messages if message]

    def _render_assistant_message(self, message: str) -> str:
        """Apply the local harness label only when needed."""
        if not message:
            return ""
        if message.startswith("Sofico: ") or message.startswith("---"):
            return message
        return f"Sofico: {message}"

    def _startup_reflective_update_offer(self) -> List[str]:
        """Offer unseen reflective updates once per startup in non-Slack controllers.

        This is a generated sticky note, not a second memory store. The real
        files remain the library; this helper just puts the right books on the
        desk when the session opens.
        """
        updates = self._collect_offerable_updates()
        labels: List[str] = []
        if updates.get("weekly_report"):
            labels.append("your weekly report")
        if updates.get("self_model"):
            labels.append("a self-insight")
        if updates.get("dreaming"):
            labels.append("a dream insight")
        pending_proposals = self.proposal_queue_service.pending_count(self.user_id)
        if pending_proposals:
            labels.append(f"{pending_proposals} pending proposal{'s' if pending_proposals != 1 else ''}")
        if not labels:
            return []

        self._mark_update_bundle_offered(updates)
        joined = ", ".join(labels[:-1]) + (f", and {labels[-1]}" if len(labels) > 1 else labels[0])
        return [
            f"Sofico: I have {joined} from while you were away. "
            "Use `/updates` to see weekly/self/dream items, `/proposals` to review pending changes, "
            "`/self` for the self insight, `/dream` for the dream insight, `/maintenance` to inspect the maintenance log, "
            "or `/generate-updates` to force a fresh reflective pass."
        ]

    def _strip_transport_prefixes(self, messages: List[str]) -> List[str]:
        """Remove local harness prefixes from helper outputs."""
        return [self._strip_transport_prefix(message) for message in messages if message]

    def _strip_transport_prefix(self, message: str) -> str:
        """Normalize one helper output into raw assistant text."""
        if not message:
            return ""
        return message[len("Sofico: "):] if message.startswith("Sofico: ") else message

    def _collect_offerable_updates(self) -> Dict[str, Optional[dict]]:
        """Return unseen updates that have not already been offered to the learner."""
        updates = self.collect_reflective_updates(prefer_unseen=True)
        weekly = updates.get("weekly_report")
        self_entry = updates.get("self_model")
        dream_entry = updates.get("dreaming")
        return {
            "weekly_report": (
                weekly
                if weekly and not weekly.get("seen_at") and not weekly.get("dismissed_at") and not weekly.get("offered_at")
                else None
            ),
            "self_model": (
                self_entry
                if self_entry
                and not self_entry.get("seen_at")
                and not self_entry.get("dismissed_at")
                and not self_entry.get("offered_at")
                else None
            ),
            "dreaming": (
                dream_entry
                if dream_entry
                and not dream_entry.get("seen_at")
                and not dream_entry.get("dismissed_at")
                and not dream_entry.get("offered_at")
                else None
            ),
        }

    def _mark_update_bundle_offered(self, updates: Dict[str, Optional[dict]]) -> None:
        """Mark bundled updates as offered so startup does not nag repeatedly."""
        weekly = updates.get("weekly_report") or {}
        report_id = str(weekly.get("report_id", "") or "")
        if report_id:
            self.memory_service.mark_weekly_report_offered(self.user_id, report_id)

        self_entry = updates.get("self_model") or {}
        self_entry_id = str(self_entry.get("entry_id", "") or "")
        if self_entry_id:
            self.self_model_service.mark_offered(self.user_id, self_entry_id)

        dream_entry = updates.get("dreaming") or {}
        dream_entry_id = str(dream_entry.get("entry_id", "") or "")
        if dream_entry_id:
            self.dreaming_service.mark_offered(self.user_id, dream_entry_id)

    def _mark_update_bundle_seen(self, updates: Dict[str, Optional[dict]]) -> None:
        """Mark displayed updates as seen after an explicit show/generate action."""
        weekly = updates.get("weekly_report") or {}
        report_id = str(weekly.get("report_id", "") or "")
        if report_id and not weekly.get("seen_at"):
            self.memory_service.mark_weekly_report_seen(self.user_id, report_id)

        self_entry = updates.get("self_model") or {}
        self_entry_id = str(self_entry.get("entry_id", "") or "")
        if self_entry_id and not self_entry.get("seen_at"):
            self.self_model_service.mark_seen(self.user_id, self_entry_id)

        dream_entry = updates.get("dreaming") or {}
        dream_entry_id = str(dream_entry.get("entry_id", "") or "")
        if dream_entry_id and not dream_entry.get("seen_at"):
            self.dreaming_service.mark_seen(self.user_id, dream_entry_id)

    def _render_update_bundle(self, updates: Dict[str, Optional[dict]]) -> List[str]:
        """Render a collected weekly/self/dream bundle into assistant messages."""
        outputs: List[str] = []
        weekly = updates.get("weekly_report") or {}
        report = str(weekly.get("report", "") or "").strip()
        if report:
            outputs.append(report)

        self_entry = updates.get("self_model")
        if self_entry:
            outputs.append(self._format_self_model_update(self_entry))

        dream_entry = updates.get("dreaming")
        if dream_entry:
            outputs.append(self._format_dreaming_update(dream_entry))

        if not outputs:
            outputs.append("I don't have any stored weekly, self, or dream updates yet.")
        return self._render_sofico_messages(outputs)

    def _format_self_model_update(self, entry: dict) -> str:
        """Format one self-model entry for the controller surface."""
        lines = ["Self Insight"]
        summary = str(entry.get("summary", "") or "").strip()
        if summary:
            lines.append(summary)

        growth = list(entry.get("student_growth_hypotheses", []) or [])
        if growth:
            lines.append("What might help you grow next:")
            lines.extend(f"- {item}" for item in growth[:3])

        questions = list(entry.get("open_questions", []) or [])
        if questions:
            lines.append("Questions I'm holding:")
            lines.extend(f"- {item}" for item in questions[:2])

        learner_updates = list(entry.get("candidate_learner_model_updates", []) or [])
        if learner_updates:
            lines.append("Possible learner-model updates:")
            for item in learner_updates[:2]:
                if not item.get("summary"):
                    continue
                target = f"{item.get('target_file', '')}.{item.get('section', '')}".strip(".")
                lines.append(f"- {item.get('summary', '')}" + (f" -> {target}" if target else ""))

        traits = list(entry.get("proposed_trait_adjustments", []) or [])
        if traits:
            lines.append("Trait changes I'm considering:")
            for item in traits[:2]:
                lines.append(
                    f"- {item.get('trait', '')}: {item.get('current_value', 0)} -> "
                    f"{item.get('proposed_value', 0)} ({item.get('perspective', 'candidate')})"
                )
                rationale = str(item.get("rationale", "") or "").strip()
                if rationale:
                    lines.append(f"  - why: {rationale}")

        followups = list(entry.get("research_followups", []) or [])
        if followups:
            lines.append("What shifted after search:")
            for item in followups[:1]:
                result_summary = str(item.get("result_summary", "") or "").strip()
                if result_summary:
                    lines.append(f"- {result_summary}")

        return "\n".join(lines).strip()

    def _format_dreaming_update(self, entry: dict) -> str:
        """Format one dreaming entry for the controller surface."""
        lines = ["Dream Insight"]
        summary = str(entry.get("summary", "") or "").strip()
        if summary:
            lines.append(summary)

        patterns = list(entry.get("recent_patterns", []) or [])
        if patterns:
            lines.append("Patterns I keep noticing:")
            lines.extend(f"- {item}" for item in patterns[:3])

        questions = list(entry.get("open_questions", []) or [])
        if questions:
            lines.append("Questions left glowing:")
            lines.extend(f"- {item}" for item in questions[:2])

        bridges = list(entry.get("forced_bridges", []) or [])
        if bridges:
            first = bridges[0]
            left = str(first.get("left", "") or "").strip()
            right = str(first.get("right", "") or "").strip()
            connection = str(first.get("connection", "") or "").strip()
            if left or right or connection:
                lines.append("One strange bridge:")
                lines.append(f"- {left} <-> {right}: {connection}".strip())

        learner_updates = list(entry.get("candidate_learner_model_updates", []) or [])
        if learner_updates:
            lines.append("Possible learner-model updates:")
            for item in learner_updates[:2]:
                if not item.get("summary"):
                    continue
                target = f"{item.get('target_file', '')}.{item.get('section', '')}".strip(".")
                lines.append(f"- {item.get('summary', '')}" + (f" -> {target}" if target else ""))

        followups = list(entry.get("research_followups", []) or [])
        if followups:
            lines.append("What changed after dreaming research:")
            for item in followups[:1]:
                result_summary = str(item.get("result_summary", "") or "").strip()
                if result_summary:
                    lines.append(f"- {result_summary}")

        return "\n".join(lines).strip()

    def _handle_reflective_command(self, user_input: str) -> Optional[List[str]]:
        """Handle explicit non-Slack controller commands for Playground reflection."""
        normalized = user_input.lower().strip()
        raw = user_input.strip()

        if normalized in {"/updates", "/show-updates"}:
            return self.render_reflective_updates(prefer_unseen=True, mark_seen=True)
        if normalized in {"/self", "/show-self"}:
            return self.show_self_insight(prefer_unseen=True, mark_seen=True)
        if normalized in {"/dream", "/show-dream"}:
            return self.show_dream_insight(prefer_unseen=True, mark_seen=True)
        if normalized in {"/proposals", "/show-proposals"}:
            return self.show_pending_proposals()
        if normalized in {"/maintenance", "/show-maintenance"}:
            return self.show_reflective_maintenance()
        if normalized in {"/generate-self", "/reflect"}:
            return self.generate_self_insight()
        if normalized in {"/generate-dream", "/dream-now"}:
            return self.generate_dream_insight()
        if normalized in {"/generate-updates", "/reflect-all"}:
            return self.generate_reflective_updates()
        if normalized.startswith("/approve "):
            proposal_id = raw.split(maxsplit=1)[1].strip()
            return self.approve_reflective_proposal(proposal_id)
        if normalized == "/approve":
            return self._render_sofico_messages(["Use `/approve <proposal_id>`."])
        if normalized.startswith("/reject "):
            proposal_id = raw.split(maxsplit=1)[1].strip()
            return self.reject_reflective_proposal(proposal_id)
        if normalized == "/reject":
            return self._render_sofico_messages(["Use `/reject <proposal_id>`."])
        return None

    def _active_workflow_context(self) -> Dict[str, Any]:
        """Expose controller-owned workflow state to the context engine."""
        curriculum_active = self.curriculum_handler.is_active(self.user_id)
        curriculum = self.curriculum_handler.active_curricula.get(self.user_id, {})
        explanation = self.explanation_handler.active_explanations.get(self.user_id, {})
        review = self.study_handler.active_sessions.get(self.user_id, {})
        review_questions = review.get("questions", []) if isinstance(review, dict) else []
        review_index = int(review.get("current_index", 0) or 0) if isinstance(review, dict) else 0
        review_topic = ""
        if review_questions and review_index < len(review_questions):
            review_topic = review_questions[review_index].get("topic", "")

        return {
            "onboarding_active": self.onboarding_flow.is_active(self.user_id),
            "pending_upload": self.upload_handler.has_pending(self.user_id),
            "curriculum_active": curriculum_active,
            "curriculum_subject": curriculum.get("subject", ""),
            "explanation_active": self.explanation_handler.is_active(self.user_id),
            "explanation_topic": explanation.get("topic", ""),
            "review_active": self.user_id in self.study_handler.active_sessions,
            "review_topic": review_topic,
            "review_scope_type": review.get("scope_type", "") if isinstance(review, dict) else "",
            "review_scope_label": review.get("scope_label", "") if isinstance(review, dict) else "",
            "review_question_index": review_index,
            "review_question_count": len(review_questions),
            "capture_active": bool(self.capture_state),
        }

    def _clear_active_learning_modes(self):
        """Clear stale quiz/explanation modes when new material becomes the focus."""
        if self.explanation_handler.is_active(self.user_id):
            self.explanation_handler.cancel(self.user_id)
        if self.user_id in self.study_handler.active_sessions:
            self.study_handler.cancel_session(self.user_id)

    def _execute_ingest(self, user_input: str, requested_followup: Optional[str] = None) -> List[str]:
        """Run pasted-text ingestion through the existing upload pipeline."""
        outcome = self.ingest_workflow_service.execute_ingest(
            user_id=self.user_id,
            user_input=user_input,
            requested_followup=requested_followup,
        )
        self._apply_ingest_outcome(outcome)
        for message in outcome.messages:
            self.memory_service.add_message(self.user_id, "assistant", message)
        rendered = self._render_sofico_messages(outcome.messages)
        if outcome.continue_topic:
            bootstrap = self.orchestrator.bootstrap_loader.load_context(self.user_id)
            explanation = self.learning_workflow_service.start_explanation_for_topic(
                user_id=self.user_id,
                topic=outcome.continue_topic,
                bootstrap=bootstrap,
            )
            self._apply_execution_state(explanation.state_delta)
            rendered.extend(self._render_executor_messages(explanation.messages))
        return rendered

    def _start_capture(
        self,
        intent: str,
        source_request: str,
        initial_lines: Optional[List[str]] = None,
    ) -> List[str]:
        """Start buffered multi-line paste capture."""
        self.capture_state = PasteCaptureState(
            intent=intent,
            source_request=source_request,
            lines=list(initial_lines or []),
        )
        return [
            "Sofico: Paste the full text below. I’ll keep collecting it into one buffer.\n"
            "Type END, done, finish, or process now on its own line when you're done, or /cancel to abort."
        ]

    def _finalize_capture(self) -> List[str]:
        """Process the current capture buffer once the learner finishes pasting."""
        capture = self.capture_state
        self.capture_state = None
        if not capture:
            return []

        outcome = self.ingest_workflow_service.finalize_capture(
            user_id=self.user_id,
            capture_intent=capture.intent,
            source_request=capture.source_request,
            lines=capture.lines,
        )
        self._apply_ingest_outcome(outcome)
        self._persist_conversation_state()
        for message in outcome.messages:
            self.memory_service.add_message(self.user_id, "assistant", message)
        rendered = self._render_sofico_messages(outcome.messages)
        if outcome.continue_topic:
            bootstrap = self.orchestrator.bootstrap_loader.load_context(self.user_id)
            explanation = self.learning_workflow_service.start_explanation_for_topic(
                user_id=self.user_id,
                topic=outcome.continue_topic,
                bootstrap=bootstrap,
            )
            self._apply_execution_state(explanation.state_delta)
            rendered.extend(self._render_executor_messages(explanation.messages))
        return rendered

    def _refresh_focus_from_message(self, user_input: str):
        """Keep focus aligned with the latest named topic in natural conversation."""
        focus = self.focus_service.refresh_focus_from_message(
            user_id=self.user_id,
            user_input=user_input,
            current_focus=self.state.current_focus,
        )
        self._apply_focus(focus)

    def _now_iso(self) -> str:
        """Timestamp helper for focus updates."""
        return datetime.now().isoformat(timespec="seconds")

    def _is_batch_confirmation(self, lowered: str) -> bool:
        """Return True when the learner confirms a pending batch of operations."""
        confirm_words = {"yes", "y", "yeah", "yep", "sure", "ok", "okay", "go", "go ahead", "do it", "proceed", "confirm", "all good", "correct", "that's right", "thats right", "sounds good"}
        return lowered in confirm_words or lowered.startswith(("yes ", "go ahead"))

    def _is_batch_cancellation(self, lowered: str) -> bool:
        """Return True when the learner cancels a pending batch of operations."""
        cancel_words = {"no", "n", "cancel", "stop", "abort", "never mind", "nevermind", "nope", "don't", "dont"}
        return lowered in cancel_words or lowered.startswith("no ")

    def _execute_pending_batch_ops(self) -> List[str]:
        """Execute each stored operation in order and return all result messages."""
        ops = list(self.state.metadata.pop("pending_batch_ops", []))
        outputs: List[str] = []
        for op in ops:
            capability = str(op.get("capability", ""))
            try:
                if capability == "move_document":
                    result = self.document_library_service.move_document(
                        user_id=self.user_id,
                        user_input="",
                        current_focus=self.state.current_focus,
                        target=op,
                    )
                    if result.get("state_delta"):
                        self._apply_execution_state(result["state_delta"])
                elif capability == "rename_document":
                    result = self.document_library_service.rename_document(
                        user_id=self.user_id,
                        user_input="",
                        current_focus=self.state.current_focus,
                        target=op,
                    )
                    if result.get("state_delta"):
                        self._apply_execution_state(result["state_delta"])
                elif capability == "delete_topic":
                    result = self.document_library_service.delete_topic(
                        user_id=self.user_id,
                        topic=str(op.get("topic") or "").strip(),
                    )
                else:
                    # BatchConfirmExecutor already filtered non-document ops, so this
                    # branch is defensive — silently skip rather than expose internal
                    # capability names to the learner.
                    continue
                msg = result.get("message") or ""
            except Exception as exc:
                msg = f"Something went wrong with that operation: {exc}"
            if msg:
                outputs.append(f"Sofico: {msg}")
                self.memory_service.add_message(self.user_id, "assistant", msg)
        return outputs or ["Sofico: Done — all changes applied."]

    def _handle_pending_ingest_confirmation(self, user_input: str) -> List[str]:
        """Continue an upload workflow that is waiting on folder/topic confirmation."""
        outcome = self.ingest_workflow_service.handle_pending_confirmation(
            user_id=self.user_id,
            user_input=user_input,
            current_focus=self.state.current_focus,
            pending_followup=str(self.state.metadata.get("pending_ingest_followup", "") or ""),
        )
        self._apply_ingest_outcome(outcome)
        if outcome.pending_followup_update or outcome.clear_pending_followup or outcome.focus_change:
            self._persist_conversation_state()
        for message in outcome.messages:
            self.memory_service.add_message(self.user_id, "assistant", message)
        rendered = self._render_sofico_messages(outcome.messages)
        if outcome.continue_topic:
            bootstrap = self.orchestrator.bootstrap_loader.load_context(self.user_id)
            explanation = self.learning_workflow_service.start_explanation_for_topic(
                user_id=self.user_id,
                topic=outcome.continue_topic,
                bootstrap=bootstrap,
            )
            self._apply_execution_state(explanation.state_delta)
            rendered.extend(self._render_executor_messages(explanation.messages))
        return rendered

    def shutdown(self):
        """Persist session state and ask the memory service to summarize the session."""
        self._persist_conversation_state()
        self.memory_service.end_session(self.user_id)

    def _load_conversation_state(self) -> ConversationState:
        """Restore short-lived state that should survive process restarts."""
        raw_state = self.data_service.load_recent_task_state(self.user_id)
        focus = self._focus_from_dict(raw_state.get("current_focus", {}))
        metadata = raw_state.get("metadata", {}) or {}

        # Drop references to topics/documents that no longer exist on disk.
        # Without this, after a wipe or rename the learner sees ghost
        # breadcrumbs ("Last activity: Started explaining <deleted paper>").
        available_topics = set(self.data_service.get_available_topics(self.user_id) or [])
        if focus.topic and focus.topic not in available_topics:
            focus = CurrentFocus()
        last_topic = (metadata.get("last_activity_topic") or "").strip()
        if last_topic and last_topic not in available_topics:
            for key in (
                "last_activity_kind",
                "last_activity_summary",
                "last_activity_topic",
                "last_activity_at",
            ):
                metadata.pop(key, None)

        return ConversationState(
            active_mode=raw_state.get("active_mode", ""),
            pending_action=raw_state.get("pending_action", ""),
            recent_intent=raw_state.get("recent_intent", ""),
            temporary_overrides=raw_state.get("temporary_overrides", {}) or {},
            current_focus=focus,
            updated_at=raw_state.get("updated_at", ""),
            metadata=metadata,
        )

    def _persist_conversation_state(self):
        """Persist lightweight session state for the learner.

        This is not the full chat transcript. It is the control state Sofico needs
        to remember what "it" or "this" means after a restart.
        """
        self.data_service.save_recent_task_state(
            self.user_id,
            {
                "active_mode": self.state.active_mode,
                "pending_action": self.state.pending_action,
                "recent_intent": self.state.recent_intent,
                "temporary_overrides": self.state.temporary_overrides,
                "current_focus": self._focus_to_dict(self.state.current_focus),
                "metadata": self._persistent_metadata(),
                "updated_at": self._now_iso(),
            },
        )

    def _persistent_metadata(self) -> Dict[str, Any]:
        """Return only metadata safe/useful to keep across restarts."""
        keep_keys = {
            "pending_ingest_followup",
            "pending_batch_ops",
            "last_activity_kind",
            "last_activity_summary",
            "last_activity_topic",
            "last_activity_at",
        }
        return {key: value for key, value in self.state.metadata.items() if key in keep_keys}

    def _focus_to_dict(self, focus: CurrentFocus) -> Dict[str, Any]:
        """Serialize current focus to a YAML-safe dictionary."""
        return self.focus_service.focus_to_dict(focus)

    def _focus_from_dict(self, raw_focus: Dict[str, Any]) -> CurrentFocus:
        """Restore current focus from persisted state."""
        if not isinstance(raw_focus, dict):
            return CurrentFocus()
        try:
            kind = FocusKind(raw_focus.get("kind", FocusKind.NONE.value))
        except ValueError:
            kind = FocusKind.NONE
        return CurrentFocus(
            kind=kind,
            artifact_id=raw_focus.get("artifact_id", ""),
            topic=raw_focus.get("topic", ""),
            lesson_id=raw_focus.get("lesson_id", ""),
            curriculum_id=raw_focus.get("curriculum_id", ""),
            source_message=raw_focus.get("source_message", ""),
            updated_at=raw_focus.get("updated_at", ""),
            metadata=raw_focus.get("metadata", {}) or {},
        )
