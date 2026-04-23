"""Executor for recent-context recall turns."""

from __future__ import annotations

from .base import ExecutionResult


class RecallExecutor:
    """Answer what the learner and Sofico were doing recently."""

    capability_name = "recall_context"

    def execute(self, ctx, decision):
        output = ctx.hooks.recall_recent_context()
        return ExecutionResult(
            capability=self.capability_name,
            messages=[output],
            messages_recorded=False,
        )
