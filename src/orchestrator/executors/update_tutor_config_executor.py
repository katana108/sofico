"""Executor for learner-initiated tutor (Sofico) configuration changes.

This is the tutor-side counterpart to ``update_user_model_executor``:
- ``update_user_model`` writes facts about the LEARNER to student_model /
  student_profile.
- ``update_tutor_config`` writes facts about the TUTOR (OCEAN traits and
  free-text style notes) to tutor.yaml.

Flow is two-turn with explicit confirmation. The first turn proposes a
concrete change (with numbers); the second turn confirms, cancels, or
amends. We never write tutor.yaml silently.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from llm_utils import llm_call
from .base import ExecutionResult

logger = logging.getLogger(__name__)


OCEAN_TRAITS = ("openness", "conscientiousness", "extraversion", "agreeableness", "emotional_stability")


_PARSE_SYSTEM = """You parse one learner turn about how the TUTOR (Sofico) should behave.

Your job is to decide what the learner is asking you to do with Sofico's
personality dials, and to return JSON ONLY.

Sofico has five OCEAN trait dials, each on a signed integer scale from -10 to +10:
- openness:           +10 exploratory/novelty-seeking … -10 conservative/closed
- conscientiousness:  +10 structured/disciplined      … -10 improvisational/loose
- extraversion:       +10 energetic/outward           … -10 quiet/reserved
- agreeableness:      +10 warm/cooperative            … -10 harder-edged/confrontational
- emotional_stability:+10 steady/calm                 … -10 reactive/labile

You will be given the CURRENT trait values and (optionally) a PENDING proposal
that was already shown to the learner. Use those as your starting point.

You must return ONE of these JSON shapes — nothing else, no prose, no fences:

1. The learner is proposing a new trait change (vague OR explicit):
{"action": "propose_ocean",
 "changes": [{"trait": "<trait_name>", "target": <int -10..10>}, ...],
 "rationale": "<one short phrase explaining the mapping>"}

2. The learner is asking for a stylistic adjustment that doesn't map onto OCEAN traits
   (e.g. "stop using metaphors", "no more cyberpunk references", "be more concrete"):
{"action": "propose_style", "text": "<concise style note to append to tutor.yaml>"}

3. There is a pending proposal and the learner is confirming it:
{"action": "confirm"}

4. There is a pending proposal and the learner is rejecting / cancelling it:
{"action": "cancel"}

5. There is a pending proposal and the learner is amending it (different traits or values):
   Return shape #1 (propose_ocean) or #2 (propose_style) with the new numbers — we treat
   amendments as fresh proposals.

6. The message isn't actually about tutor config:
{"action": "unclear"}

Mapping rules:
- Prefer OCEAN over style_note when the request maps cleanly onto a trait dimension.
  "be more strict" → agreeableness↓ + conscientiousness↑. "stop being so sweet" →
  agreeableness↓. "be more direct" → agreeableness↓ (lower agreeableness reads as
  harder-edged) and/or extraversion↑.
- Reserve style_note for stylistic requests that don't fit OCEAN: avoiding specific
  vocabulary, length preferences, specific formatting, references to particular
  framings ("stop the hacker metaphors").
- If the learner gives explicit numbers ("set agreeableness to -2"), use those exact
  numbers as targets.
- If the learner is vague ("less nice"), pick reasonable target values based on the
  CURRENT trait values you were given. Default magnitudes when unspecified:
    "slightly" / "a bit"  → move by ~1
    "more" / unspecified  → move by ~3
    "much" / "way more"   → move by ~5
- Always clamp targets to the range [-10, 10].
- Only propose traits the learner actually addressed. Don't touch dials they didn't
  mention.
- When you produce changes, include the EXPLICIT current→target so the human-facing
  reply can show the diff (we will read your "target" alongside the current value).
"""


_CONFIRM_VOICE_INSTRUCTION = "Confirm what you saved in one short sentence in your own voice. Don't be sycophantic. Be direct."
_PROPOSE_VOICE_INSTRUCTION = "Read back the proposed changes and ask the learner to confirm, amend, or cancel. One or two sentences. Stay in voice."
_CANCEL_VOICE_INSTRUCTION = "Acknowledge the cancellation in one short sentence in your own voice."
_UNCLEAR_VOICE_INSTRUCTION = "Briefly ask what they want adjusted about your style or persona. One sentence."


class UpdateTutorConfigExecutor:
    """Apply learner-requested adjustments to Sofico's tutor.yaml.

    OCEAN trait changes and free-text style notes go through a two-turn
    propose-then-confirm gate so the learner always sees the concrete numbers
    before they are written.
    """

    capability_name = "update_tutor_config"

    PENDING_KEY = "pending_tutor_change"
    PENDING_ACTION = "tutor_config_change_proposal"

    def execute(self, ctx, decision):
        user_id = ctx.turn.user_id
        message = ctx.turn.message

        current_ocean = self._current_ocean(ctx, user_id)
        pending = self._load_pending(ctx)
        parsed = self._parse(ctx, message, current_ocean, pending)
        action = str(parsed.get("action") or "").strip()

        if action == "confirm" and pending:
            return self._apply_pending(ctx, user_id, pending, message)

        if action == "cancel" and pending:
            return self._clear_pending(ctx, user_id, message)

        if action == "propose_ocean":
            return self._propose_ocean(ctx, user_id, parsed, current_ocean, message)

        if action == "propose_style":
            return self._propose_style(ctx, user_id, parsed, message)

        # Fall-through: unclear, or confirm/cancel with nothing pending.
        return self._reply_unclear(ctx, user_id, message)

    def _parse(
        self,
        ctx,
        message: str,
        current_ocean: Dict[str, int],
        pending: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        context_lines = [
            "CURRENT trait values (signed -10..10):",
            json.dumps(current_ocean, ensure_ascii=False),
        ]
        if pending:
            context_lines += [
                "",
                "PENDING proposal already shown to the learner:",
                json.dumps(pending, ensure_ascii=False),
            ]
        else:
            context_lines += ["", "PENDING proposal: none"]
        context_block = "\n".join(context_lines)

        try:
            resp = llm_call(
                model=ctx.session_response_service.model,
                max_tokens=400,
                system=_PARSE_SYSTEM,
                messages=[{"role": "user", "content": f"{context_block}\n\nLearner said:\n{message}"}],
                label="update-tutor-config-parse",
            )
            raw = "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("UpdateTutorConfigExecutor: parse failed: %s", exc)
            return {"action": "unclear"}

    def _propose_ocean(
        self,
        ctx,
        user_id: str,
        parsed: Dict[str, Any],
        current_ocean: Dict[str, int],
        original_message: str,
    ) -> ExecutionResult:
        changes = self._normalize_changes(parsed.get("changes"), current_ocean)
        if not changes:
            return self._reply_unclear(ctx, user_id, original_message)

        rationale = str(parsed.get("rationale") or "").strip()
        proposal = {
            "kind": "ocean",
            "changes": changes,
            "rationale": rationale,
            "proposed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        reply = self._voice_reply(
            ctx,
            user_id,
            instruction=_PROPOSE_VOICE_INSTRUCTION,
            context=self._propose_ocean_context(changes, rationale, original_message),
        )
        ctx.memory_service.add_message(user_id, "assistant", reply)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[reply],
            messages_recorded=True,
            state_delta={
                self.PENDING_KEY: proposal,
                "pending_action": self.PENDING_ACTION,
            },
        )

    def _propose_style(
        self,
        ctx,
        user_id: str,
        parsed: Dict[str, Any],
        original_message: str,
    ) -> ExecutionResult:
        text = str(parsed.get("text") or "").strip()
        if not text:
            return self._reply_unclear(ctx, user_id, original_message)

        proposal = {
            "kind": "style",
            "text": text,
            "proposed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "evidence": original_message,
        }
        reply = self._voice_reply(
            ctx,
            user_id,
            instruction=_PROPOSE_VOICE_INSTRUCTION,
            context=(
                f"The learner asked for a style change. The proposed style note to add is:\n{text}\n\n"
                "Read it back and ask them to confirm, amend, or cancel."
            ),
        )
        ctx.memory_service.add_message(user_id, "assistant", reply)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[reply],
            messages_recorded=True,
            state_delta={
                self.PENDING_KEY: proposal,
                "pending_action": self.PENDING_ACTION,
            },
        )

    def _apply_pending(
        self,
        ctx,
        user_id: str,
        pending: Dict[str, Any],
        original_message: str,
    ) -> ExecutionResult:
        kind = str(pending.get("kind") or "")
        try:
            if kind == "ocean":
                self._apply_ocean(ctx, user_id, pending.get("changes") or [])
                summary = self._summarize_ocean_changes(pending.get("changes") or [])
                context = f"You just updated your traits: {summary}"
            elif kind == "style":
                text = str(pending.get("text") or "").strip()
                if text:
                    ctx.tutor_config_service.append_learner_requested_style(
                        user_id, text, evidence=str(pending.get("evidence") or original_message)
                    )
                context = f"You just saved a new style note: {pending.get('text', '')}"
            else:
                return self._clear_pending(ctx, user_id, original_message)
        except Exception as exc:
            logger.warning("UpdateTutorConfigExecutor: apply failed: %s", exc)
            reply = "Got it, but I hit a snag saving that — try again?"
            ctx.memory_service.add_message(user_id, "assistant", reply)
            # Leave pending in place so the learner can retry the confirmation.
            return ExecutionResult(
                capability=self.capability_name,
                messages=[reply],
                messages_recorded=True,
            )

        reply = self._voice_reply(
            ctx,
            user_id,
            instruction=_CONFIRM_VOICE_INSTRUCTION,
            context=context,
        )
        ctx.memory_service.add_message(user_id, "assistant", reply)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[reply],
            messages_recorded=True,
            state_delta={self.PENDING_KEY: None, "pending_action": ""},
        )

    def _clear_pending(self, ctx, user_id: str, original_message: str) -> ExecutionResult:
        reply = self._voice_reply(
            ctx,
            user_id,
            instruction=_CANCEL_VOICE_INSTRUCTION,
            context=f"The learner said: {original_message!r}. They cancelled the pending tutor-config change.",
        )
        ctx.memory_service.add_message(user_id, "assistant", reply)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[reply],
            messages_recorded=True,
            state_delta={self.PENDING_KEY: None, "pending_action": ""},
        )

    def _reply_unclear(self, ctx, user_id: str, original_message: str) -> ExecutionResult:
        reply = self._voice_reply(
            ctx,
            user_id,
            instruction=_UNCLEAR_VOICE_INSTRUCTION,
            context=f"The learner said: {original_message!r}, but you couldn't tell what they want adjusted.",
        )
        ctx.memory_service.add_message(user_id, "assistant", reply)
        return ExecutionResult(
            capability=self.capability_name,
            messages=[reply],
            messages_recorded=True,
        )

    def _apply_ocean(self, ctx, user_id: str, changes: List[Dict[str, Any]]) -> None:
        config = dict(ctx.tutor_config_service.load_raw(user_id))
        ocean = dict(config.get("ocean") or {})
        # Seed from current resolved values so traits we didn't write are preserved
        # rather than dropping to defaults.
        for trait, value in self._current_ocean(ctx, user_id).items():
            ocean.setdefault(trait, value)
        for change in changes:
            trait = change.get("trait")
            if trait not in OCEAN_TRAITS:
                continue
            ocean[trait] = self._clamp(change.get("target"))
        config["ocean"] = ocean
        config["ocean_source"] = "explicit"
        ctx.tutor_config_service.save(user_id, config)

    def _propose_ocean_context(
        self,
        changes: List[Dict[str, Any]],
        rationale: str,
        original_message: str,
    ) -> str:
        diff_lines = []
        for change in changes:
            trait = str(change.get("trait", ""))
            current = change.get("current")
            target = change.get("target")
            diff_lines.append(f"{trait}: {current} → {target}")
        diff = "\n".join(diff_lines) if diff_lines else "(no concrete diff)"
        rationale_line = f"Mapping: {rationale}\n" if rationale else ""
        return (
            f"The learner said: {original_message!r}\n"
            f"Proposed OCEAN changes:\n{diff}\n"
            f"{rationale_line}"
            "Read this back, show them the concrete numbers, and ask them to confirm, amend, or cancel."
        )

    def _summarize_ocean_changes(self, changes: List[Dict[str, Any]]) -> str:
        parts = []
        for change in changes:
            trait = str(change.get("trait", ""))
            target = change.get("target")
            parts.append(f"{trait}={target}")
        return ", ".join(parts) if parts else "(no changes)"

    def _normalize_changes(
        self,
        raw: Any,
        current_ocean: Dict[str, int],
    ) -> List[Dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        seen: Dict[str, Dict[str, Any]] = {}
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            trait = str(entry.get("trait") or "").strip().lower()
            if trait not in OCEAN_TRAITS:
                continue
            target = self._clamp(entry.get("target"))
            current = int(current_ocean.get(trait, 0))
            if target == current:
                continue
            # Later occurrences of the same trait win, matching the order the
            # LLM proposed them.
            seen[trait] = {"trait": trait, "current": current, "target": target}
        return list(seen.values())

    def _clamp(self, value: Any) -> int:
        try:
            n = int(round(float(value)))
        except (TypeError, ValueError):
            return 0
        return max(-10, min(10, n))

    def _current_ocean(self, ctx, user_id: str) -> Dict[str, int]:
        try:
            resolved = ctx.tutor_config_service.resolve(user_id, bootstrap=ctx.bootstrap)
            ocean = resolved.get("ocean") or {}
            return {trait: int(ocean.get(trait, 0)) for trait in OCEAN_TRAITS}
        except Exception as exc:
            logger.warning("UpdateTutorConfigExecutor: could not read current OCEAN: %s", exc)
            return {trait: 0 for trait in OCEAN_TRAITS}

    def _load_pending(self, ctx) -> Optional[Dict[str, Any]]:
        pending = ctx.state.metadata.get(self.PENDING_KEY)
        if isinstance(pending, dict) and pending:
            return pending
        return None

    def _voice_reply(self, ctx, user_id: str, instruction: str, context: str) -> str:
        bootstrap = ctx.bootstrap
        resolved_tutor = ctx.tutor_config_service.resolve(user_id, bootstrap=bootstrap)
        tutor_name = str(resolved_tutor.get("name", "") or "Sofico").strip() or "Sofico"
        voice_prompt = str(resolved_tutor.get("voice_prompt", "") or "").strip()
        identity_block = (
            f"{bootstrap.teacher_soul}\n\n## Tutor Voice\n{voice_prompt}"
            if voice_prompt
            else bootstrap.teacher_soul
        )
        system = f"{identity_block}\n\nRules:\n- Sound like {tutor_name}.\n- {instruction}\n- No stage directions, no JSON."
        try:
            resp = llm_call(
                model=ctx.session_response_service.model,
                max_tokens=180,
                system=system,
                messages=[{"role": "user", "content": context}],
                label="update-tutor-config-voice",
            )
            return "".join(b.text for b in resp.content if hasattr(b, "text")).strip()
        except Exception:
            return "Tell me what you'd like me to adjust about my style."
