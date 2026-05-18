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
        self_model_service: Any = None,
        dreaming_service: Any = None,
        reflective_maintenance_service: Any = None,
        idle_sweep_minutes: int = 5,
        weekly_report_day: str = "sun",
        weekly_report_hour: int = 12,
        weekly_report_minute: int = 0,
        self_model_hour: Optional[int] = None,
        self_model_minute: int = 20,
        dreaming_hour: Optional[int] = None,
        dreaming_minute: int = 40,
    ):
        self.consolidator = consolidator
        self.learners_root = Path(learners_root)
        self.hour = hour
        self.minute = minute
        self.memory_service = memory_service
        self.self_model_service = self_model_service
        self.dreaming_service = dreaming_service
        self.reflective_maintenance_service = reflective_maintenance_service
        self.idle_sweep_minutes = max(1, int(idle_sweep_minutes))
        self.weekly_report_day = weekly_report_day
        self.weekly_report_hour = weekly_report_hour
        self.weekly_report_minute = weekly_report_minute
        self.self_model_hour = self.hour if self_model_hour is None else self_model_hour
        self.self_model_minute = max(0, int(self_model_minute))
        self.dreaming_hour = self.hour if dreaming_hour is None else dreaming_hour
        self.dreaming_minute = max(0, int(dreaming_minute))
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
        if self.self_model_service is not None and hasattr(self.self_model_service, "generate_due_self_models"):
            self._scheduler.add_job(
                self.run_self_model_pass,
                CronTrigger(hour=self.self_model_hour, minute=self.self_model_minute),
                id="daily_self_model",
                replace_existing=True,
                misfire_grace_time=3600,
            )
        if self.dreaming_service is not None and hasattr(self.dreaming_service, "generate_due_dreams"):
            self._scheduler.add_job(
                self.run_dreaming_pass,
                CronTrigger(hour=self.dreaming_hour, minute=self.dreaming_minute),
                id="daily_dreaming_check",
                replace_existing=True,
                misfire_grace_time=3600,
            )
        self._scheduler.start()
        self._run_startup_catchup()
        logger.info(
            "SchedulerService started: consolidation at %02d:%02d, weekly reports %s %02d:%02d, self-model %02d:%02d, dreaming %02d:%02d, idle sweep every %dm",
            self.hour,
            self.minute,
            self.weekly_report_day,
            self.weekly_report_hour,
            self.weekly_report_minute,
            self.self_model_hour,
            self.self_model_minute,
            self.dreaming_hour,
            self.dreaming_minute,
            self.idle_sweep_minutes,
        )

    def _run_startup_catchup(self) -> None:
        """Catch up missed maintenance immediately when the process starts.

        We keep this selective. The scheduler does a cheap scan first, then only
        runs consolidation if at least one learner has pending observations or a
        memory refresh flag. That preserves the "catch up after sleeping" behavior
        without doing expensive LLM work for every learner on every restart.
        """
        try:
            self.run_due_maintenance_pass(reason="startup_catchup", sweep_idle=True)
        except Exception as exc:
            logger.error("Startup maintenance catch-up failed: %s", exc, exc_info=True)
            self._record_global_failure("startup_catchup", str(exc))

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

    def run_due_maintenance_pass(
        self,
        *,
        reason: str = "manual",
        sweep_idle: bool = True,
    ) -> Dict[str, Any]:
        """Run the full reflective maintenance bundle through one shared path.

        This is the single hallway all janitors should use:
        startup catch-up, external cron, and future non-Slack transports.
        The due checks live inside the services; this method just orchestrates
        the order, records a compact summary, and returns a stable result object.
        """
        if sweep_idle:
            self._sweep_idle_sessions_safe()

        weekly_summary = self._run_weekly_report_pass_detailed()
        consolidated_via_weekly = bool(weekly_summary["generated"])

        consolidation_results: List[Dict[str, Any]] = []
        if not consolidated_via_weekly and self._has_pending_startup_work():
            consolidation_results = self.run_consolidation_pass()

        self_model_summary = self._run_self_model_pass_detailed()
        dreaming_summary = self._run_dreaming_pass_detailed()

        errors = (
            len(weekly_summary["failed"])
            + sum(1 for item in consolidation_results if item.get("error"))
            + len(self_model_summary["failed"])
            + len(dreaming_summary["failed"])
        )
        summary = {
            "reason": reason,
            "weekly_generated": len(weekly_summary["generated"]),
            "weekly_skipped": len(weekly_summary["skipped"]),
            "weekly_failed": len(weekly_summary["failed"]),
            "consolidated": len(consolidation_results),
            "consolidation_failed": sum(1 for item in consolidation_results if item.get("error")),
            "self_generated": len(self_model_summary["generated"]),
            "self_skipped": len(self_model_summary["skipped"]),
            "self_failed": len(self_model_summary["failed"]),
            "dreaming_generated": len(dreaming_summary["generated"]),
            "dreaming_skipped": len(dreaming_summary["skipped"]),
            "dreaming_failed": len(dreaming_summary["failed"]),
            "errors": errors,
        }
        summary_line = (
            f"reason={reason}, weekly={summary['weekly_generated']} generated/{summary['weekly_skipped']} skipped, "
            f"consolidation={summary['consolidated']}, self={summary['self_generated']} generated/{summary['self_skipped']} skipped, "
            f"dreaming={summary['dreaming_generated']} generated/{summary['dreaming_skipped']} skipped, errors={errors}"
        )
        if errors:
            self._record_global_failure("maintenance_bundle", summary_line)
        else:
            self._record_global("maintenance_bundle", summary_line)
        return summary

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
                self._record(folder, "consolidation", self._summarize_consolidation(outcome))
            except Exception as exc:
                logger.error("Consolidation failed for %s: %s", folder, exc, exc_info=True)
                results.append({"folder": folder, "error": str(exc)})
                self._record_failure(folder, "consolidation", str(exc))
        return results

    def run_weekly_report_pass(self) -> List[Dict[str, Any]]:
        """Generate weekly reports and then fold their evidence into canonical files."""
        return self._run_weekly_report_pass_detailed()["generated"]

    def run_self_model_pass(self) -> List[Dict[str, Any]]:
        """Generate due self-model entries across learners."""
        return self._run_self_model_pass_detailed()["generated"]

    def run_dreaming_pass(self) -> List[Dict[str, Any]]:
        """Generate due dreaming entries across learners."""
        return self._run_dreaming_pass_detailed()["generated"]

    def _run_weekly_report_pass_detailed(self) -> Dict[str, List[Dict[str, Any]]]:
        """Generate due weekly reports with per-learner bookkeeping."""
        summary = {"generated": [], "skipped": [], "failed": []}
        if self.memory_service is None:
            return summary
        if not hasattr(self.memory_service, "is_weekly_report_due") or not hasattr(self.memory_service, "generate_and_save_weekly_report"):
            return summary
        for user_id in self._list_known_user_ids():
            self._record_attempt(user_id, "weekly_report", "checked weekly report due state")
            try:
                if not self.memory_service.is_weekly_report_due(user_id):
                    summary["skipped"].append({"user_id": user_id, "reason": "not_due"})
                    self._record_skip(user_id, "weekly_report", "not due")
                    continue
                report = self.memory_service.generate_and_save_weekly_report(user_id)
                if not report:
                    summary["skipped"].append({"user_id": user_id, "reason": "not_enough_material"})
                    self._record_skip(user_id, "weekly_report", "due but not enough material")
                    continue
                item = {"user_id": user_id, "report": report}
                summary["generated"].append(item)
                self._record(user_id, "weekly_report", "generated weekly report")
            except Exception as exc:
                logger.error("Weekly report generation failed for %s: %s", user_id, exc, exc_info=True)
                summary["failed"].append({"user_id": user_id, "error": str(exc)})
                self._record_failure(user_id, "weekly_report", str(exc))
        if summary["generated"]:
            self.run_consolidation_pass()
        return summary

    def _run_self_model_pass_detailed(self) -> Dict[str, List[Dict[str, Any]]]:
        """Generate due self-model entries with per-learner bookkeeping."""
        summary = {"generated": [], "skipped": [], "failed": []}
        if self.self_model_service is None:
            return summary
        if not hasattr(self.self_model_service, "is_due") or not hasattr(self.self_model_service, "generate_and_save"):
            return summary
        for user_id in self._list_known_user_ids():
            self._record_attempt(user_id, "self_model", "checked self-model due state")
            try:
                if not self.self_model_service.is_due(user_id):
                    summary["skipped"].append({"user_id": user_id, "reason": "not_due"})
                    self._record_skip(user_id, "self_model", "not due")
                    continue
                entry = self.self_model_service.generate_and_save(user_id)
                if not entry:
                    summary["skipped"].append({"user_id": user_id, "reason": "not_enough_reflective_material"})
                    self._record_skip(user_id, "self_model", "due but not enough reflective material")
                    continue
                item = {"user_id": user_id, "entry": entry}
                summary["generated"].append(item)
                self._record(user_id, "self_model", "generated self-model entry")
            except Exception as exc:
                logger.error("Self-model generation failed for %s: %s", user_id, exc, exc_info=True)
                summary["failed"].append({"user_id": user_id, "error": str(exc)})
                self._record_failure(user_id, "self_model", str(exc))
        return summary

    def _run_dreaming_pass_detailed(self) -> Dict[str, List[Dict[str, Any]]]:
        """Generate due dreaming entries with per-learner bookkeeping."""
        summary = {"generated": [], "skipped": [], "failed": []}
        if self.dreaming_service is None:
            return summary
        if not hasattr(self.dreaming_service, "is_due") or not hasattr(self.dreaming_service, "generate_and_save"):
            return summary
        for user_id in self._list_known_user_ids():
            self._record_attempt(user_id, "dreaming", "checked dreaming due state")
            try:
                if not self.dreaming_service.is_due(user_id):
                    summary["skipped"].append({"user_id": user_id, "reason": "not_due"})
                    self._record_skip(user_id, "dreaming", "not due")
                    continue
                entry = self.dreaming_service.generate_and_save(user_id)
                if not entry:
                    summary["skipped"].append({"user_id": user_id, "reason": "not_enough_dream_material"})
                    self._record_skip(user_id, "dreaming", "due but not enough dream material")
                    continue
                item = {"user_id": user_id, "entry": entry}
                summary["generated"].append(item)
                self._record(user_id, "dreaming", "generated dreaming entry")
            except Exception as exc:
                logger.error("Dreaming generation failed for %s: %s", user_id, exc, exc_info=True)
                summary["failed"].append({"user_id": user_id, "error": str(exc)})
                self._record_failure(user_id, "dreaming", str(exc))
        return summary

    def _list_known_user_ids(self) -> List[str]:
        """Return stable learner ids from whichever attached service can enumerate them."""
        for owner in (self.memory_service, self.self_model_service, self.dreaming_service):
            data_service = getattr(owner, "data_service", None)
            if data_service is None or not hasattr(data_service, "list_learner_folders"):
                continue
            try:
                return list(data_service.list_learner_folders() or [])
            except Exception as exc:
                logger.warning("Could not list learner folders for maintenance: %s", exc)
        return []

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

    def _record(self, user_id: str, pass_name: str, summary: str) -> None:
        """Write one learner-scoped maintenance success entry when available."""
        if not user_id or self.reflective_maintenance_service is None:
            return
        try:
            self.reflective_maintenance_service.record_success(user_id, pass_name, summary)
        except Exception as exc:
            logger.warning("Could not record maintenance success for %s/%s: %s", user_id, pass_name, exc)

    def _record_failure(self, user_id: str, pass_name: str, summary: str) -> None:
        """Write one learner-scoped maintenance failure entry when available."""
        if not user_id or self.reflective_maintenance_service is None:
            return
        try:
            self.reflective_maintenance_service.record_failure(user_id, pass_name, summary)
        except Exception as exc:
            logger.warning("Could not record maintenance failure for %s/%s: %s", user_id, pass_name, exc)

    def _record_attempt(self, user_id: str, pass_name: str, summary: str) -> None:
        """Write one learner-scoped maintenance attempt entry when available."""
        if not user_id or self.reflective_maintenance_service is None:
            return
        try:
            self.reflective_maintenance_service.record_attempt(user_id, pass_name, summary)
        except Exception as exc:
            logger.warning("Could not record maintenance attempt for %s/%s: %s", user_id, pass_name, exc)

    def _record_skip(self, user_id: str, pass_name: str, summary: str) -> None:
        """Write one learner-scoped maintenance skip entry when available."""
        if not user_id or self.reflective_maintenance_service is None:
            return
        try:
            self.reflective_maintenance_service.record_skip(user_id, pass_name, summary)
        except Exception as exc:
            logger.warning("Could not record maintenance skip for %s/%s: %s", user_id, pass_name, exc)

    def _record_global(self, pass_name: str, summary: str) -> None:
        """Write one startup-level note into all known learner maintenance notebooks."""
        if self.reflective_maintenance_service is None or not self.learners_root.exists():
            return
        for learner_dir in sorted(self.learners_root.iterdir()):
            if not learner_dir.is_dir():
                continue
            self._record(learner_dir.name, pass_name, summary)

    def _record_global_failure(self, pass_name: str, summary: str) -> None:
        """Write one startup-level failure note into all known learner maintenance notebooks."""
        if self.reflective_maintenance_service is None or not self.learners_root.exists():
            return
        for learner_dir in sorted(self.learners_root.iterdir()):
            if not learner_dir.is_dir():
                continue
            self._record_failure(learner_dir.name, pass_name, summary)

    @staticmethod
    def _summarize_consolidation(outcome: Dict[str, Any]) -> str:
        """Turn one consolidation outcome into a compact notebook line."""
        folded = int(outcome.get("folded_count", 0) or 0)
        profile = int(outcome.get("profile_updates", 0) or 0)
        model = int(outcome.get("student_model_updates", 0) or 0)
        tutor = int(outcome.get("tutor_updates", 0) or 0)
        return f"folded={folded}, profile_updates={profile}, student_model_updates={model}, tutor_updates={tutor}"
