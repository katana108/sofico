"""Executor for reviewing and applying reflective proposals."""

from __future__ import annotations

from .base import ExecutionResult


class ReflectiveReviewExecutor:
    """Handle reflective update and proposal-review turns."""

    capability_name = "reflective_review"

    def execute(self, ctx, decision):
        target = decision.target or {}
        action = str(target.get("action", "") or "").strip() or self._infer_action(ctx.turn.message)
        proposal_id = str(target.get("proposal_id", "") or self._extract_proposal_id(ctx.turn.message)).strip()

        if action == "show_updates":
            updates = ctx.controller.render_reflective_updates(prefer_unseen=True, mark_seen=True)
            return ExecutionResult(capability=self.capability_name, messages=ctx.controller._strip_transport_prefixes(updates))

        if action == "show_self":
            messages = ctx.controller.show_self_insight(prefer_unseen=True, mark_seen=True)
            return ExecutionResult(capability=self.capability_name, messages=ctx.controller._strip_transport_prefixes(messages))

        if action == "show_dream":
            messages = ctx.controller.show_dream_insight(prefer_unseen=True, mark_seen=True)
            return ExecutionResult(capability=self.capability_name, messages=ctx.controller._strip_transport_prefixes(messages))

        if action == "show_proposals":
            messages = ctx.controller.show_pending_proposals()
            return ExecutionResult(capability=self.capability_name, messages=ctx.controller._strip_transport_prefixes(messages))

        if action == "show_maintenance":
            messages = ctx.controller.show_reflective_maintenance()
            return ExecutionResult(capability=self.capability_name, messages=ctx.controller._strip_transport_prefixes(messages))

        if action == "approve_proposal":
            outcome = ctx.proposal_application_service.approve(ctx.turn.user_id, proposal_id)
            return ExecutionResult(capability=self.capability_name, messages=[outcome["message"]], messages_recorded=False)

        if action == "reject_proposal":
            outcome = ctx.proposal_application_service.reject(ctx.turn.user_id, proposal_id)
            return ExecutionResult(capability=self.capability_name, messages=[outcome["message"]], messages_recorded=False)

        return ExecutionResult(
            capability=self.capability_name,
            messages=[
                "I can show reflective updates, show proposals, show maintenance, or approve/reject a proposal if you give me its id."
            ],
            messages_recorded=False,
        )

    @staticmethod
    def _infer_action(message: str) -> str:
        text = str(message or "").lower()
        if "approve" in text:
            return "approve_proposal"
        if "reject" in text or "decline" in text:
            return "reject_proposal"
        if "proposal" in text:
            return "show_proposals"
        if "maintenance" in text or "cron" in text:
            return "show_maintenance"
        if "dream" in text:
            return "show_dream"
        if "self" in text or "insight" in text:
            return "show_self"
        return "show_updates"

    @staticmethod
    def _extract_proposal_id(message: str) -> str:
        text = str(message or "").strip()
        for token in text.split():
            if len(token) >= 6 and token.isalnum():
                return token
        return ""
