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
        weekly_report_day: str = "sun",
        weekly_report_hour: int = 12,
        weekly_report_minute: int = 0,
    ):
        self.consolidator = consolidator
        self.learners_root = Path(learners_root)
        self.hour = hour
        self.minute = minute
        self.memory_service = memory_service
        self.idle_sweep_minutes = max(1, int(idle_sweep_minutes))
        self.weekly_report_day = weekly_report_day
        self.weekly_report_hour = weekly_report_hour
        self.weekly_report_minute = weekly_report_minute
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
        if self.memory_service is not None and hasattr(self.memory_service, "generate_due_weekly_reports"):
            self._scheduler.add_job(
                self.run_weekly_report_pass,
                CronTrigger(
                    day_of_week=self.weekly_report_day,
                    hour=self.weekly_report_hour,
                    minute=self.weekly_report_minute,
                ),
                id="weekly_report_generation",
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
        self._run_startup_catchup()
        logger.info(
            "SchedulerService started: consolidation at %02d:%02d, weekly reports %s %02d:%02d, idle sweep every %dm",
            self.hour,
            self.minute,
            self.weekly_report_day,
            self.weekly_report_hour,
            self.weekly_report_minute,
            self.idle_sweep_minutes,
        )

    def _run_startup_catchup(self) -> None:
        """Catch up missed maintenance immediately when the process starts.

        We keep this selective. The scheduler does a cheap scan first, then only
        runs consolidation if at least one learner has pending observations or a
        memory refresh flag. That preserves the "catch up after sleeping" behavior
        without doing expensive LLM work for every learner on every restart.
        """
        consolidated_via_weekly_pass = False
        if self.memory_service is None:
            if self._has_pending_startup_work():
                try:
                    self.run_consolidation_pass()
                except Exception as exc:
                    logger.error("Startup consolidation catch-up failed: %s", exc, exc_info=True)
            return
        self._sweep_idle_sessions_safe()
        try:
            generated = self.run_weekly_report_pass()
            consolidated_via_weekly_pass = bool(generated)
        except Exception as exc:
            logger.error("Startup weekly report catch-up failed: %s", exc, exc_info=True)
        if not consolidated_via_weekly_pass and self._has_pending_startup_work():
            try:
                self.run_consolidation_pass()
            except Exception as exc:
                logger.error("Startup consolidation catch-up failed: %s", exc, exc_info=True)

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
            folder = learner_dir.name
            if not self.consolidator.has_pending_work(folder, learner_folder=folder):
                continue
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

    def run_weekly_report_pass(self) -> List[Dict[str, Any]]:
        """Generate weekly reports and then fold their evidence into canonical files."""
        if self.memory_service is None or not hasattr(self.memory_service, "generate_due_weekly_reports"):
            return []
        try:
            generated = self.memory_service.generate_due_weekly_reports()
        except Exception as exc:
            logger.error("Weekly report pass failed: %s", exc, exc_info=True)
            return []
        if generated:
            self.run_consolidation_pass()
        return generated

    def _has_pending_startup_work(self) -> bool:
        """Cheap scan for any learner needing consolidation before doing LLM work."""
        if not self.learners_root.exists():
            return False
        for learner_dir in sorted(self.learners_root.iterdir()):
            if not learner_dir.is_dir():
                continue
            folder = learner_dir.name
            try:
                if self.consolidator.has_pending_work(folder, learner_folder=folder):
                    return True
            except Exception as exc:
                logger.warning("Could not inspect pending startup work for %s: %s", folder, exc)
        return False
