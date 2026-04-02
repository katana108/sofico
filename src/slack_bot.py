"""
Sofi Slack Bot
Handles Slack connections and routes messages to handlers
"""

import os
import logging
import time
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from handlers.study_handler import StudyHandler
from handlers.upload_handler import UploadHandler
from handlers.progress_handler import ProgressHandler
from handlers.onboarding_handler import OnboardingHandler
from handlers.explanation_handler import ExplanationHandler
from handlers.curriculum_handler import CurriculumHandler
from services.sm2_service import SM2Service
from services.session_response_service import SessionResponseService
from services.profile_service import ProfileService
from services.conversation_memory_service import ConversationMemoryService

logger = logging.getLogger(__name__)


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
            slack_app=self.app,
            session_response_service=self.session_response_service
        )
        self.progress_handler = ProgressHandler(
            gitlab_service=self.data_service
        )
        self.onboarding_handler = OnboardingHandler(
            data_service=self.data_service,
            profile_service=self.profile_service,
            session_response_service=self.session_response_service
        )
        self.explanation_handler = ExplanationHandler(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            profile_service=self.profile_service
        )
        self.curriculum_handler = CurriculumHandler(
            data_service=self.data_service,
            session_response_service=self.session_response_service,
            profile_service=self.profile_service
        )

        # Deduplication: track recently processed (user_id, ts) pairs
        self._recent_events: dict = {}

        # Register event handlers
        self._register_handlers()

    def _register_handlers(self):
        """Register Slack event handlers"""

        # Handle direct messages and mentions
        @self.app.event("app_mention")
        def handle_mention(event, say):
            # Skip DMs — they're handled by the message event below.
            # Without this, a message in a DM fires BOTH events → duplicate responses.
            if event.get("channel_type") == "im":
                return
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

        try:
            self._handle_message(event, say, user)
        except Exception as e:
            logger.error(f"Unhandled error routing message for {user}: {e}", exc_info=True)
            try:
                say("Something went wrong on my end — please try again in a moment.")
            except Exception:
                pass

    def _is_duplicate(self, user: str, ts: str) -> bool:
        """Return True if this (user, ts) was already processed recently."""
        key = f"{user}:{ts}"
        now = time.time()
        if key in self._recent_events:
            return True
        self._recent_events[key] = now
        # Prune entries older than 60 seconds to avoid unbounded growth
        if len(self._recent_events) > 200:
            cutoff = now - 60
            self._recent_events = {k: v for k, v in self._recent_events.items() if v > cutoff}
        return False

    def _handle_message(self, event, say, user):
        """Internal handler — called by _route_message inside a try/except."""
        ts = event.get("ts", "")
        if ts and self._is_duplicate(user, ts):
            logger.info(f"Skipping duplicate event for {user} ts={ts}")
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

        # ── AUTO-ONBOARD: Brand new user ──────────────────────────────────────
        if self._is_new_user(user):
            self.onboarding_handler.start(user, memory_say)
            return

        # ── PENDING UPLOAD: Topic confirmation waiting ────────────────────────
        if self.upload_handler.has_pending(user):
            self.upload_handler.handle_pending(user, text_stripped, memory_say)
            return

        # ── ACTIVE CURRICULUM SESSION ─────────────────────────────────────────
        if self.curriculum_handler.is_active(user):
            post_action = self.curriculum_handler.handle(user, text_stripped, memory_say)
            if post_action:
                self._handle_post_action(post_action, event, user, memory_say)
            return

        # ── ACTIVE EXPLANATION SESSION ────────────────────────────────────────
        if self.explanation_handler.is_active(user):
            post_action = self.explanation_handler.handle(user, text_stripped, memory_say)
            if post_action:
                self._handle_post_action(post_action, event, user, memory_say)
            return

        # ── ACTIVE STUDY SESSION ──────────────────────────────────────────────
        if user in self.study_handler.active_sessions:
            self.study_handler.handle(event, memory_say)
            if user not in self.study_handler.active_sessions:
                self.memory_service.end_session(user)
                # Notify curriculum handler in case this was a curriculum lesson
                self._notify_curriculum_lesson_complete(user, memory_say)
            return

        # ── FOURTH: Sofi is the brain ─────────────────────────────────────────
        history = self.memory_service.get_history(user)
        available_topics = self.data_service.get_available_topics(user)
        memory_context = self.memory_service.get_memory_context(user)

        result = self.session_response_service.get_sofi_response(
            message=text_stripped,
            user_id=user,
            history=history,
            available_topics=available_topics,
            memory_context=memory_context,
        )

        sofi_message = result.get("message", "")
        action = result.get("action")
        params = result.get("params", {})

        logger.info(f"Sofi action: {action}")

        # Actions that launch their own handler with an opening message:
        # pass sofi_message to them as the opening so only ONE message is sent.
        # For actions that don't generate their own opening (progress, upload),
        # send sofi_message normally first.
        HANDLER_OPENS = {"quiz", "explain", "customize", "curriculum"}
        if sofi_message and action not in HANDLER_OPENS:
            memory_say(sofi_message)

        if action == "quiz":
            topic = params.get("topic")
            if topic:
                event_copy = dict(event)
                event_copy["text"] = f"quiz me on {topic}"
                self.study_handler.handle(event_copy, memory_say)
            else:
                self.study_handler.handle(event, memory_say)
            if user not in self.study_handler.active_sessions:
                self.memory_service.end_session(user)

        elif action == "explain":
            # explanation_handler generates its own substantive opening — skip sofi_message
            topic = params.get("topic")
            if topic:
                self.explanation_handler.start(user, topic, memory_say)
            else:
                memory_say(sofi_message or "Which topic would you like me to walk you through?")

        elif action == "progress":
            if self.memory_service.is_weekly_report_due(user):
                report = self.memory_service.generate_and_save_weekly_report(user)
                if report:
                    memory_say(report)
            self.progress_handler.handle(event, memory_say)

        elif action == "upload":
            self.upload_handler.handle(event, memory_say)

        elif action == "customize":
            # Pass sofi_message as the opening so the handler doesn't generate a second one
            self.onboarding_handler.start(user, memory_say, is_update=True, opening=sofi_message)

        elif action == "curriculum":
            subject = params.get("subject") or text_stripped
            # Pass sofi_message as the opening so the handler doesn't generate a second one
            self.curriculum_handler.start(user, subject, memory_say, opening=sofi_message)

    def _notify_curriculum_lesson_complete(self, user_id: str, say):
        """Tell the curriculum handler when a study session ends, in case it was a lesson."""
        try:
            completed_topic = getattr(self.study_handler, "last_completed_topic", {}).get(user_id)
            if completed_topic:
                self.curriculum_handler.on_lesson_complete(user_id, completed_topic, say)
        except Exception as e:
            logger.warning(f"Curriculum lesson complete notification failed: {e}")

    def _handle_post_action(self, post_action, event, user_id: str, say):
        """Handle action hand-offs returned from active handlers."""
        if isinstance(post_action, str):
            post_action = {"action": post_action}

        action = post_action.get("action")
        topic = post_action.get("topic")

        if action == "customize":
            self.onboarding_handler.start(user_id, say, is_update=True)
            return

        if action == "quiz":
            event_copy = dict(event)
            if topic:
                event_copy["text"] = f"quiz me on {topic}"
            self.study_handler.handle(event_copy, say)
            return

        if action == "explain":
            if topic:
                self.explanation_handler.start(user_id, topic, say)
            else:
                say("Tell me what you'd like me to walk you through.")
            return

        if action == "end" and topic:
            try:
                self.curriculum_handler.on_lesson_complete(user_id, topic, say)
            except Exception as e:
                logger.warning(f"Curriculum lesson complete notification failed: {e}")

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

    def run(self):
        """Start the bot"""
        logger.info("Sofi is starting...")
        handler = SocketModeHandler(self.app, os.getenv("SLACK_APP_TOKEN"))
        handler.start()
