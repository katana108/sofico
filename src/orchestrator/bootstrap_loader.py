"""Bootstrap/context loading helpers for Sofi V2 orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .student_model import StudentModel, StudentModelStore


@dataclass
class OrchestratorBootstrapContext:
    """Foundational context loaded before orchestration decisions."""

    teacher_soul: str
    student_model: StudentModel


class BootstrapLoader:
    """Load stable teacher identity and per-learner student context."""

    def __init__(
        self,
        project_root: Optional[Path] = None,
        soul_path: Optional[Path] = None,
        student_model_store: Optional[StudentModelStore] = None,
    ):
        self.project_root = project_root or Path(__file__).resolve().parents[2]
        self.soul_path = soul_path or Path(__file__).resolve().parent / "bootstrap" / "SOUL.md"
        self.student_model_store = student_model_store or StudentModelStore(self.project_root)

    def load_teacher_soul(self) -> str:
        """Read the teacher bootstrap file."""
        return self.soul_path.read_text(encoding="utf-8").strip()

    def load_student_model(self, user_id: str) -> StudentModel:
        """Read the per-learner student model."""
        return self.student_model_store.load(user_id)

    def save_student_model(self, user_id: str, model: StudentModel) -> Path:
        """Persist the per-learner student model."""
        return self.student_model_store.save(user_id, model)

    def load_context(self, user_id: str) -> OrchestratorBootstrapContext:
        """Return the teacher + learner context needed by the orchestrator."""
        return OrchestratorBootstrapContext(
            teacher_soul=self.load_teacher_soul(),
            student_model=self.load_student_model(user_id),
        )
