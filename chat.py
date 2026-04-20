"""Local terminal harness for testing Sofico without Slack.

This is an integration harness: it exercises the new orchestrator, onboarding,
teacher bootstrap, and selected capability execution in one local loop.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

sys.path.insert(0, str(Path(__file__).parent / "src"))

from dotenv import load_dotenv
from handlers.upload_handler import UploadHandler
from orchestrator import ConversationState, SofiOrchestrator, SoficoOnboardingFlow, TurnContext
from services.conversation_memory_service import ConversationMemoryService
from services.local_file_service import LocalFileService
from services.session_response_service import SessionResponseService


USER_ID = "terminal_test_user"

load_dotenv(Path(__file__).parent / ".env")


@dataclass
class PasteCaptureState:
    """Temporary buffer for a multi-line pasted document."""

    intent: str = "ingest_material"
    lines: List[str] = field(default_factory=list)
    source_request: str = ""


class TerminalSofico:
    """Small local runner for the first working Sofico slice."""

    def __init__(self):
        self.project_root = Path(__file__).parent
        self.data_service = LocalFileService()
        self.memory_service = ConversationMemoryService(self.data_service)
        self.session_response_service = SessionResponseService(
            data_service=self.data_service,
            memory_service=self.memory_service,
        )
        self.orchestrator = SofiOrchestrator(
            data_service=self.data_service,
            memory_service=self.memory_service,
            session_response_service=self.session_response_service,
            project_root=self.project_root,
        )
        self.onboarding_flow = SoficoOnboardingFlow(
            student_model_store=self.orchestrator.bootstrap_loader.student_model_store
        )
        self.upload_handler = UploadHandler(
            gitlab_service=self.data_service,
            slack_app=None,
            session_response_service=self.session_response_service,
        )
        self.capture_state: Optional[PasteCaptureState] = None

    def run(self):
        """Start a terminal conversation loop."""
        print()
        model = self.orchestrator.bootstrap_loader.load_student_model(USER_ID)
        if self.onboarding_flow.needs_onboarding(model):
            print(f"Sofico: {self.onboarding_flow.start(USER_ID)}")
            print()
        else:
            name = (model.identity or {}).get("preferred_form_of_address") or (model.identity or {}).get("learner_name") or "there"
            print(f"Sofico: Welcome back, {name}. You can ask me to explain something, paste text with /paste, or say what you want to learn.")
            print()

        while True:
            try:
                prompt = "" if self.capture_state else "You: "
                raw_input_text = input(prompt)
            except (EOFError, KeyboardInterrupt):
                print("\nBye.")
                break

            user_input = raw_input_text.strip()

            if self.capture_state:
                if user_input.lower() in {"end", "done", "finish", "process now"}:
                    self._finalize_capture()
                    continue
                if user_input.lower() in {"/cancel", "cancel"}:
                    self.capture_state = None
                    print("\nSofico: Okay. I cleared the current paste buffer.\n")
                    continue
                self.capture_state.lines.append(raw_input_text)
                continue

            if not user_input:
                continue
            if user_input.lower() in {"exit", "quit"}:
                break

            if user_input.lower() == "/paste":
                self._start_capture(intent=self._infer_capture_intent(""), source_request="")
                continue

            self._run_turn(user_input)

    def _run_turn(self, user_input: str):
        """Route one local turn through the new orchestrator."""
        if self.onboarding_flow.is_active(USER_ID):
            result = self.onboarding_flow.handle(USER_ID, user_input)
            print(f"\nSofico: {result['reply']}\n")
            if result.get("completed"):
                print("--- Onboarding done. Student model saved. ---\n")
            return

        turn = TurnContext(
            user_id=USER_ID,
            message=user_input,
            normalized_message=user_input.strip().lower(),
            source="cli",
        )
        state = ConversationState(metadata={"stored_messages": self.memory_service.get_history(USER_ID)})
        result = self.orchestrator.handle_turn(turn, state)
        capability = (result.params or {}).get("capability", "converse")

        print(f"\n[capability] {capability}")

        if capability == "onboard_user":
            print(f"Sofico: {self.onboarding_flow.start(USER_ID)}\n")
            return

        if capability == "ingest_material":
            if self._should_auto_capture(user_input, capability):
                self._start_capture(
                    intent="ingest_material",
                    source_request="",
                    initial_lines=[user_input],
                )
                return
            self._execute_ingest(user_input)
            return

        if capability in {"converse", "explain"}:
            if self._should_start_capture(user_input, capability):
                self._start_capture(intent="explain", source_request=user_input)
                return
            if self._should_auto_capture(user_input, capability):
                inferred_intent = "explain" if capability == "explain" else "ingest_material"
                self._start_capture(
                    intent=inferred_intent,
                    source_request=user_input,
                    initial_lines=[user_input],
                )
                return
            reply = self._compose_teacher_reply(user_input, capability)
            print(f"Sofico: {reply}\n")
            return

        print("Sofico: That capability exists in the registry, but this local harness does not execute it yet.\n")

    def _execute_ingest(self, user_input: str):
        """Run pasted-text ingestion through the existing upload pipeline."""
        content = self._extract_ingest_content(user_input)
        if len(content.strip()) < 80:
            print(
                "Sofico: I need more text to turn that into notes and study questions. "
                "Paste a larger block, or use /paste and finish with a line containing only END.\n"
            )
            return

        ingest_result = self._ingest_text(content)
        if ingest_result and ingest_result.get("status") == "pending_confirmation":
            print("Sofico: I’m waiting for a save-location answer before I can continue with this document.\n")
        return

    def _ingest_text(self, content: str) -> Optional[dict]:
        """Run ingestion and return the saved-topic metadata when available."""
        outputs: List[str] = []
        ingest_result = self.upload_handler.process_text(content, USER_ID, self._collector(outputs))
        for message in outputs:
            print(f"Sofico: {message}\n")
        return ingest_result

    def _compose_teacher_reply(self, user_input: str, capability: str) -> str:
        """Generate a local Sofico reply using the new teacher/student bootstrap."""
        self.memory_service.add_message(USER_ID, "user", user_input)
        bootstrap = self.orchestrator.bootstrap_loader.load_context(USER_ID)
        history = self.memory_service.get_history(USER_ID)[-10:]
        available_topics = self.data_service.get_available_topics(USER_ID)
        matched_topic = self._resolve_topic(user_input, available_topics)
        topic_notes = self.data_service.get_topic_notes(USER_ID, matched_topic) if matched_topic else ""

        student = bootstrap.student_model
        learner_name = student.identity.get("preferred_form_of_address") or student.identity.get("learner_name") or "the learner"
        study_goals = ", ".join(student.goals_and_constraints.get("study_goals", []) or []) or "not yet specified"
        learning_preferences = ", ".join(student.stated_preferences_about_self.get("learning_preferences", []) or []) or "not yet specified"
        available_topics_text = ", ".join(available_topics) if available_topics else "none yet"
        mode_instruction = (
            "The learner is explicitly asking for an explanation. Teach clearly and directly."
            if capability == "explain"
            else "Respond naturally and conversationally. Help them think, clarify, and learn."
        )

        notes_block = ""
        if topic_notes:
            notes_block = f"\n## Relevant Saved Notes ({matched_topic})\n{topic_notes[:5000]}\n"

        system_prompt = f"""
{bootstrap.teacher_soul}

## Identity Layer
{bootstrap.identity_text}

## Teaching Layer
{bootstrap.teaching_text}

## Learner Context
- learner_name: {learner_name}
- study_goals: {study_goals}
- learning_preferences: {learning_preferences}
- available_topics: {available_topics_text}

{mode_instruction}

Rules:
- Sound like Sofico, not like a menu or a customer support script.
- Use the learner context naturally when it helps.
- If the learner mentions or implies a saved topic and relevant notes are available, use them.
- If you are uncertain, say so plainly.
- Be concise by default, but not abrupt.
- No stage directions, no JSON, no backend talk.
{notes_block}
""".strip()

        try:
            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=700,
                system=system_prompt,
                messages=history,
            )
            text = "".join(
                block.text for block in response.content if hasattr(block, "text") and block.text
            ).strip()
        except Exception as exc:
            text = f"I hit a runtime error while trying to answer that: {exc}"

        self.memory_service.add_message(USER_ID, "assistant", text)
        return text

    def _resolve_topic(self, user_input: str, available_topics: List[str]) -> Optional[str]:
        """Find the most relevant saved topic for this message when possible."""
        lowered = user_input.lower()
        for topic in available_topics:
            if topic.lower() in lowered:
                return topic
        if not available_topics:
            return None
        try:
            return self.session_response_service.resolve_topic(user_input, available_topics)
        except Exception:
            return None

    def _extract_ingest_content(self, user_input: str) -> str:
        """Strip common ingestion prefixes while keeping the main content."""
        lowered = user_input.lower()
        prefixes = [
            "process this:",
            "process this",
            "make notes from this:",
            "make notes from this",
            "turn this into study materials:",
            "turn this into study materials",
            "create a study doc:",
            "create a study doc",
        ]
        for prefix in prefixes:
            if lowered.startswith(prefix):
                return user_input[len(prefix):].strip()
        return user_input

    def _start_capture(self, intent: str, source_request: str, initial_lines: Optional[List[str]] = None):
        """Start buffered multi-line paste capture."""
        self.capture_state = PasteCaptureState(
            intent=intent,
            source_request=source_request,
            lines=list(initial_lines or []),
        )
        print(
            "\nSofico: Paste the full text below. I’ll keep collecting it into one buffer.\n"
            "Type END, done, finish, or process now on its own line when you're done, or /cancel to abort.\n"
        )

    def _finalize_capture(self):
        """Process the current capture buffer once the learner finishes pasting."""
        capture = self.capture_state
        self.capture_state = None
        if not capture:
            return

        content = "\n".join(capture.lines).strip()
        if not content:
            print("\nSofico: I didn’t receive any text in that paste buffer.\n")
            return

        ingest_result = self._ingest_text(content)
        if capture.intent == "explain" and ingest_result and ingest_result.get("status") == "saved":
            topic = ingest_result.get("topic", "")
            if topic:
                reply = self._compose_teacher_reply(
                    f"Please explain the text I just pasted about {topic}.",
                    "explain",
                )
                print(f"Sofico: {reply}\n")

    def _infer_capture_intent(self, user_input: str) -> str:
        """Infer whether the next pasted block is mainly for explanation or ingestion."""
        lowered = user_input.lower()
        if any(phrase in lowered for phrase in ("explain this article", "explain this text", "explain this paper")):
            return "explain"
        return "ingest_material"

    def _should_start_capture(self, user_input: str, capability: str) -> bool:
        """Return True when the learner is clearly asking about a text they have not yet provided."""
        lowered = user_input.lower()
        if capability != "explain":
            return False
        article_signals = (
            "this article",
            "this text",
            "this paper",
            "this essay",
            "the article",
            "the paper",
            "the text",
        )
        return any(signal in lowered for signal in article_signals)

    def _should_auto_capture(self, user_input: str, capability: str) -> bool:
        """Return True when a turn looks like a partial pasted article or essay chunk.

        This is a heuristic: a practical rule for messy real-world input.
        We prefer buffering long prose rather than prematurely classifying each chunk.
        """
        text = user_input.strip()
        lowered = text.lower()
        if capability not in {"converse", "explain", "ingest_material"}:
            return False
        if lowered.startswith("/"):
            return False

        # Mid-word or obviously unfinished endings are strong signals that more paste is coming.
        truncated_endings = (
            text.endswith(",")
            or text.endswith(";")
            or text.endswith(":")
            or text.endswith("-")
            or (text and text[-1].isalnum() and not text.endswith((".", "!", "?", "\"", "'", "`", ")", "]")))
        )

        article_cues = (
            "introduction:",
            "part i",
            "part ii",
            "abstract",
            "this article",
            "looking back",
            "the results were remarkable",
        )

        article_heading = (
            any(lowered.startswith(cue) for cue in ("introduction:", "part i", "part ii", "abstract", "conclusion:"))
            or (len(text) >= 20 and len(text) <= 120 and text == text.strip() and text.count(".") <= 1 and text.count("\n") == 0 and any(cue in lowered for cue in article_cues))
        )

        if article_heading:
            return True

        # In the CLI, long prose should almost always be buffered first, not processed immediately.
        if capability == "ingest_material" and len(text) >= 250:
            return True

        if len(text) < 350:
            return False

        sentence_markers = text.count(". ") + text.count("?\n") + text.count("!\n") + text.count("\n\n")
        if sentence_markers < 2:
            return False

        return truncated_endings or any(cue in lowered for cue in article_cues)

    def _collector(self, outputs: List[str]) -> Callable[[str], None]:
        """Return a simple callback that collects handler output."""
        def say(message: str, **_: object):
            outputs.append(message)
        return say


if __name__ == "__main__":
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("Warning: ANTHROPIC_API_KEY is not set. Conversational/explanation replies may fail.\n")
    TerminalSofico().run()
