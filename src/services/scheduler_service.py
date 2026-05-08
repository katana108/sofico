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

from services.consolidator_service import ConsolidatorService

logger = logging.getLogger(__name__)


class SchedulerService:
    """Schedule the daily consolidation pass."""

    def __init__(
        self,
        consolidator: ConsolidatorService,
        learners_root: Path,
        hour: int = 1,
        minute: int = 0,
    ):
        self.consolidator = consolidator
        self.learners_root = Path(learners_root)
        self.hour = hour
        self.minute = minute
        self._scheduler: Optional[BackgroundScheduler] = None

    def start(self) -> None:
        """Start the scheduler and register the daily consolidation job."""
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
        self._scheduler.start()
        logger.info(
            "SchedulerService started: daily consolidation at %02d:%02d",
            self.hour,
            self.minute,
        )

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
