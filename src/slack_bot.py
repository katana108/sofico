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
from services.gitlab_service import GitLabService
from services.sm2_service import SM2Service
from services.grading_service import GradingService

logger = logging.getLogger(__name__)


class SofiSlackBot:
    """Main Slack bot for Sofi"""

    def __init__(self):
        # Initialize Slack app
        self.app = App(token=os.getenv("SLACK_BOT_TOKEN"))

        # Initialize services
        self.gitlab_service = GitLabService()
        self.sm2_service = SM2Service()
        self.grading_service = GradingService()

        # Initialize handlers
        self.study_handler = StudyHandler(
            gitlab_service=self.gitlab_service,
            sm2_service=self.sm2_service,
            grading_service=self.grading_service
        )
        self.upload_handler = UploadHandler(
            gitlab_service=self.gitlab_service
        )
        self.progress_handler = ProgressHandler(
            gitlab_service=self.gitlab_service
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
            if event.get("channel_type") == "im":
                self._route_message(event, say)

        # Handle file uploads
        @self.app.event("file_shared")
        def handle_file(event, say):
            self.upload_handler.handle_file_upload(event, say)

    def _route_message(self, event, say):
        """Route message to appropriate handler based on content"""
        text = event.get("text", "").lower()
        user = event.get("user")

        # Remove bot mention if present
        text = self._clean_message(text)

        logger.info(f"Received message from {user}: {text}")

        # Route to handlers
        if any(word in text for word in ["quiz", "study", "test me", "session"]):
            self.study_handler.handle(event, say)

        elif any(word in text for word in ["progress", "stats", "how am i doing"]):
            self.progress_handler.handle(event, say)

        elif any(word in text for word in ["process", "upload", "create study"]):
            self.upload_handler.handle(event, say)

        elif any(word in text for word in ["help", "commands", "what can you do"]):
            self._send_help(say)

        else:
            # Default response
            say(
                f"Hi! I'm Sofi, your study tutor. Try:\n"
                f"- `quiz me` - Start a study session\n"
                f"- `show progress` - See your stats\n"
                f"- `help` - See all commands"
            )

    def _clean_message(self, text):
        """Remove bot mention from message"""
        import re
        # Remove <@BOTID> mentions
        return re.sub(r'<@[A-Z0-9]+>', '', text).strip()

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
            "- `set session size [n]` - Questions per session\n"
        )

    def run(self):
        """Start the bot"""
        logger.info("Sofi is starting...")
        handler = SocketModeHandler(self.app, os.getenv("SLACK_APP_TOKEN"))
        handler.start()
