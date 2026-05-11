"""In-process scheduler for daily consolidation across all learners.

Runs once per day at a configurable hour (default 01:00 local time). For each
learner with a non-empty pending_observations.yaml, invokes the consolidator.

This is in-process and starts when slack_bot starts. It does not need its own
storage — APScheduler with a MemoryJobStore is sufficient because we register
the same job at startup every time.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from services.consolidator_service import ConsolidatorService

logger = logging.getLogger(__name__)


class SchedulerService:
    """Schedule the daily consolidation pass and the idle-session sweep."""

    def __init__(
        self,
        consolidator: ConsolidatorService,
        learners_root: Path,
        hour: int = 1,
        minute: int = 0,
        memory_service: Any = None,
        idle_sweep_minutes: int = 5,
    ):
        self.consolidator = consolidator
        self.learners_root = Path(learners_root)
        self.hour = hour
        self.minute = minute
        self.memory_service = memory_service
        self.idle_sweep_minutes = max(1, int(idle_sweep_minutes))
        self._scheduler: Optional[BackgroundScheduler] = None

    def start(self) -> None:
        """Start the scheduler and register the recurring jobs."""
        if self._scheduler is not None:
            return
        self._scheduler = BackgroundScheduler(daemon=True)
        self._scheduler.add_job(
            self.run_consolidation_pass,
            CronTrigger(hour=self.hour, minute=self.minute),
            id="daily_consolidation",
            replace_existing=True,
            misfire_grace_time=3600,
        )
        if self.memory_service is not None and hasattr(self.memory_service, "sweep_idle_sessions"):
            self._scheduler.add_job(
                self._sweep_idle_sessions_safe,
                IntervalTrigger(minutes=self.idle_sweep_minutes),
                id="idle_session_sweep",
                replace_existing=True,
                misfire_grace_time=300,
            )
        self._scheduler.start()
        # Run one sweep immediately so sessions that crossed the timeout while
        # the pod was down get closed without waiting for the first interval.
        if self.memory_service is not None:
            self._sweep_idle_sessions_safe()
        logger.info(
            "SchedulerService started: consolidation at %02d:%02d, idle sweep every %dm",
            self.hour,
            self.minute,
            self.idle_sweep_minutes,
        )

    def _sweep_idle_sessions_safe(self) -> None:
        """Run the idle-session sweep without ever raising into APScheduler."""
        if self.memory_service is None or not hasattr(self.memory_service, "sweep_idle_sessions"):
            return
        try:
            self.memory_service.sweep_idle_sessions()
        except Exception as exc:
            logger.error("Idle session sweep failed: %s", exc, exc_info=True)

    def shutdown(self) -> None:
        """Stop the scheduler cleanly."""
        if self._scheduler is None:
            return
        self._scheduler.shutdown(wait=False)
        self._scheduler = None

    def run_consolidation_pass(self) -> List[Dict[str, Any]]:
        """Run the consolidator across all learners with pending observations."""
        results: List[Dict[str, Any]] = []
        if not self.learners_root.exists():
            logger.warning("learners_root does not exist: %s", self.learners_root)
            return results

        for learner_dir in sorted(self.learners_root.iterdir()):
            if not learner_dir.is_dir():
                continue
            pending_path = learner_dir / "pending_observations.yaml"
            if not pending_path.exists():
                continue
            folder = learner_dir.name
            try:
                outcome = self.consolidator.consolidate(
                    user_id=folder,
                    learner_folder=folder,
                )
                outcome["folder"] = folder
                results.append(outcome)
                logger.info("Consolidated %s: %s", folder, outcome)
            except Exception as exc:
                logger.error("Consolidation failed for %s: %s", folder, exc, exc_info=True)
                results.append({"folder": folder, "error": str(exc)})
        return results
