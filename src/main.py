#!/usr/bin/env python3
"""
Sofi - Educational Tutor Familiar
Entry point for the Slack bot
"""

import os
import logging
from pathlib import Path
from dotenv import load_dotenv

from slack_bot import SofiSlackBot

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def main():
    """Start Sofi"""
    # Load environment variables
    load_dotenv()

    # Verify required environment variables.
    # ANTHROPIC_API_KEY is only required in api auth mode; subscription
    # mode uses OAuth credentials from CLAUDE_CONFIG_DIR.
    required_vars = ['SLACK_BOT_TOKEN', 'SLACK_APP_TOKEN']
    if os.getenv('SOFI_AGENT_SDK_AUTH', 'api').lower() != 'subscription':
        required_vars.append('ANTHROPIC_API_KEY')

    use_local = os.getenv('SOFI_USE_LOCAL_FILES', 'true').lower() == 'true'
    if not use_local:
        required_vars.append('GITLAB_ACCESS_TOKEN')

    missing = [var for var in required_vars if not os.getenv(var)]
    if missing:
        logger.error(f"Missing required environment variables: {', '.join(missing)}")
        logger.error("Copy .env.example to .env and fill in your values")
        return

    if use_local:
        learners_path = Path(
            os.getenv(
                "SOFI_LEARNERS_PATH",
                str(Path(__file__).resolve().parent.parent / "learners"),
            )
        )
        if not learners_path.exists():
            logger.error(
                "SOFI_USE_LOCAL_FILES=true but the learner store path does not exist: %s",
                learners_path,
            )
            logger.error(
                "Set SOFI_LEARNERS_PATH to your PVC/dev learner directory, or set SOFI_USE_LOCAL_FILES=false."
            )
            return

    commit = os.getenv("GIT_COMMIT", "unknown")
    logger.info("Starting Sofi — commit=%s", commit)

    # Create and run the bot
    bot = SofiSlackBot()
    bot.run()


if __name__ == "__main__":
    main()
