"""Executors for explain/converse turns."""

from __future__ import annotations

from ..reflection_engine import SessionReflectionInput
from .base import ExecutionResult


class ConversationExecutor:
    """Handle explain and converse capabilities through one shared path."""

    capability_name = "converse"

    def execute(self, ctx, decision):
        capability = decision.capability or self.capability_name
        user_id = ctx.turn.user_id
        workflow_service = getattr(ctx, "learning_workflow_service", None)

        if workflow_service and ctx.explanation_handler.is_active(user_id):
            active_outcome = workflow_service.maybe_continue_active_explanation(
                user_id=user_id,
                user_input=ctx.turn.message,
                current_focus=ctx.state.current_focus,
                bootstrap=ctx.bootstrap,
                target=decision.target,
            )
            if active_outcome:
                reflection_input = None
                if hasattr(ctx.explanation_handler, "take_last_completed_explanation"):
                    completed = ctx.explanation_handler.take_last_completed_explanation(user_id)
                    if completed:
                        reflection_input = self._build_explanation_reflection(user_id, completed)
                return ExecutionResult(
                    capability=capability,
                    messages=active_outcome.messages,
                    state_delta=active_outcome.state_delta,
                    reflection_input=reflection_input,
                    messages_recorded=True,
                )

        document_answer_service = getattr(ctx, "document_answer_service", None)
        document_answer = None
        if document_answer_service:
            document_answer = document_answer_service.try_answer(
                user_id=user_id,
                user_input=ctx.turn.message,
                capability=capability,
                bootstrap=ctx.bootstrap,
                current_focus=ctx.state.current_focus,
                turn_decision={
                    "capability": decision.capability,
                    "intent": decision.intent,
                    "target": decision.target,
                },
            )
        if document_answer:
            return ExecutionResult(
                capability=capability,
                messages=document_answer.messages,
                state_delta=document_answer.state_delta,
                messages_recorded=True,
            )

        llm_confident = decision.source == "llm" and decision.confidence >= 0.6
        ingest_intent = decision.intent in {"save_new_material", "ingest_material", "paste_content"}
        ingest_service = getattr(ctx, "ingest_workflow_service", None)

        if not (llm_confident and not ingest_intent):
            if ingest_service and ingest_service.should_start_capture(
                user_id=ctx.turn.user_id,
                user_input=ctx.turn.message,
                capability=capability,
                current_focus=ctx.state.current_focus,
            ):
                outputs = ctx.hooks.start_capture("explain", ctx.turn.message, None)
                return ExecutionResult(
                    capability=capability,
                    messages=outputs,
                    messages_recorded=False,
                )

            if ingest_service and ingest_service.should_auto_capture(
                user_id=ctx.turn.user_id,
                user_input=ctx.turn.message,
                capability=capability,
            ):
                inferred_intent = "explain" if capability == "explain" else "ingest_material"
                outputs = ctx.hooks.start_capture(
                    inferred_intent,
                    ctx.turn.message,
                    [ctx.turn.message],
                )
                return ExecutionResult(
                    capability=capability,
                    messages=outputs,
                    messages_recorded=False,
                )

        if capability == "explain":
            if not workflow_service:
                return ExecutionResult(
                    capability=capability,
                    messages=["I know this should enter explanation mode, but the learning workflow service is not wired in yet."],
                    messages_recorded=False,
                )
            explanation_outcome = workflow_service.try_start_explanation(
                user_id=user_id,
                user_input=ctx.turn.message,
                current_focus=ctx.state.current_focus,
                bootstrap=ctx.bootstrap,
                target=decision.target,
            )
            if explanation_outcome:
                return ExecutionResult(
                    capability=capability,
                    messages=explanation_outcome.messages,
                    state_delta=explanation_outcome.state_delta,
                    messages_recorded=True,
                )

        if (
            capability == "converse"
            and workflow_service
            and workflow_service.should_continue_from_focus(
                user_input=ctx.turn.message,
                current_focus=ctx.state.current_focus,
            )
        ):
            explanation_outcome = workflow_service.try_start_explanation(
                user_id=user_id,
                user_input=ctx.turn.message,
                current_focus=ctx.state.current_focus,
                bootstrap=ctx.bootstrap,
                target=decision.target,
            )
            if explanation_outcome:
                return ExecutionResult(
                    capability=capability,
                    messages=explanation_outcome.messages,
                    state_delta=explanation_outcome.state_delta,
                    messages_recorded=True,
                )

        # Only refresh focus when the interpreter actually named a saved topic
        # or document. Refreshing on every turn lets a stop-word-stripped LLM
        # picker drag focus onto a semantically-close topic (e.g. "how are
        # you feeling today?" → philosophy-of-consciousness), which then
        # persists to disk and contaminates every subsequent turn.
        target = decision.target or {}
        state_delta = {}
        if isinstance(target, dict) and (
            (target.get("topic") or "").strip()
            or (target.get("document_hint") or "").strip()
            or (target.get("artifact_hint") or "").strip()
        ):
            focus = ctx.focus_service.focus_from_interpreter_target(
                user_id=ctx.turn.user_id,
                user_input=ctx.turn.message,
                current_focus=ctx.state.current_focus,
                target=target,
            )
            if focus:
                state_delta["focus"] = ctx.focus_service.focus_to_dict(focus)

        reply_service = getattr(ctx, "reply_composer_service", None)
        if not reply_service:
            return ExecutionResult(
                capability=capability,
                messages=["I know how to continue the conversation, but the reply composer is not wired in yet."],
                messages_recorded=False,
            )
        reply = reply_service.compose_teacher_reply(
            user_id=ctx.turn.user_id,
            user_input=ctx.turn.message,
            capability=capability,
            bootstrap=ctx.bootstrap,
            current_focus=ctx.state.current_focus,
            target=decision.target,
        )
        return ExecutionResult(
            capability=capability,
            messages=[reply],
            state_delta=state_delta,
            messages_recorded=False,
        )

    def _build_explanation_reflection(self, user_id: str, session: dict) -> SessionReflectionInput | None:
        topic = session.get("topic", "")
        history = session.get("history", []) or []
        learner_turns = sum(1 for item in history if item.get("role") == "user")
        if not topic:
            return None

        observations = [f"The learner engaged in an explanation session on {topic}."]
        if learner_turns > 2:
            observations.append(f"They asked multiple follow-up questions while learning {topic}.")

        return SessionReflectionInput(
            user_id=user_id,
            summary=f"The learner completed an explanation walkthrough on {topic}.",
            observations=observations,
            progress_notes=[f"Worked through {topic} in explanation mode."],
        )
