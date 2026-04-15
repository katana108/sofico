"""Primary control surface for Sofi's future routing layer.

This first version is intentionally small. It does not replace the live Slack
flow yet. Its job is to establish the contract and the responsibilities of the
orchestrator before we wire existing capabilities through it.
"""

from pathlib import Path
from typing import Any, Dict, Optional

from .bootstrap_loader import BootstrapLoader
from .models import ConversationState, CurrentFocus, OrchestratorResult, TurnContext


class SofiOrchestrator:
    """Coordinates intent, focus, capability selection, and response composition."""

    def __init__(
        self,
        profile_service: Any = None,
        memory_service: Any = None,
        data_service: Any = None,
        session_response_service: Any = None,
        bootstrap_loader: Optional[BootstrapLoader] = None,
        project_root: Optional[Path] = None,
    ):
        self.profile_service = profile_service
        self.memory_service = memory_service
        self.data_service = data_service
        self.session_response_service = session_response_service
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self.bootstrap_loader = bootstrap_loader or BootstrapLoader(self.project_root)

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

        return OrchestratorResult(
            reply="",
            action=None,
            params={},
            should_clarify=False,
            clarification_question="",
            updated_focus=focus,
            updated_state=state,
            metadata={
                "status": "scaffold_only",
                "message": "Bootstrap context loads correctly; routing logic not wired yet.",
                "source": turn.source,
                "teacher_soul_loaded": bool(bootstrap.teacher_soul),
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

    def summarize_capabilities(self) -> Dict[str, str]:
        """Describe the capability areas this orchestrator is expected to manage."""
        return {
            "chat": "Natural conversation and clarification",
            "explain": "Walkthrough of notes, lessons, and uploaded material",
            "plan": "Curriculum and study-plan creation or adjustment",
            "parse": "Document parsing into notes and review material",
            "review": "Quiz and spaced-repetition review using existing SM-2 logic",
            "artifacts": "Tracking notes, cards, lessons, and other saved learning objects",
        }

    def load_bootstrap_context(self, user_id: str) -> Dict[str, Any]:
        """Expose the loaded teacher + learner context for milestone testing."""
        context = self.bootstrap_loader.load_context(user_id)
        return {
            "teacher_soul": context.teacher_soul,
            "student_model": context.student_model,
        }
