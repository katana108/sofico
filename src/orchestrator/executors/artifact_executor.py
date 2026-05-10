"""Executor for artifact listing turns."""

from __future__ import annotations

from .base import ExecutionResult


class ArtifactExecutor:
    """Show saved notes, questions, and uploaded materials."""

    capability_name = "show_artifacts"

    def execute(self, ctx, decision):
        service = getattr(ctx, "artifact_view_service", None)
        if not service:
            return ExecutionResult(
                capability=self.capability_name,
                messages=["I know how to inspect saved materials, but the artifact view service is not wired in yet."],
                messages_recorded=False,
            )
        outcome = service.handle_request(
            user_id=ctx.turn.user_id,
            user_input=ctx.turn.message,
            current_focus=ctx.state.current_focus,
        )
        return ExecutionResult(
            capability=self.capability_name,
            messages=[outcome.message],
            state_delta=outcome.state_delta or {},
            messages_recorded=False,
        )
