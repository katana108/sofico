"""Executor for recent-context recall turns."""

from __future__ import annotations

from .base import ExecutionResult


class RecallExecutor:
    """Answer what the learner and Sofico were doing recently."""

    capability_name = "recall_context"

    def execute(self, ctx, decision):
        intent = str(getattr(decision, "intent", "") or "")
        user_message = str(getattr(ctx.turn, "message", "") or "")
        service = getattr(ctx, "recall_service", None)
        if not service:
            return ExecutionResult(
                capability=self.capability_name,
                messages=["I know recall exists, but the recall service is not wired in this runtime yet."],
                messages_recorded=False,
            )
        output = service.compose_reply(
            user_id=ctx.turn.user_id,
            user_message=user_message,
            intent=intent,
            bootstrap=ctx.bootstrap,
            current_focus=ctx.state.current_focus,
            state_metadata=ctx.state.metadata or {},
        )
        return ExecutionResult(
            capability=self.capability_name,
            messages=[output],
            messages_recorded=False,
        )
