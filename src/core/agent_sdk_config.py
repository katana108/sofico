"""Shared configuration helpers for Claude Agent SDK consumers.

Centralizes auth mode resolution and CLI path discovery used by the
sync llm_call() dispatcher in ``src/llm_utils.py``. When
``SOFI_AGENT_SDK_AUTH=subscription`` is set, every Anthropic call
routes through ``claude_agent_sdk.query()`` against the Claude Max
OAuth credentials; otherwise it falls back to the raw Anthropic API.
"""

import logging
import os
import shutil
from typing import Callable, Optional

logger = logging.getLogger(__name__)


def build_stderr_callback(label: str) -> Callable[[str], None]:
    """Return a callback that logs Claude CLI stderr lines.

    The Agent SDK only captures stderr when ``ClaudeAgentOptions.stderr``
    is set.  Without it, the real error message is lost on exit-code-1
    crashes (only a placeholder ``"Check stderr output for details"``
    reaches the caller).
    """
    _logger = logging.getLogger(f"{__name__}.stderr.{label}")

    def _on_stderr(line: str) -> None:
        _logger.warning("[claude-cli:%s] %s", label, line)

    return _on_stderr


def build_agent_env() -> dict[str, str]:
    """Build the env dict for the Agent SDK subprocess.

    Controlled by ``SOFI_AGENT_SDK_AUTH``:

    * ``subscription`` — override ``ANTHROPIC_API_KEY`` with an empty string
      so the Claude Code subprocess ignores it and falls through to
      ``claude login`` (Max Pro subscription auth).
    * ``api`` (default) — return an empty dict, inheriting the parent
      process's ``ANTHROPIC_API_KEY`` for standard API billing.
    """
    auth_mode = os.getenv("SOFI_AGENT_SDK_AUTH", "api").lower()
    if auth_mode == "subscription":
        logger.debug("Agent SDK auth: subscription (claude login)")
        env: dict[str, str] = {"ANTHROPIC_API_KEY": ""}
        config_dir = os.getenv("CLAUDE_CONFIG_DIR")
        if config_dir:
            env["CLAUDE_CONFIG_DIR"] = config_dir
        return env
    logger.debug("Agent SDK auth: api (ANTHROPIC_API_KEY)")
    return {}


def resolve_cli_path() -> Optional[str]:
    """Resolve the Claude Code CLI path for subscription auth.

    In subscription mode, the SDK's bundled CLI won't have ``claude login``
    credentials.  We must use the system-installed CLI instead.

    Returns the system CLI path for subscription mode, or ``None`` to let
    the SDK use its default resolution (bundled first, then system).
    """
    auth_mode = os.getenv("SOFI_AGENT_SDK_AUTH", "api").lower()
    if auth_mode != "subscription":
        return None

    cli_path = os.getenv("SOFI_AGENT_SDK_CLI_PATH") or shutil.which("claude")
    if cli_path:
        logger.debug("Agent SDK CLI: %s", cli_path)
    else:
        logger.warning("subscription mode but 'claude' not found on PATH")
    return cli_path


def auth_mode() -> str:
    """Return the resolved auth mode: 'subscription' or 'api'."""
    return os.getenv("SOFI_AGENT_SDK_AUTH", "api").lower()
