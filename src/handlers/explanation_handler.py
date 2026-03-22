"""
Explanation Handler
Walks a learner through study notes with personalized explanations.
Chunks content, explains each section, does quick check-ins, and
ends with a summary + generated study notes.
"""

import logging
import re
from datetime import date
from typing import Dict, Any

logger = logging.getLogger(__name__)


class ExplanationHandler:
    """
    Manages explanation sessions.

    Flow:
    1. User says "explain X" → start(user, topic, say)
    2. Sofi loads notes, segments into chunks, explains chunk 1
    3. User says "next" → next chunk; asks a question → answered; "go deeper" → deeper
    4. Every 2 chunks: quick comprehension check-in
    5. After all chunks: "Can you summarize?" → grade → generate + save notes → offer quiz
    """

    def __init__(self, data_service, session_response_service, profile_service):
        self.data_service = data_service
        self.response_service = session_response_service
        self.profile_service = profile_service
        self.client = session_response_service.client
        self.model = session_response_service.model
        self.active_explanations: Dict[str, Dict[str, Any]] = {}

    def is_active(self, user_id: str) -> bool:
        return user_id in self.active_explanations

    def start(self, user_id: str, topic: str, say):
        """Start an explanation session for a topic."""
        # Resolve topic name via fuzzy match
        available = self.data_service.get_available_topics(user_id)
        resolved = self.response_service.resolve_topic(topic, available)
        if not resolved:
            topics_str = ", ".join(available) if available else "none found"
            say(f"I couldn't find notes for *{topic}*.\nAvailable topics: {topics_str}")
            return

        content = self.data_service.get_topic_notes(user_id, resolved)
        if not content or len(content.strip()) < 50:
            say(f"The notes for *{resolved}* are too thin to explain. Try uploading more material first.")
            return

        profile = self.profile_service.load_profile(user_id)
        chunk_size = profile.get("explanation_preferences", {}).get("chunk_size", "medium")
        chunks = self._segment_content(content, chunk_size)

        if not chunks:
            say(f"Couldn't segment the notes for *{resolved}*. The content may be in an unexpected format.")
            return

        self.active_explanations[user_id] = {
            "topic": resolved,
            "chunks": chunks,
            "current_chunk": 0,
            "awaiting_check": False,
            "check_question": None,
            "awaiting_summary": False,
            "history": [],
            "started_at": date.today().isoformat(),
            "full_content": content,
        }

        total = len(chunks)
        say(
            f"_Starting explanation session_ — *{resolved}* — {total} sections\n\n"
            f"_Say `next` to continue · `go deeper` for more detail · ask any question · `end` to stop_\n\n---"
        )
        self._explain_chunk(user_id, say)

    def handle(self, user_id: str, message: str, say):
        """Handle a user message during an explanation session."""
        session = self.active_explanations.get(user_id)
        if not session:
            return

        # Awaiting summary (end of session) — LLM grades or skips
        if session.get("awaiting_summary"):
            self._handle_summary(user_id, message, say)
            return

        # Awaiting check-in response — always treat as a check-in answer
        if session.get("awaiting_check"):
            self._handle_check_response(user_id, message, say)
            return

        # LLM classifies what the user wants
        intent = self.response_service.classify_explanation_message(message)

        if intent == "end":
            self._end_explanation(user_id, say, forced=True)
        elif intent == "customize":
            self._end_explanation(user_id, say, forced=True)
            # Signal to caller to start customize flow — handled in slack_bot routing
        elif intent == "deeper":
            self._explain_deeper(user_id, say)
        elif intent == "next":
            session["current_chunk"] += 1
            if session["current_chunk"] >= len(session["chunks"]):
                self._end_explanation(user_id, say)
            else:
                self._explain_chunk(user_id, say)
        else:  # "question"
            self._answer_question(user_id, message, say)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _explain_chunk(self, user_id: str, say):
        session = self.active_explanations[user_id]
        idx = session["current_chunk"]
        chunks = session["chunks"]
        total = len(chunks)
        chunk = chunks[idx]
        profile = self.profile_service.load_profile(user_id)

        explanation = self._generate_explanation(chunk, profile, session["history"], idx, total)
        say(explanation)
        session["history"].append({"role": "assistant", "content": explanation})

        # Every 2 chunks (at idx 1, 3, 5...) do a quick check-in, unless it's the last chunk
        if idx > 0 and idx % 2 == 1 and idx + 1 < total:
            check_q = self._generate_check_question(chunk)
            session["awaiting_check"] = True
            session["check_question"] = check_q
            say(f"_Quick check:_ {check_q}")
        elif idx + 1 < total:
            say(f"_Section {idx + 1}/{total}. Say `next` to continue, or ask anything._")
        # If last chunk, _end_explanation is called from handle()

    def _generate_explanation(self, chunk: str, profile: dict, history: list, idx: int, total: int) -> str:
        from config.personality import get_archetype_voice

        archetype = profile.get("character", {}).get("archetype", "sophia")
        motivation = profile.get("motivations", {}).get("primary", "curiosity")
        name = profile.get("metadata", {}).get("learner_name", "")
        style = profile.get("explanation_preferences", {}).get("style", "narrative")
        metaphors = profile.get("communication", {}).get("metaphor_preferences", {})
        preferred_metaphors = metaphors.get("preferred", [])

        voice = get_archetype_voice(archetype)

        motivation_hints = {
            "curiosity": "Weave in one genuinely surprising angle or unexpected connection — make discovery feel natural.",
            "achievement": "Frame this as building on what came before — make the learner feel their understanding is growing with each section.",
            "play": "Keep the energy light. Make the ideas feel like interesting puzzles coming together.",
            "social": "Connect the ideas to real-world impact or how you'd explain this to someone else.",
        }

        style_hints = {
            "narrative": "Explain as a flowing narrative — connect ideas naturally, one leading to the next.",
            "logical-steps": "Explain step by step, each building on the previous.",
            "examples-first": "Lead with a concrete example, then explain the underlying principle.",
        }

        metaphor_hint = (
            f"When helpful, use metaphors drawn from: {', '.join(preferred_metaphors)}."
            if preferred_metaphors else ""
        )

        history_block = self._format_history(history[-4:])

        prompt = (
            f"{voice}\n\n"
            f"You are walking {name or 'a learner'} through study material section by section.\n"
            f"{style_hints.get(style, '')}\n"
            f"{metaphor_hint}\n"
            f"{motivation_hints.get(motivation, '')}\n\n"
            f"This is section {idx + 1} of {total}.\n\n"
            f"CONTENT TO EXPLAIN:\n{chunk}\n\n"
            f"WHAT WAS COVERED BEFORE:\n{history_block}\n\n"
            f"Explain this section clearly in your voice. Keep it to 3-5 sentences. "
            f"Do NOT end with a question or 'ready for the next part?' — the system handles navigation. "
            f"Do NOT use theatrical stage directions like *settles*, *pauses*, *smiles*, or *leans forward*. "
            f"Just explain the content directly."
        )

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=500,
                messages=[{"role": "user", "content": prompt}]
            )
            return response.content[0].text.strip()
        except Exception as e:
            logger.error(f"Error generating explanation: {e}")
            return chunk[:800]  # Fall back to raw content

    def _generate_check_question(self, chunk: str) -> str:
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=80,
                messages=[{"role": "user", "content": (
                    f"Based on this content, write ONE simple comprehension check question. "
                    f"Not a quiz question — just a quick 'do you follow?' check. Keep it to one sentence.\n\n"
                    f"Content:\n{chunk[:600]}"
                )}]
            )
            return response.content[0].text.strip()
        except Exception:
            return "Does this make sense so far?"

    def _handle_check_response(self, user_id: str, message: str, say):
        session = self.active_explanations[user_id]
        check_q = session.get("check_question", "")
        chunk = session["chunks"][session["current_chunk"]]

        try:
            eval_prompt = (
                f'The learner was asked: "{check_q}"\n'
                f'They responded: "{message}"\n'
                f"Based on this content:\n{chunk[:600]}\n\n"
                f"Give 1-2 sentences of warm, brief feedback. "
                f"If wrong, gently correct. Do NOT ask another question at the end."
            )
            response = self.client.messages.create(
                model=self.model,
                max_tokens=150,
                messages=[{"role": "user", "content": eval_prompt}]
            )
            say(response.content[0].text.strip())
        except Exception:
            say("Got it — let's keep going.")

        session["awaiting_check"] = False
        session["check_question"] = None

        # Advance to next chunk
        session["current_chunk"] += 1
        if session["current_chunk"] >= len(session["chunks"]):
            self._end_explanation(user_id, say)
        else:
            idx = session["current_chunk"]
            total = len(session["chunks"])
            say(f"_Section {idx}/{total}. Say `next` to continue, or ask anything._")
            self._explain_chunk(user_id, say)

    def _answer_question(self, user_id: str, message: str, say):
        session = self.active_explanations[user_id]
        full_content = session["full_content"]

        enriched = self.response_service.answer_aside_with_search(message, notes_context=full_content[:3000])
        if enriched:
            say(enriched)
        else:
            chunk = session["chunks"][session["current_chunk"]]
            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=300,
                    messages=[{"role": "user", "content": (
                        f"Context:\n{chunk}\n\nQuestion: {message}\n\n"
                        f"Answer briefly in 2-3 sentences."
                    )}]
                )
                say(response.content[0].text.strip())
            except Exception:
                say("I'm not certain about that one — let's note it and keep going.")

        idx = session["current_chunk"]
        total = len(session["chunks"])
        say(f"_Still on section {idx + 1}/{total}. Say `next` to continue._")

    def _explain_deeper(self, user_id: str, say):
        session = self.active_explanations[user_id]
        chunk = session["chunks"][session["current_chunk"]]

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=450,
                messages=[{"role": "user", "content": (
                    f"Go deeper on this content. Add nuance, edge cases, or practical implications. "
                    f"4-6 sentences.\n\nContent:\n{chunk}"
                )}]
            )
            say(response.content[0].text.strip())
        except Exception:
            say("Let me try from a different angle...\n\n" + chunk[:400])

        say("_Say `next` to move on, or keep exploring._")

    def _end_explanation(self, user_id: str, say, forced: bool = False):
        session = self.active_explanations.get(user_id)
        if not session:
            return

        topic = session["topic"]

        if forced:
            say(f"Ending the explanation session for *{topic}*.")
            self._generate_and_save_notes(user_id, say)
        else:
            total = len(session["chunks"])
            say(
                f"*We've covered all {total} sections of {topic}.*\n\n"
                f"Before I save your notes — can you summarize the main ideas in your own words? "
                f"Just a few sentences. This is the best way to cement what you've learned."
            )
            session["awaiting_summary"] = True

    def _handle_summary(self, user_id: str, summary: str, say):
        session = self.active_explanations[user_id]
        full_content = session["full_content"]
        topic = session["topic"]

        # If user skips the summary, just save notes without grading
        skip_words = {"next", "skip", "no", "pass", "later", "done", "end", "stop", "just save", "save it"}
        if summary.strip().lower() in skip_words:
            self._generate_and_save_notes(user_id, say)
            return

        # Grade the summary
        try:
            grade_prompt = (
                f"The learner summarized what they learned. Full content covered:\n{full_content[:2000]}\n\n"
                f"Their summary:\n{summary}\n\n"
                f"Give 2-3 sentences of warm, specific feedback. Note what they captured well. "
                f"Gently mention anything important they missed. Do not ask a question at the end."
            )
            response = self.client.messages.create(
                model=self.model,
                max_tokens=200,
                messages=[{"role": "user", "content": grade_prompt}]
            )
            say(response.content[0].text.strip())
        except Exception:
            say("Good effort on that summary!")

        # Generate and save notes
        self._generate_and_save_notes(user_id, say)

    def _generate_and_save_notes(self, user_id: str, say):
        session = self.active_explanations[user_id]
        topic = session["topic"]
        profile = self.profile_service.load_profile(user_id)
        name = profile.get("metadata", {}).get("learner_name", "Learner")

        try:
            notes_prompt = (
                f"You just walked {name} through {topic}. "
                f"Write concise study notes (200-300 words) based on the content below:\n"
                f"- Capture the key concepts clearly with headers\n"
                f"- Use clean markdown formatting\n"
                f"- Useful for quick review\n\n"
                f"Content:\n{session['full_content'][:3000]}"
            )
            response = self.client.messages.create(
                model=self.model,
                max_tokens=600,
                messages=[{"role": "user", "content": notes_prompt}]
            )
            notes = response.content[0].text.strip()

            today = date.today().isoformat()
            try:
                self.data_service.save_study_guide(user_id, f"explanation-{topic}-{today}", notes)
                say(f"*Study notes saved!* Here's what I captured:\n\n{notes}")
            except Exception as e:
                logger.warning(f"Could not save explanation notes: {e}")
                say(f"*Here are your study notes:*\n\n{notes}\n\n_(Couldn't save — please copy these.)_")

        except Exception as e:
            logger.error(f"Error generating explanation notes: {e}")
            say("Your explanation session is complete!")

        say(f"\n---\nWant to quiz yourself on *{topic}*? Say `quiz me on {topic}`.")
        del self.active_explanations[user_id]

    def _segment_content(self, content: str, chunk_size: str = "medium") -> list:
        """Split notes into explanation chunks. Strips the questions section first."""
        # Remove everything from ## Anki Questions onwards
        notes_only = re.split(r'\n---\n|\n## Anki Questions', content)[0].strip()
        if not notes_only:
            notes_only = content

        # Split by ## headers
        sections = re.split(r'\n(?=## )', notes_only)
        sections = [s.strip() for s in sections if s.strip() and len(s.strip()) > 20]

        if not sections:
            # No headers — split by double newlines (paragraphs)
            sections = [p.strip() for p in notes_only.split('\n\n') if p.strip() and len(p.strip()) > 20]

        if not sections:
            return [notes_only]

        if chunk_size == "small":
            small = []
            for section in sections:
                lines = [l.strip() for l in section.split('\n') if l.strip()]
                for i in range(0, len(lines), 2):
                    chunk = '\n'.join(lines[i:i + 2])
                    if chunk:
                        small.append(chunk)
            return small if small else sections

        elif chunk_size == "large":
            large = []
            for i in range(0, len(sections), 3):
                combined = '\n\n'.join(sections[i:i + 3])
                large.append(combined)
            return large if large else sections

        else:  # medium (default)
            return sections

    def _format_history(self, history: list) -> str:
        if not history:
            return "(none yet)"
        parts = []
        for msg in history:
            role = "Sofi" if msg["role"] == "assistant" else "Learner"
            parts.append(f"{role}: {msg['content'][:200]}")
        return "\n".join(parts)
