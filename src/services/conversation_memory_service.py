"""
Conversation Memory Service
Manages three layers of memory for each learner:

1. In-session conversation buffer (persisted to conversation.yaml every turn)
2. Post-session summaries (written to memory.yaml.session_history after each session)
3. Weekly learning reports (auto-generated after 7 days)

A "session" ends when:
- The user explicitly ends a study session ("end", "quit")
- 10 minutes pass with no messages — detected on the next incoming turn,
  on pod startup scan, or by the nightly backstop cron

Durability rules:
- All session timing lives on disk in session_state.yaml. RAM is just a cache.
  Pod restarts and skipped days never lose a session boundary.
- end_session: LLM call → 1 retry → heuristic fallback. We always produce a
  meaningful summary. We NEVER write the placeholder "summary could not be
  generated" — that destroyed real session history.
- The conversation buffer is preserved until a summary is appended to
  memory.yaml. If everything fails, session_state stays put so the next sweep
  retries with the same buffer.
- session_history retention: 90 days (not a fixed count).
"""

import json
import logging
import os
import re
import uuid
from datetime import datetime, date, timedelta, timezone
from typing import Optional

import anthropic

from llm_utils import MODEL_DEFAULT, llm_text

logger = logging.getLogger(__name__)

SESSION_TIMEOUT_MINUTES = 10
SESSION_HISTORY_RETENTION_DAYS = 90
WEEKLY_REPORT_DAY_OF_WEEK = "sun"
WEEKLY_REPORT_HOUR = 12
WEEKLY_REPORT_MINUTE = 0


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        text = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except Exception:
        return None


class ConversationMemoryService:

    def __init__(self, data_service):
        self.data_service = data_service
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

        # RAM cache only — disk is the source of truth.
        self._buffers = {}        # user_id -> list[{role, content, timestamp}]

    # ── Conversation buffer ───────────────────────────────────────────────────

    def _restore_if_needed(self, user_id: str):
        """Load saved conversation buffer from disk if not yet in memory."""
        if user_id not in self._buffers:
            try:
                saved = self.data_service.load_conversation(user_id)
                if saved:
                    self._buffers[user_id] = saved
            except Exception as e:
                logger.warning(f"Could not restore conversation for {user_id}: {e}")

    def _load_session_state(self, user_id: str) -> dict:
        """Load durable session timing for one learner."""
        if not hasattr(self.data_service, "load_session_state"):
            return {}
        try:
            return self.data_service.load_session_state(user_id) or {}
        except Exception as e:
            logger.warning(f"Could not load session state for {user_id}: {e}")
            return {}

    def _save_session_state(self, user_id: str, state: dict):
        """Persist durable session timing for one learner."""
        if not hasattr(self.data_service, "save_session_state"):
            return
        try:
            self.data_service.save_session_state(user_id, state)
        except Exception as e:
            logger.warning(f"Could not save session state for {user_id}: {e}")

    def _clear_session_state(self, user_id: str):
        if not hasattr(self.data_service, "clear_session_state"):
            return
        try:
            self.data_service.clear_session_state(user_id)
        except Exception as e:
            logger.warning(f"Could not clear session state for {user_id}: {e}")

    def _touch_session(self, user_id: str):
        """Record activity timestamps on disk so timeouts survive restarts."""
        now = _utc_now()
        state = self._load_session_state(user_id)
        if not state.get("session_id") or not state.get("session_started_at"):
            state["session_id"] = uuid.uuid4().hex
            state["session_started_at"] = _iso(now)
        state["last_activity_at"] = _iso(now)
        state.pop("summary_pending", None)
        self._save_session_state(user_id, state)

    def add_message(self, user_id: str, role: str, content: str):
        """Add a message to the buffer and persist to disk."""
        self._restore_if_needed(user_id)
        if user_id not in self._buffers:
            self._buffers[user_id] = []

        self._buffers[user_id].append({
            "role": role,
            "content": content,
            "timestamp": _iso(_utc_now()),
        })

        # Trim to last 50 messages
        if len(self._buffers[user_id]) > 50:
            self._buffers[user_id] = self._buffers[user_id][-50:]

        # Persist so history survives restarts and deploys
        try:
            self.data_service.save_conversation(user_id, self._buffers[user_id])
        except Exception as e:
            logger.warning(f"Could not persist conversation for {user_id}: {e}")

        self._touch_session(user_id)

    def get_history(self, user_id: str) -> list:
        """Return conversation history in LLM messages format (no timestamps)."""
        self._restore_if_needed(user_id)
        return [
            {"role": m["role"], "content": m["content"]}
            for m in self._buffers.get(user_id, [])
        ]

    def add_system_note(self, user_id: str, content: str):
        """Persist a short internal breadcrumb in the conversation buffer."""
        self.add_message(user_id, "assistant", f"[system-note] {content}")

    def check_timeout(self, user_id: str) -> bool:
        """If disk shows >10 minutes since last activity, close the session.

        Returns True if a session was closed.
        """
        state = self._load_session_state(user_id)
        last = _parse_iso(state.get("last_activity_at", ""))
        if not last:
            return False
        elapsed = (_utc_now() - last).total_seconds()
        if elapsed > SESSION_TIMEOUT_MINUTES * 60:
            logger.info(f"Session timed out for {user_id} after {elapsed:.0f}s, closing")
            self.end_session(user_id)
            return True
        return False

    def sweep_idle_sessions(self) -> int:
        """Close any learner sessions idle past the timeout. Returns count closed."""
        if not hasattr(self.data_service, "list_learner_folders"):
            return 0
        closed = 0
        for user_id in self.data_service.list_learner_folders() or []:
            try:
                if self.check_timeout(user_id):
                    closed += 1
            except Exception as e:
                logger.warning(f"Idle sweep failed for {user_id}: {e}")
        if closed:
            logger.info(f"Idle sweep closed {closed} sessions.")
        return closed

    def flush_active_sessions(self) -> int:
        """Force-close every active session — used by SIGTERM handlers."""
        if not hasattr(self.data_service, "list_learner_folders"):
            return 0
        closed = 0
        for user_id in self.data_service.list_learner_folders() or []:
            state = self._load_session_state(user_id)
            if not state.get("session_id"):
                continue
            try:
                self.end_session(user_id)
                closed += 1
            except Exception as e:
                logger.warning(f"Flush failed for {user_id}: {e}")
        return closed

    def end_session(self, user_id: str):
        """Close a session: produce a real summary (LLM + retry + heuristic), persist it.

        The buffer is preserved until the summary is appended to memory.yaml.
        If both LLM attempts fail and we fall back to the heuristic, we still
        write a meaningful summary — we never persist the placeholder string
        that previously destroyed real history.
        """
        self._restore_if_needed(user_id)
        buffer = self._buffers.get(user_id, [])
        if len(buffer) < 2:
            self._clear_session_state(user_id)
            return

        summary = self._summarize_with_retry(user_id, buffer)
        if not summary:
            # Persist a heuristic summary so the day is not lost.
            summary = self._heuristic_summary(buffer)
        try:
            self._save_session_summary(user_id, summary)
            logger.info(f"Session summary saved for {user_id}")
        except Exception as e:
            # If we cannot even write the summary, keep the buffer + session
            # state so the next sweep retries.
            logger.error(f"Failed to persist session summary for {user_id}: {e}")
            state = self._load_session_state(user_id)
            state["summary_pending"] = True
            self._save_session_state(user_id, state)
            return

        # Keep last 30 messages so the next session starts with context.
        self._buffers[user_id] = buffer[-30:]
        try:
            self.data_service.save_conversation(user_id, self._buffers[user_id])
        except Exception as e:
            logger.warning(f"Could not persist trimmed conversation for {user_id}: {e}")

        self._clear_session_state(user_id)

    # ── Weekly report ─────────────────────────────────────────────────────────

    def _memory_metadata(self, memory: dict) -> dict:
        metadata = dict(memory.get("metadata", {}) or {})
        memory["metadata"] = metadata
        return metadata

    def _flag_canonical_refresh(self, memory: dict) -> None:
        """Mark memory.yaml as having new evidence to fold into canonical files."""
        metadata = self._memory_metadata(memory)
        metadata["canonical_refresh_needed_at"] = _iso(_utc_now())

    def is_weekly_report_due(self, user_id: str) -> bool:
        """Return True if 7+ days have passed since the last weekly report."""
        memory = self.data_service.load_memory(user_id)
        weekly = memory.get("weekly_summaries", [])

        if not weekly:
            # Only generate if at least 2 sessions exist (enough data to be meaningful)
            return len(memory.get("session_history", [])) >= 2

        last_date_str = weekly[-1].get("generated_date", "")
        if not last_date_str:
            return True
        try:
            last_date = date.fromisoformat(last_date_str)
            return (date.today() - last_date).days >= 7
        except ValueError:
            return True

    def generate_and_save_weekly_report(self, user_id: str) -> Optional[str]:
        """
        Generate a weekly learning report. Saves to memory.yaml.
        Returns Slack-formatted report text, or None if not enough data.
        """
        memory = self.data_service.load_memory(user_id)
        sessions = memory.get("session_history", [])[-10:]
        psych = memory.get("psychological_profile", {})

        if not sessions:
            return None

        sessions_text = "\n\n".join([
            f"Date: {s.get('date', 'unknown')}\n"
            f"Topics: {', '.join(s.get('topics', []))}\n"
            f"Summary: {s.get('summary', '')}\n"
            f"Struggles: {', '.join(s.get('struggles', []))}\n"
            f"Strengths: {', '.join(s.get('strengths', []))}\n"
            f"Psychological note: {s.get('psychological_notes', '')}"
            for s in sessions
        ])

        prompt = f"""You are generating a weekly learning report for a student. Be warm, specific, and insightful — not clinical.

Recent session data:
{sessions_text}

Known psychological profile so far:
{json.dumps(psych, indent=2) if psych else "Not yet established"}

Write a weekly report covering:
1. *What was learned* — specific topics and key concepts
2. *Patterns of struggle* — specific, not generic
3. *Patterns of strength* — what they're doing well
4. *Psychological observations* — learning tendencies, resistance patterns, best strategies noticed
5. *One specific recommendation* for the coming week

Format for Slack (use *bold* for section headers). Start with:
📊 *Weekly Learning Report — {date.today().strftime("%B %d, %Y")}*

Max 350 words. Human and direct — not a performance review."""

        try:
            response = self.client.messages.create(
                model=MODEL_DEFAULT,
                max_tokens=700,
                messages=[{"role": "user", "content": prompt}]
            )
            report_text = llm_text(response)
        except Exception as e:
            logger.error(f"Failed to generate weekly report: {e}")
            return None

        # Update psychological profile based on all recent sessions
        psych_update = self._update_psychological_profile(sessions, psych)

        # Save to memory
        report_id = uuid.uuid4().hex
        memory.setdefault("weekly_summaries", []).append({
            "report_id": report_id,
            "generated_date": date.today().isoformat(),
            "generated_at": _iso(_utc_now()),
            "report": report_text,
            "sessions_covered": len(sessions),
            "offered_at": "",
            "seen_at": "",
            "dismissed_at": "",
        })
        memory["weekly_summaries"] = memory["weekly_summaries"][-12:]  # ~3 months

        if psych_update:
            memory["psychological_profile"] = psych_update
        self._flag_canonical_refresh(memory)

        self.data_service.save_memory(user_id, memory)
        logger.info(f"Weekly report generated and saved for {user_id}")
        return report_text

    def generate_due_weekly_reports(self) -> list[dict]:
        """Generate reports for every learner whose weekly report is due."""
        if not hasattr(self.data_service, "list_learner_folders"):
            return []
        generated = []
        for user_id in self.data_service.list_learner_folders() or []:
            try:
                if not self.is_weekly_report_due(user_id):
                    continue
                report = self.generate_and_save_weekly_report(user_id)
                if report:
                    generated.append({"user_id": user_id, "report": report})
            except Exception as exc:
                logger.warning(f"Weekly report generation failed for {user_id}: {exc}")
        return generated

    def get_latest_unseen_weekly_report(self, user_id: str) -> Optional[dict]:
        """Return the newest weekly report that has not been seen or dismissed."""
        memory = self.data_service.load_memory(user_id) or {}
        weekly = list(memory.get("weekly_summaries", []) or [])
        for entry in reversed(weekly):
            if entry.get("seen_at") or entry.get("dismissed_at"):
                continue
            return dict(entry)
        return None

    def get_latest_weekly_report(self, user_id: str) -> Optional[dict]:
        """Return the newest weekly report, whether or not it was already seen."""
        memory = self.data_service.load_memory(user_id) or {}
        weekly = list(memory.get("weekly_summaries", []) or [])
        if not weekly:
            return None
        return dict(weekly[-1])

    def get_weekly_report_by_id(self, user_id: str, report_id: str) -> Optional[dict]:
        """Load one stored weekly report by stable id."""
        memory = self.data_service.load_memory(user_id) or {}
        for entry in reversed(list(memory.get("weekly_summaries", []) or [])):
            if str(entry.get("report_id", "") or "") == str(report_id or ""):
                return dict(entry)
        return None

    def mark_weekly_report_offered(self, user_id: str, report_id: str) -> None:
        self._mark_weekly_report_field(user_id, report_id, "offered_at", _iso(_utc_now()))

    def mark_weekly_report_seen(self, user_id: str, report_id: str) -> None:
        self._mark_weekly_report_field(user_id, report_id, "seen_at", _iso(_utc_now()))

    def mark_weekly_report_dismissed(self, user_id: str, report_id: str) -> None:
        self._mark_weekly_report_field(user_id, report_id, "dismissed_at", _iso(_utc_now()))

    def _mark_weekly_report_field(self, user_id: str, report_id: str, field: str, value: str) -> None:
        """Update one lifecycle field on a weekly report entry."""
        memory = self.data_service.load_memory(user_id) or {}
        updated = False
        weekly = list(memory.get("weekly_summaries", []) or [])
        for entry in weekly:
            if str(entry.get("report_id", "") or "") != str(report_id or ""):
                continue
            entry[field] = value
            updated = True
            break
        if updated:
            memory["weekly_summaries"] = weekly
            self.data_service.save_memory(user_id, memory)

    # ── Memory context for system prompt ──────────────────────────────────────

    def get_memory_context(self, user_id: str) -> str:
        """
        Return a formatted block to inject into the system prompt.
        Includes: psychological profile, last 3 sessions, latest weekly summary.
        """
        memory = self.data_service.load_memory(user_id)
        if not memory:
            return ""

        parts = []

        # Psychological profile
        psych = memory.get("psychological_profile", {})
        if psych:
            parts.append("## What You Know About This Learner")
            if psych.get("learning_style"):
                parts.append(f"- Learning style: {psych['learning_style']}")
            if psych.get("strengths"):
                parts.append(f"- Strengths: {', '.join(psych['strengths'][:4])}")
            if psych.get("growth_areas"):
                parts.append(f"- Growth areas: {', '.join(psych['growth_areas'][:4])}")
            if psych.get("resistance_patterns"):
                parts.append(f"- Watch for: {', '.join(psych['resistance_patterns'][:3])}")
            if psych.get("best_strategies"):
                parts.append(f"- What works: {', '.join(psych['best_strategies'][:3])}")

        # Last 3 session summaries
        sessions = memory.get("session_history", [])[-3:]
        if sessions:
            parts.append("\n## Recent Sessions")
            for s in reversed(sessions):
                struggles = ", ".join(s.get("struggles", [])) or "nothing noted"
                parts.append(
                    f"- {s.get('date', '')}: {s.get('summary', '')} "
                    f"(struggled with: {struggles})"
                )

        # Latest weekly summary (shortened)
        weekly = memory.get("weekly_summaries", [])
        if weekly:
            latest = weekly[-1]
            report = latest.get("report", "")
            if len(report) > 400:
                report = report[:400] + "..."
            parts.append(f"\n## Latest Weekly Summary ({latest.get('generated_date', '')})")
            parts.append(report)

        return "\n".join(parts)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _parse_json(self, text: str) -> dict:
        """Extract a JSON object from LLM response, tolerating markdown fences and minor syntax issues."""
        text = text.strip()
        # Strip markdown code fences (```json ... ``` or ``` ... ```)
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
        # Try direct parse
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # Try to extract the first {...} block
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
        raise ValueError(f"Could not parse JSON: {text[:120]}")

    def _summarize_with_retry(self, user_id: str, buffer: list) -> Optional[dict]:
        """Generate an LLM session summary. One retry, then give up.

        Returns None if both attempts fail — caller falls back to a heuristic
        summary so the day is never lost.
        """
        conversation_text = "\n".join([
            f"{m['role'].upper()}: {m['content'][:400]}"
            for m in buffer
            if (m.get("content") or "").strip()
        ])

        if len(conversation_text) < 80:
            return None

        prompt = f"""Analyze this learning session and extract structured observations.

Conversation:
{conversation_text[:4000]}

Return raw JSON only (no markdown fences):
{{
  "topics": ["topics discussed"],
  "summary": "2-3 sentence summary of what happened",
  "struggles": ["specific things they found hard"],
  "strengths": ["specific things they did well"],
  "observations": ["specific behavioral or learning patterns noticed"],
  "psychological_notes": "1 sentence about learning style, resistance, or notable patterns"
}}

Be specific. Only include what actually happened in this session. If nothing notable, return empty lists."""

        for attempt in range(2):
            try:
                response = self.client.messages.create(
                    model=MODEL_DEFAULT,
                    max_tokens=400,
                    messages=[{"role": "user", "content": prompt}],
                )
                text = llm_text(response)
                data = self._parse_json(text)
                data["date"] = date.today().isoformat()
                data["source"] = "llm"
                return data
            except Exception as e:
                logger.warning(
                    f"Session-summary LLM attempt {attempt + 1} failed for {user_id}: {e}"
                )
        return None

    def _heuristic_summary(self, buffer: list) -> dict:
        """Build a non-LLM summary so the session is never silently lost.

        Captures: first/last user utterances, message count, and the longest
        recurring topic-ish tokens. This is the floor of what we will save —
        better than nothing, and far better than the previous placeholder
        which destroyed real history.
        """
        user_messages = [
            (m.get("content") or "").strip()
            for m in buffer
            if m.get("role") == "user" and (m.get("content") or "").strip()
        ]
        first = user_messages[0] if user_messages else ""
        last = user_messages[-1] if user_messages else ""
        message_count = len([m for m in buffer if (m.get("content") or "").strip()])

        token_counts: dict = {}
        stop = {
            "the","and","that","this","with","from","what","have","been","were","will",
            "your","just","then","there","they","them","when","into","like","about",
            "would","could","should","because","really","very","much","also","make",
        }
        for text in user_messages:
            for token in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", text.lower()):
                if token in stop:
                    continue
                token_counts[token] = token_counts.get(token, 0) + 1
        topics = [
            token for token, count in sorted(token_counts.items(), key=lambda p: -p[1])
            if count >= 2
        ][:5]

        if first and last and first != last:
            summary_text = (
                f"Session opened with: \"{first[:140]}\". "
                f"Closed with: \"{last[:140]}\". {message_count} messages exchanged."
            )
        elif first:
            summary_text = f"Session focused on: \"{first[:200]}\". {message_count} messages exchanged."
        else:
            summary_text = f"{message_count} messages exchanged."

        return {
            "date": date.today().isoformat(),
            "topics": topics,
            "summary": summary_text,
            "struggles": [],
            "strengths": [],
            "observations": [],
            "psychological_notes": "",
            "source": "heuristic_fallback",
        }

    def _save_session_summary(self, user_id: str, summary: dict):
        memory = self.data_service.load_memory(user_id)
        history = list(memory.get("session_history", []) or [])
        history.append(summary)
        memory["session_history"] = self._prune_session_history(history)

        # Update psychological profile from the last few sessions (only when
        # we have a real LLM summary — heuristic-only data shouldn't reshape
        # the profile).
        llm_recent = [s for s in memory["session_history"][-5:] if s.get("source") != "heuristic_fallback"]
        if llm_recent:
            current_psych = memory.get("psychological_profile", {})
            psych_update = self._update_psychological_profile(llm_recent, current_psych)
            if psych_update:
                memory["psychological_profile"] = psych_update
        self._flag_canonical_refresh(memory)

        self.data_service.save_memory(user_id, memory)

    def _prune_session_history(self, history: list) -> list:
        """Keep summaries from the last SESSION_HISTORY_RETENTION_DAYS only."""
        cutoff = (date.today() - timedelta(days=SESSION_HISTORY_RETENTION_DAYS)).isoformat()
        kept: list = []
        for entry in history:
            entry_date = str(entry.get("date") or "")
            if not entry_date or entry_date >= cutoff:
                kept.append(entry)
        return kept

    def _update_psychological_profile(self, sessions: list, current_profile: dict) -> Optional[dict]:
        """Synthesize a psychological learning profile from recent session observations."""
        all_observations = []
        all_struggles = []
        all_strengths = []
        all_psych_notes = []

        for s in sessions:
            all_observations.extend(s.get("observations", []))
            all_struggles.extend(s.get("struggles", []))
            all_strengths.extend(s.get("strengths", []))
            if s.get("psychological_notes"):
                all_psych_notes.append(s["psychological_notes"])

        if not any([all_observations, all_struggles, all_strengths]):
            return None

        prompt = f"""Build a concise psychological learning profile from these observations.

Observations across sessions: {all_observations}
Struggles: {all_struggles}
Strengths: {all_strengths}
Psychological notes: {all_psych_notes}
Current profile: {json.dumps(current_profile) if current_profile else "none yet"}

Return raw JSON only (no markdown):
{{
  "learning_style": "1-sentence description",
  "strengths": ["up to 5 specific strengths"],
  "growth_areas": ["up to 5 specific growth areas"],
  "resistance_patterns": ["up to 3 patterns of resistance or avoidance"],
  "best_strategies": ["up to 3 strategies that work well for this learner"]
}}"""

        try:
            response = self.client.messages.create(
                model=MODEL_DEFAULT,
                max_tokens=350,
                messages=[{"role": "user", "content": prompt}]
            )
            text = llm_text(response)
            return self._parse_json(text)
        except Exception as e:
            logger.warning(f"Could not update psychological profile: {e}")
            return None
