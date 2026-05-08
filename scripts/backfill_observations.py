"""One-off backfill: stream a learner's existing conversation through the
per-turn observer, then consolidate into the structured student model.

Usage:
    python scripts/backfill_observations.py <user_folder> [--dry-run] [--limit N]

Examples:
    # Dry run — observe but DON'T fold into student_model.yaml
    python scripts/backfill_observations.py anna --dry-run

    # Real backfill over all turns
    python scripts/backfill_observations.py anna

    # Cap at first 50 user turns (useful while iterating on the prompts)
    python scripts/backfill_observations.py anna --limit 50

This issues one Haiku call per non-empty user turn, then 8 Sonnet calls during
consolidation. The pending buffer is cleared on success.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env")

from services.consolidator_service import ConsolidatorService  # noqa: E402
from services.observation_service import ObservationService  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("backfill")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_folder", help="Folder name under learners/, e.g. 'anna'")
    parser.add_argument("--dry-run", action="store_true", help="Stage observations only, skip consolidation")
    parser.add_argument("--limit", type=int, default=0, help="Cap on user turns (0 = no limit)")
    args = parser.parse_args()

    learners_root = Path(os.getenv("SOFI_LEARNERS_PATH") or ROOT / "learners")
    folder = args.user_folder
    convo_path = learners_root / folder / "conversation.yaml"
    if not convo_path.exists():
        logger.error("conversation.yaml not found at %s", convo_path)
        return 1

    with convo_path.open("r", encoding="utf-8") as handle:
        convo = yaml.safe_load(handle) or {}
    messages = convo.get("messages", []) or []

    observer = ObservationService(learners_root=learners_root)
    consolidator = ConsolidatorService(
        observation_service=observer,
    )

    pairs = _user_assistant_pairs(messages)
    if args.limit:
        pairs = pairs[: args.limit]

    logger.info("Backfilling %d user turns for %s", len(pairs), folder)
    observed = 0
    for idx, (user_msg, assistant_msg) in enumerate(pairs, start=1):
        record = observer.observe(
            user_id=folder,
            user_message=user_msg,
            assistant_reply=assistant_msg,
            learner_folder=folder,
        )
        if record is not None:
            observed += 1
        if idx % 10 == 0:
            logger.info("  ... %d/%d turns processed (%d staged)", idx, len(pairs), observed)
    logger.info("Observation pass done: %d / %d turns produced signal", observed, len(pairs))

    if args.dry_run:
        logger.info("Dry run — stopping before consolidation. Pending buffer is on disk.")
        return 0

    outcome = consolidator.consolidate(user_id=folder, learner_folder=folder)
    logger.info("Consolidation done: %s", outcome)
    return 0


def _user_assistant_pairs(messages):
    """Pair each user turn with the next assistant turn (or empty string)."""
    pairs = []
    i = 0
    while i < len(messages):
        msg = messages[i] or {}
        if msg.get("role") == "user":
            content = (msg.get("content") or "").strip()
            assistant_reply = ""
            j = i + 1
            while j < len(messages):
                nxt = messages[j] or {}
                if nxt.get("role") == "assistant":
                    assistant_reply = (nxt.get("content") or "").strip()
                    break
                if nxt.get("role") == "user":
                    break
                j += 1
            if content:
                pairs.append((content, assistant_reply))
        i += 1
    return pairs


if __name__ == "__main__":
    sys.exit(main())
