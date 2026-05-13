"""Shared helpers for Anthropic API calls.

The ``llm_call()`` dispatcher routes every Anthropic call through the
configured auth path (``SOFI_AGENT_SDK_AUTH``):

* ``subscription`` — wraps ``claude_agent_sdk.query()`` against the
  Claude Max OAuth credentials (delivered by Taryn's
  ``refresh-claude-oauth.yml`` playbook to ``CLAUDE_CONFIG_DIR``).
  Slower (~5-15s per call from CLI subprocess cold start) but billed
  against the flat subscription, not API credits.
* ``api`` (default) — preserves the original ``anthropic.Anthropic``
  client path against ``ANTHROPIC_API_KEY``. Fast (~sub-second) but
  bills per request.

All call sites get the same return shape (an object whose
``content[0].text`` and ``stop_reason`` attributes work the same way
``llm_text(response)`` already extracts), so the existing
extract-and-parse code in services/handlers doesn't change.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from typing import Any, List, Optional

from core import agent_sdk_config

logger = logging.getLogger(__name__)

# claude-opus-4-7 is the fleet default (Pearl/Minh/Arturo/Roland/Chisel/
# Taryn/Wisp all use it). Sofi was previously on claude-sonnet-4-6; the
# switch was measured 2026-05-13 against the same llm_call payload in-pod:
#   sonnet-4-6: 4.48s
#   opus-4-7:   3.18s  (-29%)
# Cost is unchanged — Max subscription is flat regardless of model.
# Voice quality intact; see project_sofi_subscription_auth_live.md memory.
MODEL_DEFAULT = "claude-opus-4-7"

# Haiku-tier model for the per-turn observer (observation_service). That
# call fires after every learner message, so latency matters more than
# expressiveness — keep it on the fastest available tier.
MODEL_HAIKU = "claude-haiku-4-5"


def llm_text(response: Any, fallback: str = "") -> str:
    """Safely extract text from an Anthropic response.

    response.content[0].text crashes when the API returns an error block,
    a tool_use block, or an empty list. This helper returns the first text
    block it finds, or fallback if there is none.
    """
    for block in getattr(response, "content", []):
        if hasattr(block, "text") and block.text:
            return block.text.strip()
    return fallback


# ── llm_call dispatcher ──────────────────────────────────────────────


@dataclass
class _TextBlock:
    """Minimal Anthropic-Message-like text block."""

    text: str
    type: str = "text"


@dataclass
class _LLMResponse:
    """Shape-compatible with anthropic.types.Message for llm_text()."""

    content: List[_TextBlock] = field(default_factory=list)
    stop_reason: Optional[str] = None


def llm_call(
    *,
    model: str,
    max_tokens: int,
    messages: List[dict],
    system: Optional[str] = None,
    temperature: Optional[float] = None,
    tools: Optional[List[dict]] = None,
    thinking: Optional[dict] = None,
    label: str = "sofi-llm",
) -> Any:
    """Sync Claude call dispatcher.

    Args:
        model: Claude model name (e.g. "claude-sonnet-4-5-20250929").
        max_tokens: Cap on the response token count.
        messages: List of ``{"role": ..., "content": ...}`` dicts.
        system: Optional system prompt.
        temperature: Optional sampling temperature.
        tools: Optional list of Anthropic-hosted tool definitions
            (e.g. ``web_search``). Only honored in api mode — the
            subscription path has no equivalent for hosted tools and
            will log a warning and drop them.
        thinking: Optional extended-thinking config (e.g.
            ``{"type": "enabled", "budget_tokens": 4000}``). Only honored
            in api mode — subscription path's SDK does not expose this
            parameter at the messages.create level.
        label: Tag used in stderr-callback logs (subscription mode only).

    Returns:
        In api mode: the native ``anthropic.types.Message`` (preserves
        ``tool_use``/``server_tool_use``/``web_search_tool_result``
        blocks that some call sites inspect to bound chain-of-thought).
        In subscription mode: a ``_LLMResponse`` with text-only
        ``content``. Both shapes are compatible with
        ``llm_text(response)`` and ``response.content[0].text``.

    Raises:
        Exception: API/SDK errors propagate so each call site can keep
        its own try/except wrapping (matches the prior shape).
    """
    if agent_sdk_config.auth_mode() == "subscription":
        if tools:
            logger.warning(
                "llm_call: subscription mode does not support Anthropic-hosted "
                "tools (%s); proceeding without them. label=%s",
                [t.get("name") or t.get("type") for t in tools],
                label,
            )
        if thinking:
            logger.warning(
                "llm_call: subscription mode does not honor messages.create "
                "thinking= at the dispatcher level; proceeding without it. "
                "label=%s",
                label,
            )
        return _call_via_agent_sdk(
            model=model,
            max_tokens=max_tokens,
            messages=messages,
            system=system,
            label=label,
        )
    return _call_via_anthropic_api(
        model=model,
        max_tokens=max_tokens,
        messages=messages,
        system=system,
        temperature=temperature,
        tools=tools,
        thinking=thinking,
    )


def _call_via_anthropic_api(
    *,
    model: str,
    max_tokens: int,
    messages: List[dict],
    system: Optional[str],
    temperature: Optional[float],
    tools: Optional[List[dict]] = None,
    thinking: Optional[dict] = None,
) -> Any:
    """Raw Anthropic API path (bills against ANTHROPIC_API_KEY).

    Returns the native ``anthropic.types.Message`` directly so call
    sites that inspect non-text blocks (``server_tool_use``,
    ``web_search_tool_result``) — notably
    ``research_service._extract_final_synthesis`` and
    ``curriculum_handler._final_synthesis_text`` — see the full
    interleaved block list and can correctly bound chain-of-thought.
    """
    import anthropic

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if system is not None:
        kwargs["system"] = system
    if temperature is not None:
        kwargs["temperature"] = temperature
    if tools is not None:
        kwargs["tools"] = tools
    if thinking is not None:
        kwargs["thinking"] = thinking

    return client.messages.create(**kwargs)


def _call_via_agent_sdk(
    *,
    model: str,
    max_tokens: int,
    messages: List[dict],
    system: Optional[str],
    label: str,
) -> _LLMResponse:
    """Claude Agent SDK path (bills against Max subscription via OAuth).

    Synchronously wraps an async ``claude_agent_sdk.query()`` call via
    ``asyncio.run()``. Sofi is fully synchronous (slack_bolt sync,
    SocketModeHandler sync, no async def anywhere), so we're never
    inside a running event loop. The SDK's ``max_tokens`` parameter
    does not exist on ``ClaudeAgentOptions`` — we inject a soft cap
    into the system prompt instead.
    """
    return asyncio.run(
        _agent_sdk_query(
            model=model,
            max_tokens=max_tokens,
            messages=messages,
            system=system,
            label=label,
        )
    )


async def _agent_sdk_query(
    *,
    model: str,
    max_tokens: int,
    messages: List[dict],
    system: Optional[str],
    label: str,
) -> _LLMResponse:
    from claude_agent_sdk import (
        AssistantMessage,
        ClaudeAgentOptions,
        ResultMessage,
        TextBlock,
        query,
    )

    # Soft cap: SDK has no max_tokens option; inject into system prompt.
    if system:
        soft_capped_system = (
            f"{system}\n\n"
            f"Keep your response under approximately {max_tokens} tokens."
        )
    else:
        soft_capped_system = (
            f"Keep your response under approximately {max_tokens} tokens."
        )

    prompt = _collapse_messages_to_prompt(messages)

    options = ClaudeAgentOptions(
        system_prompt=soft_capped_system,
        model=model,
        max_turns=1,
        allowed_tools=[],
        env=agent_sdk_config.build_agent_env(),
        cli_path=agent_sdk_config.resolve_cli_path(),
        stderr=agent_sdk_config.build_stderr_callback(label),
    )

    collected = ""
    result_message: Optional[ResultMessage] = None

    async for message in query(prompt=prompt, options=options):
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    collected += block.text
        elif isinstance(message, ResultMessage):
            result_message = message

    if result_message is not None and result_message.is_error:
        raise RuntimeError(f"Claude Agent SDK error: {result_message.result}")

    if not collected:
        raise RuntimeError("Claude Agent SDK returned no text content")

    return _LLMResponse(
        content=[_TextBlock(text=collected.strip())],
        stop_reason=None,
    )


def _collapse_messages_to_prompt(messages: List[dict]) -> str:
    """Flatten a messages list into a single prompt with role markers.

    The Agent SDK only accepts a single ``prompt=str``. Single-user
    messages pass through verbatim; multi-turn histories get assistant
    turns quoted as ``(my previous response: ...)``.
    """
    if len(messages) == 1 and messages[0].get("role") == "user":
        return messages[0]["content"]

    parts: List[str] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if role == "assistant":
            parts.append(f"(my previous response was: {content})")
        else:
            parts.append(content)
    return "\n\n".join(parts)
