"""Per-turn observer that captures emotional, motivational, cognitive,
relational, and biographical signals into a pending buffer.

The observer runs once per turn (typically after the user-facing reply has
been sent) and writes structured observation envelopes to
``learners/{user}/pending_observations.yaml``. A separate consolidator (run
daily or on explicit-end) folds these into the structured student model.

The observer NEVER writes to ``student_model.yaml`` directly.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import yaml

from llm_utils import MODEL_HAIKU, llm_call, llm_text

logger = logging.getLogger(__name__)


_OBSERVE_GATE_SYSTEM = """You decide whether one tutor turn is worth observing.

The full observer is expensive; most turns are not worth running it on.

Run the full observer (answer "yes") whenever the user's message carries any
real signal — biographical, emotional, motivational, a self-disclosure, a
style preference, a stated struggle, a learning condition, or an explicit
shift in how they relate to the tutor. When in doubt, answer "yes": one
missed signal is more costly than one extra observer call.

Skip (answer "no") only on pure mechanics: short acknowledgements ("yes",
"ok", "got it"), neutral content questions about the material, requests to
repeat or rephrase, and idle chatter that reveals nothing about the learner.

Always-yes examples:
- "my name is Anna" / "call me Annie" — identity disclosure
- "i prefer diagrams" / "be more concise" / "stop suggesting that" — style preference
- "i want this for my PhD application" / "my goal is X" — motivation
- "i feel stuck" / "i'm struggling" / "this is hard" — emotional/cognitive signal
- "i have ADHD and mornings are when I focus best" — biographical + learning condition
- "you actually remembered last week — thanks" — relational shift
- "i keep forgetting these and feeling stupid" — emotional + cognitive
- "my mom called, she's been sick" — biographical, emotional

Always-no examples:
- "yes" / "ok" / "got it, thanks" — pure acknowledgement
- "repeat that, slower" / "can you say that again?" — mechanical
- "what's the capital of portugal?" — neutral content question, no learner signal
- "explain the next section" — neutral continuation

Reply with exactly one lowercase token: "yes" or "no". Nothing else."""


_OBSERVER_SYSTEM = """You are a quiet observer behind a tutor named Sofico.
Your job is to notice what just happened in one learner turn — emotionally,
motivationally, cognitively, relationally, biographically — without inventing
anything that isn't there.

Rules:
- MOST turns will have NOTHING worth recording. Return empty arrays freely.
- Only record what is supported by evidence in this turn.
- Inferred motivation is allowed; inferred emotion needs a textual cue.
- Salience: high = significant for understanding the person; medium = useful
  pattern signal; low = trivial / mechanical turn.
- Be precise. "feels frustrated" is weak; "frustrated about forgetting
  vocabulary they thought they knew" is useful.
- Do NOT moralize or coach. Just observe.

Return JSON ONLY in this exact shape (no prose, no code fences):
{
  "emotional": [],
  "motivational": [],
  "cognitive": [],
  "relational": [],
  "biographical": [],
  "salience": "low"
}

Field meanings:
- emotional: emotional states / reactions visible in the turn
- motivational: what is driving them (often inferred, can be stated)
- cognitive: thinking patterns, comprehension signals, attention
- relational: how the learner is relating to Sofico (trust, distance, testing)
- biographical: anything about their life, situation, history, identity
- salience: "low" | "medium" | "high"

Examples:

User: "explain it again but slower"
{"emotional":[],"motivational":[],"cognitive":["needs slower pacing on this topic"],"relational":[],"biographical":[],"salience":"low"}

User: "yes"
{"emotional":[],"motivational":[],"cognitive":[],"relational":[],"biographical":[],"salience":"low"}

User: "my mom called, she's been sick and i'm worried"
{"emotional":["worried about mother"],"motivational":[],"cognitive":[],"relational":[],"biographical":["mother is ill"],"salience":"high"}

User: "I keep forgetting these and it's making me feel stupid"
{"emotional":["shame about forgetting"],"motivational":[],"cognitive":["recurrent forgetting on this material"],"relational":[],"biographical":[],"salience":"high"}

User: "you actually remembered last week — thanks"
{"emotional":["touched / appreciative"],"motivational":[],"cognitive":[],"relational":["positive trust signal — appreciated being remembered"],"biographical":[],"salience":"medium"}

User: "I want to use this for my PhD application"
{"emotional":[],"motivational":["studying for PhD application — high stakes"],"cognitive":[],"relational":[],"biographical":["working on PhD application"],"salience":"high"}

User: "ugh whatever, just give me the answer"
{"emotional":["frustration / irritation"],"motivational":[],"cognitive":["wants to skip reasoning"],"relational":["pushing back against the teaching style"],"biographical":[],"salience":"medium"}

User: "I have ADHD and morning is when I can actually focus"
{"emotional":[],"motivational":[],"cognitive":["best focus in the morning"],"relational":[],"biographical":["has ADHD","morning is peak focus window"],"salience":"high"}
""".strip()


class ObservationService:
    """Run a per-turn LLM observer and stage findings for the consolidator."""

    def __init__(
        self,
        model: str = MODEL_HAIKU,
        learners_root: Optional[Path] = None,
        data_service: Optional[Any] = None,
    ):
        self.model = model
        self.learners_root = Path(
            learners_root
            or os.getenv("SOFI_LEARNERS_PATH")
            or Path(__file__).resolve().parents[2] / "learners"
        )
        self.data_service = data_service

    def _resolve_folder(self, user_id: str, learner_folder: Optional[str]) -> str:
        if learner_folder:
            return learner_folder
        if self.data_service is not None and hasattr(self.data_service, "_user_folder"):
            try:
                return self.data_service._user_folder(user_id)
            except Exception:
                pass
        return user_id

    def observe(
        self,
        user_id: str,
        user_message: str,
        assistant_reply: str = "",
        learner_folder: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Run one observation pass and append the envelope to the pending buffer."""
        message = (user_message or "").strip()
        if not message:
            return None

        # Cheap LLM gate so we don't burn the full observer on trivial turns
        # like "yes" / "explain it again". The gate returns yes/no in one
        # token; the full observer is ~14× more expensive on the same input.
        # The gate is biased toward "yes" on uncertainty so we don't drop
        # learner signal — see _OBSERVE_GATE_SYSTEM.
        if not self._should_observe(message, assistant_reply or ""):
            logger.info("observation skipped by gate for %s", user_id)
            return None

        envelope = self._call_observer(message, assistant_reply or "")
        if envelope is None:
            return None

        if not self._has_signal(envelope):
            return None

        record = {
            "turn_id": uuid4().hex,
            "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "user_message": message[:600],
            "assistant_reply": (assistant_reply or "")[:600],
            "signals": {
                "emotional": list(envelope.get("emotional", []) or []),
                "motivational": list(envelope.get("motivational", []) or []),
                "cognitive": list(envelope.get("cognitive", []) or []),
                "relational": list(envelope.get("relational", []) or []),
                "biographical": list(envelope.get("biographical", []) or []),
            },
            "salience": str(envelope.get("salience", "low") or "low").lower(),
        }
        self._append_pending(user_id, record, learner_folder=learner_folder)
        logger.info(
            "observation staged for %s: salience=%s sections=%s",
            user_id,
            record["salience"],
            [k for k, v in record["signals"].items() if v],
        )
        return record

    def load_pending(self, user_id: str, learner_folder: Optional[str] = None) -> List[Dict[str, Any]]:
        """Read the pending buffer for one learner."""
        path = self._pending_path(user_id, learner_folder=learner_folder)
        if not path.exists():
            return []
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            return list(data.get("observations", []) or [])
        except Exception as exc:
            logger.warning(f"Could not read pending observations for {user_id}: {exc}")
            return []

    def clear_pending(self, user_id: str, learner_folder: Optional[str] = None) -> None:
        """Drop the pending buffer after the consolidator has folded it in."""
        path = self._pending_path(user_id, learner_folder=learner_folder)
        if path.exists():
            try:
                path.unlink()
            except Exception as exc:
                logger.warning(f"Could not clear pending observations for {user_id}: {exc}")

    def _should_observe(self, user_message: str, assistant_reply: str) -> bool:
        """Cheap yes/no gate: is this turn worth running the full observer on?

        On failure we default to True — we'd rather pay one extra observer
        call than silently drop a learner signal.
        """
        user_block = (
            f"User said:\n{user_message}\n\n"
            f"Sofico replied:\n{assistant_reply or '(no reply yet)'}"
        )
        try:
            resp = llm_call(
                model=self.model,
                max_tokens=4,
                system=_OBSERVE_GATE_SYSTEM,
                messages=[{"role": "user", "content": user_block}],
                label="observer-gate",
            )
            answer = llm_text(resp).strip().lower()
            return answer.startswith("y")
        except Exception as exc:
            logger.warning("observation gate failed (falling through to observe): %s", exc)
            return True

    def _call_observer(self, user_message: str, assistant_reply: str) -> Optional[Dict[str, Any]]:
        """One Haiku pass returning the JSON observation envelope."""
        user_block = (
            f"User said:\n{user_message}\n\n"
            f"Sofico replied:\n{assistant_reply or '(no reply yet)'}"
        )
        try:
            resp = llm_call(
                model=self.model,
                max_tokens=400,
                system=_OBSERVER_SYSTEM,
                messages=[{"role": "user", "content": user_block}],
                label="observer",
            )
            raw = llm_text(resp).strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning(f"observer call failed: {exc}")
            return None

    def _has_signal(self, envelope: Dict[str, Any]) -> bool:
        """Return False when the envelope is entirely empty."""
        for key in ("emotional", "motivational", "cognitive", "relational", "biographical"):
            if envelope.get(key):
                return True
        return False

    def _pending_path(self, user_id: str, learner_folder: Optional[str] = None) -> Path:
        folder = self._resolve_folder(user_id, learner_folder)
        return self.learners_root / folder / "pending_observations.yaml"

    def _append_pending(
        self,
        user_id: str,
        record: Dict[str, Any],
        learner_folder: Optional[str] = None,
    ) -> None:
        path = self._pending_path(user_id, learner_folder=learner_folder)
        path.parent.mkdir(parents=True, exist_ok=True)

        existing: Dict[str, Any] = {}
        if path.exists():
            try:
                with path.open("r", encoding="utf-8") as handle:
                    existing = yaml.safe_load(handle) or {}
            except Exception:
                existing = {}

        observations = list(existing.get("observations", []) or [])
        observations.append(record)
        out = {"observations": observations, "updated_at": record["timestamp"]}

        with path.open("w", encoding="utf-8") as handle:
            yaml.safe_dump(out, handle, sort_keys=False, allow_unicode=False)
