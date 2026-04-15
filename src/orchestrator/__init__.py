"""Sofi orchestration layer.

This package introduces a clean control surface above the existing handlers
and services. It is intentionally lightweight at first: define the shared
models and the orchestrator contract before wiring live Slack traffic through it.
"""

from .bootstrap_loader import BootstrapLoader, OrchestratorBootstrapContext
from .models import (
    ConversationState,
    CurrentFocus,
    FocusKind,
    OrchestratorResult,
    StudyArtifact,
    StudyArtifactType,
    TurnContext,
)
from .orchestrator import SofiOrchestrator
from .student_model import (
    StudentMemoryDecision,
    StudentMemoryEntry,
    StudentMemoryUpdate,
    StudentModel,
    StudentModelStore,
)

__all__ = [
    "BootstrapLoader",
    "ConversationState",
    "CurrentFocus",
    "FocusKind",
    "OrchestratorBootstrapContext",
    "OrchestratorResult",
    "StudyArtifact",
    "StudyArtifactType",
    "StudentMemoryDecision",
    "StudentMemoryEntry",
    "StudentMemoryUpdate",
    "StudentModel",
    "StudentModelStore",
    "TurnContext",
    "SofiOrchestrator",
]
