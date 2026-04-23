"""Primary control surface for Sofi's future routing layer.

This first version is intentionally small. It does not replace the live Slack
flow yet. Its job is to establish the contract and the responsibilities of the
orchestrator before we wire existing capabilities through it.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional

from .bootstrap_loader import BootstrapLoader
from .capability_registry import CapabilityRegistry
from .context_engine import ActiveWorkflowContext, SoficoContextEngine
from .context_view import ContextViewBuilder
from .models import ConversationState, CurrentFocus, OrchestratorResult, TurnContext
from .turn_interpreter import TurnInterpreter


class SofiOrchestrator:
    """Coordinates intent, focus, capability selection, and response composition."""

    def __init__(
        self,
        profile_service: Any = None,
        memory_service: Any = None,
        data_service: Any = None,
        session_response_service: Any = None,
        bootstrap_loader: Optional[BootstrapLoader] = None,
        capability_registry: Optional[CapabilityRegistry] = None,
        project_root: Optional[Path] = None,
    ):
        self.profile_service = profile_service
        self.memory_service = memory_service
        self.data_service = data_service
        self.session_response_service = session_response_service
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self.bootstrap_loader = bootstrap_loader or BootstrapLoader(self.project_root)
        self.capability_registry = capability_registry or CapabilityRegistry()
        self.context_view_builder = ContextViewBuilder()
        self.context_engine = SoficoContextEngine(
            bootstrap_loader=self.bootstrap_loader,
            capability_registry=self.capability_registry,
            data_service=self.data_service,
            memory_service=self.memory_service,
        )
        self.turn_interpreter = TurnInterpreter(self.session_response_service)
        self.turn_interpreter_mode = os.getenv("SOFICO_TURN_INTERPRETER_MODE", "shadow").lower()

    def handle_turn(
        self,
        turn: TurnContext,
        conversation_state: Optional[ConversationState] = None,
    ) -> OrchestratorResult:
        """Main orchestration entry point.

        Current milestone behavior:
        - returns a structured placeholder result
        - echoes the state/focus contract the future router will rely on

        Later milestones will add:
        - intent resolution
        - current focus resolution
        - capability selection
        - state updates
        - final response composition
        """
        state = conversation_state or ConversationState()
        focus = state.current_focus if state.current_focus else CurrentFocus()
        bootstrap = self.bootstrap_loader.load_context(turn.user_id)
        capability_name = self._select_capability(turn, bootstrap.student_model)
        action = capability_name if capability_name != "converse" else None
        stored_messages = state.metadata.get("stored_messages", [])
        context_view = self.context_view_builder.build(
            stored_messages=stored_messages,
            current_focus=focus,
            artifact_summaries=state.metadata.get("artifact_summaries", []),
        )
        active_workflows = self._active_workflows_from_state(state)
        context_packet = self.context_engine.assemble(
            turn,
            state,
            bootstrap=bootstrap,
            active_workflows=active_workflows,
        )
        turn_decision = None
        if self.turn_interpreter_mode in {"shadow", "active"}:
            turn_decision = self.turn_interpreter.interpret(
                context_packet,
                fallback_capability=capability_name,
            )
            if (
                self.turn_interpreter_mode == "active"
                and turn_decision.source == "llm"
                and turn_decision.confidence >= 0.6
            ):
                capability_name = turn_decision.capability
                action = capability_name if capability_name != "converse" else None

        return OrchestratorResult(
            reply="",
            action=action,
            params={"capability": capability_name},
            should_clarify=False,
            clarification_question="",
            updated_focus=focus,
            updated_state=state,
            metadata={
                "status": "decision_loop_v1",
                "message": "Bootstrap context loads and a first capability decision loop is active.",
                "source": turn.source,
                "teacher_soul_loaded": bool(bootstrap.teacher_soul),
                "teacher_model_loaded": bool(bootstrap.teacher_model),
                "teacher_model_sections": sorted(bootstrap.teacher_model.keys()),
                "identity_loaded": bool(bootstrap.identity_text),
                "teaching_loaded": bool(bootstrap.teaching_text),
                "identity_fields": sorted(bootstrap.identity_defaults.keys()),
                "teaching_fields": sorted(bootstrap.teaching_defaults.keys()),
                "capability_names": sorted(self.capability_registry.summarize().keys()),
                "selected_capability": capability_name,
                "deterministic_capability": self._select_capability(turn, bootstrap.student_model),
                "turn_interpreter_mode": self.turn_interpreter_mode,
                "turn_decision": self.turn_interpreter.to_dict(turn_decision) if turn_decision else {},
                "context_view_message_count": len(context_view.recent_messages),
                "context_packet": self.context_engine.to_dict(context_packet),
                "stored_message_count": context_view.notes.get("stored_message_count", 0),
                "student_model_sections": [
                    "identity",
                    "goals_and_constraints",
                    "stated_preferences_about_self",
                    "inferred_profile",
                    "progress_patterns",
                    "relationship_memory",
                ],
                "student_model_path": str(self.bootstrap_loader.student_model_store.get_path(turn.user_id)),
            },
        )

    def _active_workflows_from_state(self, state: ConversationState) -> ActiveWorkflowContext:
        """Read active workflow state supplied by the controller/transport layer."""
        raw = (state.metadata or {}).get("active_workflows", {}) or {}
        allowed = set(ActiveWorkflowContext.__dataclass_fields__.keys())
        filtered = {key: value for key, value in raw.items() if key in allowed}
        return ActiveWorkflowContext(**filtered)

    def summarize_capabilities(self) -> Dict[str, str]:
        """Describe the capability areas this orchestrator is expected to manage."""
        return self.capability_registry.summarize()

    def load_bootstrap_context(self, user_id: str) -> Dict[str, Any]:
        """Expose the loaded teacher + learner context for milestone testing."""
        context = self.bootstrap_loader.load_context(user_id)
        return {
            "teacher_soul": context.teacher_soul,
            "teacher_model": context.teacher_model,
            "identity_text": context.identity_text,
            "identity_defaults": context.identity_defaults,
            "teaching_text": context.teaching_text,
            "teaching_defaults": context.teaching_defaults,
            "student_model": context.student_model,
            "capabilities": self.capability_registry.list_capabilities(),
        }

    def _select_capability(self, turn: TurnContext, student_model: Any) -> str:
        """Choose a first-pass capability using simple intent heuristics."""
        text = turn.normalized_message.strip()
        raw_text = (turn.message or "").strip()
        if self._needs_onboarding(student_model):
            return "onboard_user"
        if not text:
            return "converse"
        if len(raw_text) >= 400 or ("\n" in raw_text and len(raw_text) >= 180):
            return "ingest_material"

        if self._matches_any(text, ["show progress", "my progress", "how am i doing", "what should i review"]):
            return "show_progress"
        if self._matches_any(
            text,
            [
                "what were we doing",
                "where did we leave off",
                "what were we working on",
                "what was i studying",
                "what did we do last time",
                "continue where we left off",
                "remind me what we were doing",
            ],
        ):
            return "recall_context"
        if self._matches_any(
            text,
            [
                "quiz me",
                "test me",
                "review",
                "practice this topic",
                "give me recall questions",
                "recall questions",
                "ask me recall questions",
                "give me explain questions",
                "explain questions",
                "give me apply questions",
                "apply questions",
                "give me connect questions",
                "connect questions",
                "ask me questions",
            ],
        ):
            return "review"
        if self._matches_any(text, ["study plan", "curriculum", "plan my study", "plan two weeks", "make me a plan"]):
            return "plan_study"
        if self.is_material_inventory_request(text):
            return "show_artifacts"
        if self._matches_any(text, ["process this", "upload", "make notes from", "turn this into study materials", "create a study doc"]):
            return "ingest_material"
        if self._matches_any(text, ["make cards", "create notes", "generate review material", "prepare lesson materials"]):
            return "create_study_artifacts"
        if self._matches_any(text, ["latest", "find resources", "research", "look up", "search the web"]):
            return "research"
        if self._matches_any(text, ["explain", "teach me", "walk me through", "i don't understand", "help me understand"]):
            return "explain"
        return "converse"

    def _needs_onboarding(self, student_model: Any) -> bool:
        """Return True when the learner model lacks the minimum live-slice setup."""
        identity = getattr(student_model, "identity", {}) or {}
        goals = getattr(student_model, "goals_and_constraints", {}) or {}
        preferences = getattr(student_model, "stated_preferences_about_self", {}) or {}
        metadata = getattr(student_model, "metadata", {}) or {}

        if metadata.get("requires_v2_onboarding"):
            return True
        if not metadata.get("onboarding_completed_at"):
            return True

        name = str(identity.get("learner_name", "")).strip()
        goal_list = list(goals.get("study_goals", []) or [])
        subject_list = list(goals.get("preferred_subjects", []) or [])
        learning_preferences = list(preferences.get("learning_preferences", []) or [])
        return not (name and (goal_list or subject_list) and learning_preferences)

    def _matches_any(self, text: str, patterns: list[str]) -> bool:
        """Return True when any simple pattern appears in the turn."""
        return any(pattern in text for pattern in patterns)

    def is_material_inventory_request(self, text: str) -> bool:
        """Return True when the learner asks what saved materials exist."""
        direct_patterns = [
            "what materials",
            "which materials",
            "materials do i have",
            "available for explanation",
            "available for quiz",
            "what can you explain",
            "what can i quiz",
            "what papers",
            "other papers",
            "papers you have",
            "what documents",
            "what files",
            "uploaded documents",
            "uploaded papers",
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
        if self._matches_any(text, direct_patterns):
            return True

        material_terms = ("paper", "article", "document", "file", "upload", "uploaded", "material", "topic")
        inventory_terms = ("what about", "do i have", "you have", "have available", "saved", "uploaded")
        return any(term in text for term in material_terms) and any(term in text for term in inventory_terms)
