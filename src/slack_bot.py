"""
Sofi Slack Bot
Handles Slack connections and routes messages to handlers
"""

import os
import logging
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from handlers.study_handler import StudyHandler
from handlers.upload_handler import UploadHandler
from handlers.progress_handler import ProgressHandler
from handlers.onboarding_handler import OnboardingHandler
from handlers.explanation_handler import ExplanationHandler
from services.sm2_service import SM2Service
from services.session_response_service import SessionResponseService
from services.profile_service import ProfileService
from services.conversation_memory_service import ConversationMemoryService

logger = logging.getLogger(__name__)

# Keywords that trigger the profile setup flow
CUSTOMIZE_TRIGGERS = {"customize", "my preferences", "set up profile", "setup profile",
                      "update profile", "change preferences", "profile setup", "/setup"}


class SofiSlackBot:
    """Main Slack bot for Sofi"""

    def __init__(self):
        # Initialize Slack app
        self.app = App(token=os.getenv("SLACK_BOT_TOKEN"))

        # Initialize services - use local files for testing, GitLab for production
        if os.getenv("SOFI_USE_LOCAL_FILES", "true").lower() == "true":
            from services.local_file_service import LocalFileService
            self.data_service = LocalFileService()
            logger.info("Using LocalFileService for data")
        else:
            from services.gitlab_service import GitLabService
            self.data_service = GitLabService()
            logger.info("Using GitLabService for data")

        self.sm2_service = SM2Service()
        self.profile_service = ProfileService(data_service=self.data_service)
        self.memory_service = ConversationMemoryService(data_service=self.data_service)
        self.session_response_service = SessionResponseService(
            data_service=self.data_service,
            memory_service=self.memory_service
        )

        # Initialize handlers
        self.study_handler = StudyHandler(
            gitlab_service=self.data_service,
            sm2_service=self.sm2_service,
            session_response_service=self.session_response_service
        )
        self.upload_handler = UploadHandler(
            gitlab_service=self.data_service,
            slack_app=self.app
        )
        self.progress_handler = ProgressHandler(
            gitlab_service=self.data_service
        )
        self.onboarding_handler = OnboardingHandler(
            data_service=self.data_service,
            profile_service=self.profile_service
        )
        self.explanation_handler = ExplanationHandler(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            profile_service=self.profile_service
        )

        # Register event handlers
        self._register_handlers()

    def _register_handlers(self):
        """Register Slack event handlers"""

        # Handle direct messages and mentions
        @self.app.event("app_mention")
        def handle_mention(event, say):
            self._route_message(event, say)

        @self.app.event("message")
        def handle_message(event, say):
            # Only respond to DMs (not channel messages without mention)
            # Skip subtypes: bot_message, message_changed, message_deleted, etc.
            if event.get("channel_type") == "im" and event.get("subtype") is None:
                self._route_message(event, say)

        # Handle file uploads
        @self.app.event("file_shared")
        def handle_file(event, say):
            self.upload_handler.handle_file_upload(event, say)

    def _route_message(self, event, say):
        """Route message to appropriate handler based on content"""
        user = event.get("user")
        # Skip bot messages and system messages that have no user
        if not user:
            return

        text = event.get("text", "").lower()

        # Remove bot mention if present
        text = self._clean_message(text)
        text_stripped = text.strip()

        logger.info(f"Received message from {user}: {text}")

        # Wrap say() to capture Sofi's responses into the buffer
        memory_say = self._make_memory_say(user, say)

        # ── FIRST: Active onboarding takes priority ───────────────────────────
        # Check onboarding BEFORE timeout — timeout generates a 6-second API call
        # which causes a noticeable delay and makes users re-send messages.
        if self.onboarding_handler.is_active(user):
            self.memory_service.add_message(user, "user", text_stripped)
            if text_stripped in ["skip setup", "skip", "skip onboarding"]:
                del self.onboarding_handler.active_onboardings[user]
                self.data_service.clear_onboarding_state(user)
                memory_say("No problem! Say *quiz me* whenever you're ready.")
                return
            self.onboarding_handler.handle(event, memory_say)
            return

        # ── Memory: check timeout, add to buffer ─────────────────────────────
        self.memory_service.check_timeout(user)
        self.memory_service.add_message(user, "user", text_stripped)

        # ── Proactive weekly report ───────────────────────────────────────────
        # Check on every message if a weekly report is due
        if self.memory_service.is_weekly_report_due(user):
            report = self.memory_service.generate_and_save_weekly_report(user)
            if report:
                memory_say(report)

        # ── AUTO-ONBOARD: Brand new user ──────────────────────────────────────
        if self._is_new_user(user):
            self.onboarding_handler.start(user, memory_say)
            return

        # ── PENDING UPLOAD: Topic confirmation waiting ────────────────────────
        if self.upload_handler.has_pending(user):
            self.upload_handler.handle_pending(user, text_stripped, memory_say)
            return

        # ── SECOND: Customize trigger ─────────────────────────────────────────
        if any(trigger in text_stripped for trigger in CUSTOMIZE_TRIGGERS):
            self.onboarding_handler.start(user, memory_say, is_update=True)
            return

        # ── ACTIVE EXPLANATION SESSION ─────────────────────────────────────────
        if self.explanation_handler.is_active(user):
            if any(w in text_stripped.split() for w in ["end", "stop", "done", "finish"]):
                self.explanation_handler.handle(user, text_stripped, memory_say)
                return
            self.explanation_handler.handle(user, text_stripped, memory_say)
            return

        # ── THIRD: Active study session ───────────────────────────────────────
        if user in self.study_handler.active_sessions:
            if text_stripped in ["end session", "stop", "quit", "cancel", "end"]:
                self.study_handler.handle(event, memory_say)
                # End memory session when study session ends explicitly
                self.memory_service.end_session(user)
            elif any(trigger in text_stripped for trigger in CUSTOMIZE_TRIGGERS):
                self.study_handler._end_session(user, memory_say)
                self.onboarding_handler.start(user, memory_say, is_update=True)
            elif text_stripped in ["help", "commands", "?"]:
                memory_say(
                    "You're in a study session. Commands:\n"
                    "- `skip` - Skip this question\n"
                    "- `end` - End the session\n"
                    "- `customize` - Change my style\n"
                    "- Or just type your answer!"
                )
            else:
                # Keyword-based progress check — no LLM classification during sessions.
                # LLM misclassifies code, foreign language, and short answers as chat/upload.
                _progress_kws = ["show progress", "my progress", "my stats",
                                 "how am i doing", "what needs work", "weak areas"]
                if any(kw in text_stripped for kw in _progress_kws):
                    self.progress_handler.handle(event, memory_say)
                    self.study_handler.repeat_current_question(user, memory_say)
                else:
                    # Everything else → study handler with full quiz context.
                    # No LLM pre-classification: avoids misrouting code/foreign text.
                    self.study_handler.handle(event, memory_say)
                    if user not in self.study_handler.active_sessions:
                        self.memory_service.end_session(user)
            return

        # ── FOURTH: LLM intent classification ────────────────────────────────
        intent = self.session_response_service.classify_intent(text)
        logger.info(f"Classified intent: {intent}")

        if intent == "quiz":
            self.study_handler.handle(event, memory_say)

        elif intent == "explain":
            # Extract topic from message
            topic = self._extract_explain_topic(text_stripped)
            if topic:
                self.explanation_handler.start(user, topic, memory_say)
            else:
                available = self.data_service.get_available_topics(user)
                if available:
                    topics_str = ", ".join(f"`{t}`" for t in available)
                    memory_say(f"What would you like me to explain? Your topics: {topics_str}")
                else:
                    memory_say("What topic would you like me to explain? Upload some notes first, then say `explain [topic]`.")

        elif intent == "progress":
            self.progress_handler.handle(event, memory_say)

        elif intent == "upload":
            self.upload_handler.handle(event, memory_say)

        elif intent == "help":
            self._send_help(memory_say)

        elif intent == "greeting":
            # Single-word greetings get a quick response; longer ones go to chat
            if len(text.split()) <= 2:
                self._send_greeting(user, memory_say)
            else:
                self._handle_chat(text, memory_say, user)

        elif intent == "question":
            self._answer_question(text, memory_say, user)

        else:  # "chat" or "unknown"
            self._handle_chat(text, memory_say, user)

    def _make_memory_say(self, user_id: str, say):
        """Wrap say() to capture Sofi's responses into the conversation buffer."""
        memory_service = self.memory_service

        def memory_say(text, **kwargs):
            result = say(text, **kwargs)
            if isinstance(text, str):
                memory_service.add_message(user_id, "assistant", text)
            return result

        return memory_say

    def _clean_message(self, text):
        """Remove bot mention from message"""
        import re
        return re.sub(r'<@[A-Z0-9]+>', '', text).strip()

    def _is_new_user(self, user: str) -> bool:
        """Return True if this user has no profile and no sessions yet."""
        try:
            profile = self.profile_service.load_profile(user)
            has_profile = bool(profile.get("metadata", {}).get("learner_name"))
            if has_profile:
                return False
            stats = self.data_service.get_user_stats(user)
            return stats.get("total_sessions", 0) == 0
        except Exception:
            return False

    def _send_greeting(self, user: str, say):
        """Send a greeting — auto-start setup for new users, brief welcome back otherwise"""
        try:
            if self._is_new_user(user):
                say(
                    "Hello! I'm *Sofi*, your learning companion.\n\n"
                    "Before we begin, I'd like to ask you a few quick questions — "
                    "it takes about 2 minutes and helps me teach in a way that actually works for you.\n\n"
                    "Say *skip setup* at any time to jump straight into studying."
                )
                self.onboarding_handler.start(user, say)
            else:
                say("Hello! Ready to study? Say *quiz me* to start, or *customize* to change my teaching style.")
        except Exception:
            say("Hello! What would you like to do? Say *quiz me* to start studying.")

    def _send_help(self, say):
        """Send help message"""
        say(
            "*Sofi Commands*\n\n"
            "*Study:*\n"
            "- `quiz me` - Start a study session with due questions\n"
            "- `quiz me on [topic]` - Study a specific topic\n\n"
            "*Progress:*\n"
            "- `show progress` - See overall mastery stats\n"
            "- `what needs work?` - See weak areas\n\n"
            "*Content:*\n"
            "- `process this` - Create study doc from uploaded file\n"
            "- Upload a PDF/text file and I'll process it\n\n"
            "*Settings:*\n"
            "- `customize` - Update your learning preferences\n"
            "- `set session size [n]` - Questions per session\n"
        )

    def _get_rag_context(self, user_id: str, query: str) -> str:
        """Search the learner's study notes for content relevant to the query."""
        try:
            return self.data_service.search_topics_by_keyword(user_id, query)
        except Exception:
            return ""

    def _extract_explain_topic(self, text: str) -> str:
        """Extract topic name from explanation request."""
        import re
        # Strip trailing punctuation before matching
        text_lower = text.lower().strip().rstrip("?.!")
        patterns = [
            r"explain\s+(?:me\s+)?(?:about\s+)?(.+?)(?:\s+to\s+me)?$",
            r"teach\s+me\s+(?:about\s+)?(.+)$",
            r"walk\s+me\s+through\s+(.+)$",
            r"help\s+me\s+understand\s+(.+)$",
        ]
        # Vague placeholder words — return None so Sofi asks what topic
        _placeholders = {"smth", "something", "anything", "stuff", "things", "it", "this", "that", "me"}
        for pattern in patterns:
            match = re.search(pattern, text_lower)
            if match:
                topic = match.group(1).strip()
                for suffix in [" please", " now", " today", " to me"]:
                    if topic.endswith(suffix):
                        topic = topic[:-len(suffix)].strip()
                if topic and len(topic) > 1 and topic not in _placeholders:
                    return topic
        return None

    def _handle_chat(self, text: str, say, user_id: str):
        """Handle casual conversation — Sofi as a present, curious companion."""
        try:
            history = self.memory_service.get_history(user_id)
            memory_context = self.memory_service.get_memory_context(user_id)
            base_prompt = self.profile_service.build_personalized_system_prompt(
                user_id, context="chat", memory_context=memory_context
            )

            # Inject relevant study notes if any match the message
            rag_notes = self._get_rag_context(user_id, text)
            rag_block = (
                f"\n\n## Study Notes (reference if relevant to conversation)\n{rag_notes[:2500]}"
            ) if rag_notes else ""

            system_prompt = base_prompt + rag_block + """

You are having a casual conversation — not a study session.

Guidelines:
- Be genuinely present and curious about this person. Ask follow-up questions.
- Listen and remember what they share — it will help you understand how to teach them.
- If they seem stressed, tired, or distracted, acknowledge it directly.
- Don't redirect to studying unless they bring it up — this is their time to just talk.
- If something they share is relevant to their studies, you can make a light connection — but don't force it.
- Be yourself: warm, thoughtful, and a little curious. You're not a FAQ bot.
- Keep responses short — 2-4 sentences. Don't lecture or monologue.
- If you don't know something about them yet, ask. You want to know who you're teaching."""

            messages = history[-10:] if history else []
            if not messages or messages[-1]["role"] != "user":
                messages.append({"role": "user", "content": text})

            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=300,
                system=system_prompt,
                messages=messages
            )
            say(response.content[0].text.strip())

        except Exception as e:
            logger.error(f"Error in chat: {e}")
            say("I'm here. What's on your mind?")

    def _answer_question(self, question: str, say, user_id: str):
        """Answer a direct question, with conversation history for multi-turn context."""
        try:
            # Build messages with conversation history for multi-turn support
            history = self.memory_service.get_history(user_id)

            # Get personalized system prompt with memory context
            memory_context = self.memory_service.get_memory_context(user_id)
            system_prompt = self.profile_service.build_personalized_system_prompt(
                user_id, context="question", memory_context=memory_context
            )

            # Inject relevant study notes if any match the question
            rag_notes = self._get_rag_context(user_id, question)
            rag_block = (
                f"\n\n## Study Notes (reference if relevant to the question)\n{rag_notes[:2500]}"
            ) if rag_notes else ""

            system_prompt += rag_block + (
                "\n\nAnswer the user's question directly. Do not introduce yourself. "
                "Do not start with a greeting. Keep answers to 2-5 sentences unless more depth is needed. "
                "If this is a follow-up question, use the conversation history for context."
            )

            # Use conversation history for multi-turn (last 10 messages)
            messages = history[-10:] if history else []
            if not messages or messages[-1]["role"] != "user":
                messages.append({"role": "user", "content": question})

            response = self.session_response_service.client.messages.create(
                model=self.session_response_service.model,
                max_tokens=500,
                system=system_prompt,
                messages=messages
            )

            answer = response.content[0].text.strip()
            say(answer)

        except Exception as e:
            logger.error(f"Error answering question: {e}")
            say("Sorry, I had trouble answering that. Try rephrasing or say 'quiz me' to start studying!")

    def run(self):
        """Start the bot"""
        logger.info("Sofi is starting...")
        handler = SocketModeHandler(self.app, os.getenv("SLACK_APP_TOKEN"))
        handler.start()
