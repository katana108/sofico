"""Track reflective maintenance runs per learner."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict


def _utc_now() -> str:
    """Return a stable UTC timestamp."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ReflectiveMaintenanceService:
    """Persist a small maintenance notebook for reflective background work."""

    def __init__(self, data_service: Any):
        self.data_service = data_service

    def load(self, user_id: str) -> Dict[str, Any]:
        """Load the maintenance notebook or synthesize a default shell."""
        if hasattr(self.data_service, "load_reflective_maintenance"):
            try:
                raw = dict(self.data_service.load_reflective_maintenance(user_id) or {})
                return self._normalize(raw)
            except Exception:
                pass
        return self._default_state()

    def save(self, user_id: str, state: Dict[str, Any]) -> None:
        """Persist the maintenance notebook."""
        if not hasattr(self.data_service, "save_reflective_maintenance"):
            raise RuntimeError("Data service does not support reflective maintenance persistence")
        normalized = self._normalize(state)
        normalized["metadata"]["last_updated"] = _utc_now()
        self.data_service.save_reflective_maintenance(user_id, normalized)

    def record_success(self, user_id: str, pass_name: str, result_summary: str) -> None:
        """Record one successful maintenance pass."""
        state = self.load(user_id)
        state["last_attempts"][pass_name] = _utc_now()
        state["last_runs"][pass_name] = _utc_now()
        state["last_results"][pass_name] = result_summary
        state["last_failures"].pop(pass_name, None)
        state["last_skips"].pop(pass_name, None)
        self.save(user_id, state)

    def record_failure(self, user_id: str, pass_name: str, error_summary: str) -> None:
        """Record one failed maintenance pass."""
        state = self.load(user_id)
        state["last_attempts"][pass_name] = _utc_now()
        state["last_runs"][pass_name] = _utc_now()
        state["last_failures"][pass_name] = error_summary
        state["last_skips"].pop(pass_name, None)
        self.save(user_id, state)

    def record_attempt(self, user_id: str, pass_name: str, note: str = "") -> None:
        """Record that a maintenance pass checked this learner."""
        state = self.load(user_id)
        state["last_attempts"][pass_name] = _utc_now()
        if note:
            state["last_attempt_notes"][pass_name] = note
        self.save(user_id, state)

    def record_skip(self, user_id: str, pass_name: str, skip_summary: str) -> None:
        """Record that a maintenance pass skipped this learner."""
        state = self.load(user_id)
        state["last_attempts"][pass_name] = _utc_now()
        state["last_skips"][pass_name] = skip_summary
        state["last_failures"].pop(pass_name, None)
        self.save(user_id, state)

    def summary(self, user_id: str) -> Dict[str, Any]:
        """Return the current normalized maintenance notebook."""
        return self.load(user_id)

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        now = _utc_now()
        return {
            "last_attempts": {},
            "last_runs": {},
            "last_attempt_notes": {},
            "last_results": {},
            "last_skips": {},
            "last_failures": {},
            "metadata": {
                "schema_version": 1,
                "created_at": now,
                "last_updated": now,
            },
        }

    def _normalize(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        state = deepcopy(raw or {})
        state.setdefault("last_attempts", {})
        state.setdefault("last_runs", {})
        state.setdefault("last_attempt_notes", {})
        state.setdefault("last_results", {})
        state.setdefault("last_skips", {})
        state.setdefault("last_failures", {})
        metadata = dict(state.get("metadata", {}) or {})
        metadata.setdefault("schema_version", 1)
        metadata.setdefault("created_at", _utc_now())
        metadata.setdefault("last_updated", _utc_now())
        state["metadata"] = metadata
        return state
