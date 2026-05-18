"""Run Sofico's reflective maintenance passes without starting Slack.

This is the external cron entrypoint for the Playground branch.

Usage:
    python scripts/run_reflective_maintenance.py
"""

from __future__ import annotations

import fcntl
import logging
import os
import sys
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env")

from orchestrator.bootstrap_loader import BootstrapLoader  # noqa: E402
from services.consolidator_service import ConsolidatorService  # noqa: E402
from services.conversation_memory_service import ConversationMemoryService  # noqa: E402
from services.gitlab_service import GitLabService  # noqa: E402
from services.learner_brief_service import LearnerBriefService  # noqa: E402
from services.local_file_service import LocalFileService  # noqa: E402
from services.observation_service import ObservationService  # noqa: E402
from services.proposal_queue_service import ProposalQueueService  # noqa: E402
from services.reflective_maintenance_service import ReflectiveMaintenanceService  # noqa: E402
from services.research_service import ResearchService  # noqa: E402
from services.scheduler_service import SchedulerService  # noqa: E402
from services.self_model_service import SelfModelService  # noqa: E402
from services.dreaming_service import DreamingService  # noqa: E402
from services.tutor_config_service import TutorConfigService  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("reflective-maintenance")


def main() -> int:
    data_service = _build_data_service()
    bootstrap_loader = BootstrapLoader(project_root=ROOT)
    tutor_config_service = TutorConfigService(data_service)
    learner_brief_service = LearnerBriefService(
        data_service=data_service,
        tutor_config_service=tutor_config_service,
    )
    memory_service = ConversationMemoryService(data_service)
    observation_service = ObservationService(data_service=data_service)
    maintenance_service = ReflectiveMaintenanceService(data_service)
    proposal_queue_service = ProposalQueueService(data_service)
    research_service = ResearchService()
    self_model_service = SelfModelService(
        data_service=data_service,
        tutor_config_service=tutor_config_service,
        learner_brief_service=learner_brief_service,
        memory_service=memory_service,
        research_service=research_service,
        proposal_queue_service=proposal_queue_service,
    )
    dreaming_service = DreamingService(
        data_service=data_service,
        tutor_config_service=tutor_config_service,
        learner_brief_service=learner_brief_service,
        research_service=research_service,
        proposal_queue_service=proposal_queue_service,
    )
    consolidator = ConsolidatorService(
        student_model_store=bootstrap_loader.student_model_store,
        student_profile_store=bootstrap_loader.student_profile_store,
        observation_service=observation_service,
        tutor_config_service=tutor_config_service,
        data_service=data_service,
    )
    scheduler = SchedulerService(
        consolidator=consolidator,
        learners_root=observation_service.learners_root,
        memory_service=memory_service,
        self_model_service=self_model_service,
        dreaming_service=dreaming_service,
        reflective_maintenance_service=maintenance_service,
    )

    lock_path = Path(os.getenv("SOFICO_REFLECTIVE_LOCKFILE", "/tmp/sofico_reflective_maintenance.lock"))
    with _maintenance_lock(lock_path) as acquired:
        if not acquired:
            logger.warning("Reflective maintenance skipped because another run already holds the lock: %s", lock_path)
            return 0

        logger.info("Running reflective maintenance due pass")
        summary = scheduler.run_due_maintenance_pass(reason="external_runner", sweep_idle=True)
        logger.info(
            "Reflective maintenance complete: weekly=%d generated/%d skipped, consolidated=%d, self=%d generated/%d skipped, dreaming=%d generated/%d skipped, errors=%d",
            summary["weekly_generated"],
            summary["weekly_skipped"],
            summary["consolidated"],
            summary["self_generated"],
            summary["self_skipped"],
            summary["dreaming_generated"],
            summary["dreaming_skipped"],
            summary["errors"],
        )
        return 1 if int(summary.get("errors", 0) or 0) > 0 else 0


def _build_data_service():
    """Choose the active persistence backend from environment."""
    use_local = os.getenv("SOFI_USE_LOCAL_FILES", "true").lower() == "true"
    if use_local:
        logger.info("Using LocalFileService for reflective maintenance")
        return LocalFileService()
    logger.info("Using GitLabService for reflective maintenance")
    return GitLabService()


@contextmanager
def _maintenance_lock(lock_path: Path):
    """Hold an exclusive non-blocking lock so two maintenance runs never overlap."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+", encoding="utf-8")
    acquired = False
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
            handle.seek(0)
            handle.truncate()
            handle.write(f"pid={os.getpid()}\n")
            handle.flush()
        except BlockingIOError:
            acquired = False
        yield acquired
    finally:
        if acquired:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
