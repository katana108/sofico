"""Web-backed research service for Sofico."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from llm_utils import MODEL_DEFAULT, llm_call
from core import agent_sdk_config


class ResearchService:
    """Run bounded external research queries with Sofico-style synthesis."""

    def __init__(self, model: str = MODEL_DEFAULT):
        self.model = model

    def research(
        self,
        *,
        user_message: str,
        learner_context: str = "",
        topic_hint: str = "",
        document_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Research a learner request and return a grounded synthesis."""
        # Allow research when either auth mode is functional: subscription
        # mode works via OAuth; api mode requires ANTHROPIC_API_KEY.
        # NOTE: web_search is an Anthropic-hosted tool, only available in
        # api mode — subscription mode will produce non-search-grounded
        # synthesis. llm_call() warns and drops the tools= block.
        if agent_sdk_config.auth_mode() != "subscription" and not os.getenv(
            "ANTHROPIC_API_KEY"
        ):
            return {
                "status": "error",
                "message": "Research is not configured in this runtime yet because no LLM credentials are available.",
            }

        doc_block = ""
        if document_context:
            doc_block = f"""
Saved document context:
- title: {document_context.get("title", "")}
- topic: {document_context.get("topic", "")}
- doc_type: {document_context.get("doc_type", "")}
- authors: {", ".join(document_context.get("authors", []) or [])}
- year: {document_context.get("year", "")}
- summary_short: {document_context.get("summary_short", "")}
- saved_notes_excerpt:
{str(document_context.get("notes", "") or "")[:2500]}

If the learner's request refers to this saved document, use it as a seed and explicitly separate:
1. what the saved document says
2. what newer or external sources add or challenge
"""

        prompt = f"""
You are Sofico doing research for a learner.

Learner request:
{user_message}

Learner context:
{learner_context or "No extra learner context provided."}

Topic hint:
{topic_hint or "None"}

{doc_block}

Use web search to answer the request.

Requirements:
- Be direct and helpful.
- If the learner asked for current or external sources, actually use web search.
- If a saved document was provided, distinguish saved-document claims from external research.
- End with a short "Sources to inspect next" section listing 3-5 concrete items or search directions.
- Do not mention backend tools or JSON.
""".strip()

        try:
            response = llm_call(
                model=self.model,
                max_tokens=2500,
                tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 8}],
                messages=[{"role": "user", "content": prompt}],
                label="research",
            )
            text = self._extract_final_synthesis(response.content)
            return {
                "status": "ok",
                "message": text or "I could not assemble a useful research summary from the current search results.",
            }
        except Exception as exc:
            return {
                "status": "error",
                "message": f"I hit a research runtime error: {exc}",
            }

    def follow_open_questions(
        self,
        *,
        questions: List[Any],
        learner_context: str = "",
        tutor_context: str = "",
        max_searches: int = 2,
        mode: str = "curiosity",
    ) -> List[Dict[str, Any]]:
        """Follow a small set of open questions with bounded web research.

        This is for Sofico's own reflective layers, not for direct learner Q&A.
        Each result stays inspectable:
        - the question
        - a short research summary
        - what changed after search
        - any new open questions that appeared
        """
        if agent_sdk_config.auth_mode() != "subscription" and not os.getenv("ANTHROPIC_API_KEY"):
            return []

        normalized_questions = self._normalize_questions(questions)[: max(0, int(max_searches))]
        results: List[Dict[str, Any]] = []
        for item in normalized_questions:
            question = item.get("question", "")
            if not question:
                continue
            prompt = f"""
You are Sofico doing a bounded curiosity search for your own reflective layer.

Mode:
{mode}

Question to follow:
{question}

Why it matters:
{item.get("why_it_matters", "") or "No extra rationale provided."}

Learner context:
{learner_context or "No extra learner context provided."}

Tutor context:
{tutor_context or "No extra tutor context provided."}

Use web search if it helps answer the question.

Return JSON ONLY in exactly this shape:
{{
  "question": "...",
  "result_summary": "...",
  "changed_after_search": ["..."],
  "new_open_questions": ["..."]
}}

Rules:
- Be concise but meaningful.
- Focus on what changes Sofico's understanding or future teaching.
- If the search was inconclusive, say so plainly in result_summary.
""".strip()

            try:
                response = llm_call(
                    model=self.model,
                    max_tokens=1400,
                    temperature=0,
                    tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 5}],
                    messages=[{"role": "user", "content": prompt}],
                    label="reflective-research",
                )
                raw = self._extract_final_synthesis(response.content).strip()
                if raw.startswith("```"):
                    raw = raw.strip("`").lstrip("json").strip()
                payload = json.loads(raw)
                results.append(
                    {
                        "question": str(payload.get("question", question) or question).strip(),
                        "result_summary": str(payload.get("result_summary", "") or "").strip(),
                        "changed_after_search": [
                            str(entry).strip()
                            for entry in (payload.get("changed_after_search", []) or [])
                            if str(entry).strip()
                        ][:5],
                        "new_open_questions": [
                            str(entry).strip()
                            for entry in (payload.get("new_open_questions", []) or [])
                            if str(entry).strip()
                        ][:5],
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "question": question,
                        "result_summary": f"Research runtime error: {exc}",
                        "changed_after_search": [],
                        "new_open_questions": [],
                    }
                )
        return results

    @staticmethod
    def _normalize_questions(questions: List[Any]) -> List[Dict[str, str]]:
        """Coerce reflective question inputs into a small stable list."""
        normalized: List[Dict[str, str]] = []
        seen = set()
        for item in questions or []:
            if isinstance(item, dict):
                question = str(item.get("question", "") or item.get("summary", "")).strip()
                why = str(item.get("why_it_matters", "") or item.get("rationale", "")).strip()
            else:
                question = str(item or "").strip()
                why = ""
            if not question:
                continue
            key = question.lower()
            if key in seen:
                continue
            seen.add(key)
            normalized.append({"question": question, "why_it_matters": why})
        return normalized

    @staticmethod
    def _extract_final_synthesis(content) -> str:
        """Return only the synthesis text after the last tool call.

        Web search responses interleave Claude's planning narration with
        tool_use and tool_result blocks. The user-facing answer is the text
        emitted after the final tool result; earlier text blocks are
        chain-of-thought ("Let me search...", "Now I have enough...") and
        must not leak to learners.
        """
        last_tool_idx = -1
        for idx, block in enumerate(content):
            block_type = getattr(block, "type", "")
            if block_type in {"server_tool_use", "web_search_tool_result", "tool_use", "tool_result"}:
                last_tool_idx = idx

        tail = content[last_tool_idx + 1:] if last_tool_idx >= 0 else content
        return "\n\n".join(
            block.text for block in tail if hasattr(block, "text") and block.text
        ).strip()
