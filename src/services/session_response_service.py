"""
Session Response Service
Unified LLM service for handling all user interactions during study sessions.
Uses Haiku for fast, cheap intent classification + grading in a single call.
"""

import os
import json
import logging
from typing import Dict, Any, Optional
import anthropic

from config.personality import get_system_prompt
from services.profile_service import ProfileService

logger = logging.getLogger(__name__)


class SessionResponseService:
    """
    Handles all user interactions with LLM-based intent classification.

    Responsibilities:
    - Classify routing intent (what does the user want to do?)
    - Classify in-session intent (answer, skip, end, followup, help)
    - Grade answers when intent is "answer"
    - Generate helpful responses
    - All using Haiku for speed and cost
    - Personalize based on learner profile
    """

    def __init__(self, data_service=None, memory_service=None):
        self.client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY")
        )
        self.model = "claude-sonnet-4-6"
        self.profile_service = ProfileService(data_service=data_service)
        self.memory_service = memory_service

    def answer_aside_with_search(self, question: str, notes_context: str = "") -> str:
        """
        Answer a curiosity question using web search + study notes + training knowledge.
        Used for 'aside' intents during quiz sessions.

        Returns the answer text, or empty string on failure (caller uses LLM fallback).
        """
        try:
            notes_block = (
                f"\nRelevant study notes (use if applicable):\n{notes_context[:2000]}\n"
            ) if notes_context else ""

            system = (
                "You are Sofi, an educational tutor. "
                "Answer the student's question concisely in 2-3 sentences. "
                "Use web search when the question is about a specific tool, product, or recent info "
                "that may not be in your training data. "
                "Draw from the study notes below if they are relevant."
                f"{notes_block}"
            )

            response = self.client.messages.create(
                model=self.model,
                max_tokens=350,
                tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 2}],
                system=system,
                messages=[{"role": "user", "content": question}]
            )

            # Extract text blocks (response may also contain tool_use/tool_result blocks)
            text_parts = [
                block.text for block in response.content
                if hasattr(block, "text") and block.text
            ]
            return " ".join(text_parts).strip()

        except Exception as e:
            logger.warning(f"Web search aside failed: {e}")
            return ""

    def extract_explain_topic(self, user_message: str, available_topics: list) -> Optional[str]:
        """
        Use LLM to understand what topic a user wants explained and match it
        against their available topics. Returns the matched topic name, or None
        if no specific topic is identifiable.
        """
        try:
            topics_str = "\n".join(f"- {t}" for t in available_topics) if available_topics else "(none)"
            response = self.client.messages.create(
                model=self.model,
                max_tokens=50,
                messages=[{"role": "user", "content": f"""A user said: "{user_message}"

They want something explained. What topic are they asking about?

Available topics:
{topics_str}

If they named a specific topic (or something that clearly matches one of the available topics), reply with ONLY that exact topic name from the list.
If they were vague ("explain something", "explain smth", "can you explain?") or didn't name a topic, reply with: none

Reply with ONLY the topic name or "none"."""}]
            )
            result = response.content[0].text.strip().lower()
            if result == "none":
                return None
            for t in available_topics:
                if t.lower() == result:
                    return t
            return None
        except Exception as e:
            logger.warning(f"LLM explain topic extraction failed: {e}")
            return None

    def resolve_topic(self, topic_filter: str, available_topics: list) -> str:
        """
        Use LLM to fuzzy-match a topic filter to the closest available topic folder.

        E.g. "language" → "portuguese-verbs", "blockchain" → "ton-blockchain"

        Returns the best matching topic name, or None if nothing fits.
        """
        if not available_topics:
            return None
        try:
            topics_str = "\n".join(f"- {t}" for t in available_topics)
            response = self.client.messages.create(
                model=self.model,
                max_tokens=50,
                messages=[{"role": "user", "content": f"""A user wants to study: "{topic_filter}"
Available topics:
{topics_str}

Which topic best matches what they want to study? Reply with ONLY the exact topic name from the list above, or "none" if nothing fits."""}]
            )
            result = response.content[0].text.strip().lower()
            # Find exact match in available topics (case-insensitive)
            for t in available_topics:
                if t.lower() == result:
                    return t
            return None
        except Exception as e:
            logger.warning(f"LLM topic resolution failed: {e}")
            return None

    def classify_intent(self, user_message: str) -> str:
        """
        Classify what the user wants to do (routing level).

        Returns one of: "quiz", "progress", "upload", "help", "greeting", "question", "unknown"
        """
        # Fast-path keyword shortcuts — only apply to short messages (commands, not content)
        msg = user_message.lower().strip()
        word_count = len(msg.split())
        if word_count <= 10:
            if any(kw in msg for kw in ["quiz me", "quiz on", "test me", "let's study", "lets study",
                                         "start session", "begin studying", "ready to learn",
                                         "practice", "study session"]):
                return "quiz"
            if any(kw in msg for kw in ["explain", "teach me", "walk me through", "explain this"]):
                return "explain"
            if msg in ["hi", "hey", "hello", "yo", "hiya", "sup"]:
                return "greeting"
            if any(kw in msg for kw in ["show progress", "my progress", "my stats", "how am i doing",
                                         "what needs work", "weak areas"]):
                return "progress"
            if any(kw in msg for kw in ["help", "commands", "what can you do"]):
                return "help"

        try:
            prompt = f"""You are Sofi, a study tutor bot. A user just sent you a message.
Classify their intent into ONE of these categories:

- quiz: They want to START a study session, practice session, be quizzed, etc.
  Examples: "quiz me", "let's study", "I want to practice", "test me", "start a session", "let's go", "ready to learn", "begin studying"
  ALSO quiz: "quiz me on portuguese", "quiz me on blockchain", "test me on X", "study X", "practice X" - any "quiz/test/study + topic" combo
  NOT: actual questions asking for information like "what is X?" or "explain X"

- explain: They want to understand/learn content (not be quizzed)
  Examples: "explain X to me", "teach me about Y", "walk me through Z", "explain this", "help me understand X"
  NOT: "quiz me on X" (that's quiz)

- question: They are asking a direct factual question wanting an answer
  Examples: "what is REST API?", "how does git work?", "explain blockchain", "what does X mean?"
  This is when they want information, not when they want to be quizzed

- progress: They want to see their stats, progress, how they're doing
  Examples: "show progress", "how am I doing", "my stats"

- upload: They want to upload or process study material
  Examples: "process this", "create study doc"

- help: They want to know what you can do
  Examples: "help", "what can you do", "commands"

- greeting: Just saying hi
  Examples: "hi", "hello", "hey"

- chat: Casual conversation, wants to talk, share something, or just connect
  Examples: "can we just talk for a sec?", "I'm feeling overwhelmed", "how are you",
  "I had a rough day", "tell me about yourself", "what do you think about...",
  "I've been thinking about...", anything conversational that isn't a study request
  USE THIS for anything that doesn't clearly fit another category

- unknown: Truly unclear even with context

USER MESSAGE: {user_message}

Respond with ONLY the category name, nothing else."""

            response = self.client.messages.create(
                model=self.model,
                max_tokens=20,
                messages=[{"role": "user", "content": prompt}]
            )

            intent = response.content[0].text.strip().lower()
            logger.info(f"Routing intent for '{user_message[:30]}...': {intent}")

            # Normalize
            if intent not in ["quiz", "explain", "progress", "upload", "help", "greeting", "question", "chat", "unknown"]:
                intent = "chat"  # Default to chat rather than a dead end

            return intent

        except Exception as e:
            logger.error(f"Error classifying intent: {e}")
            return "unknown"

    def process_message(
        self,
        user_message: str,
        question_text: str,
        expected_answer: str,
        category: str,
        topic: str,
        user_id: str = None,
        notes_context: str = ""
    ) -> Dict[str, Any]:
        """
        Process a user message during a study session.

        Args:
            user_message: What the user said
            question_text: The current quiz question
            expected_answer: The reference answer
            category: Question category (Recall, Explain, Apply, Connect)
            topic: The topic being studied
            notes_context: Full study notes for the topic (for RAG-based hints)

        Returns:
            {
                "intent": "answer" | "skip" | "end" | "followup" | "help",
                "score": int (0-5) or None,
                "response": str (feedback or help text),
                "error": bool (True if API failed)
            }
        """
        try:
            prompt = self._build_prompt(
                user_message, question_text, expected_answer, category, topic, user_id,
                notes_context=notes_context
            )

            logger.info(f"Processing message for question: {question_text[:50]}...")

            response = self.client.messages.create(
                model=self.model,
                max_tokens=700,
                messages=[{"role": "user", "content": prompt}]
            )

            result = self._parse_response(response.content[0].text)
            logger.info(f"Result: intent={result['intent']}, score={result.get('score')}")
            return result

        except Exception as e:
            logger.error(f"Error processing message: {e}")
            error_msg = str(e)

            if "credit balance" in error_msg.lower():
                feedback = "API credits exhausted."
            elif "rate" in error_msg.lower():
                feedback = "Rate limited, please try again."
            else:
                feedback = "I had trouble processing that."

            return {
                "intent": "error",
                "score": None,
                "response": feedback,
                "error": True
            }

    def _build_prompt(
        self,
        user_message: str,
        question_text: str,
        expected_answer: str,
        category: str,
        topic: str,
        user_id: str = None,
        notes_context: str = ""
    ) -> str:
        """Build the unified prompt for Haiku, personalized from learner profile"""

        # Category-specific grading guidance
        category_hints = {
            "Recall": """For Recall questions:
   - If they provide the requested facts/conjugations correctly, give 5/5
   - Minor typos are OK (está vs esta) - still 5/5
   - Providing extra correct information doesn't lower the score
   - Focus on: did they know the core fact?""",
            "Explain": """For Explain questions:
   - PARAPHRASING = FULL POINTS if the concept is correct
   - Same idea in different words = 5/5
   - Don't penalize for not matching exact wording
   - Focus on: do they understand the concept?""",
            "Apply": """For Apply questions:
   - If they demonstrate correct application of the concept, give 5/5
   - Different correct approach than reference answer is still 5/5
   - Focus on: can they use the knowledge correctly?""",
            "Connect": """For Connect questions:
   - If they show correct relationships between concepts, give 5/5
   - Different examples or explanations of the relationship are still 5/5
   - Focus on: do they see how things connect?"""
        }
        category_hint = category_hints.get(category, "")

        # Use personalized system prompt with memory context if available
        if user_id:
            memory_context = (
                self.memory_service.get_memory_context(user_id)
                if self.memory_service else ""
            )
            sophia_prompt = self.profile_service.build_personalized_system_prompt(
                user_id=user_id, context="feedback", memory_context=memory_context
            )
        else:
            sophia_prompt = get_system_prompt()

        notes_block = (
            f"\nSTUDY NOTES (draw on this when giving hints or deeper explanations):\n"
            f"{notes_context[:3000]}\n"
        ) if notes_context else ""

        return f"""{sophia_prompt}

QUESTION ({category} - {topic}):
{question_text}

REFERENCE ANSWER:
{expected_answer}
{notes_block}
STUDENT SAID:
{user_message}

Classify and respond:

1. ANSWER - They attempted to answer (or explicitly said they don't know):
   - Grade 0-5: 0=blank/no answer/said they don't know, 1=completely wrong concept, 2=some right elements but mostly wrong, 3=correct concept but missing key parts, 4=correct with very minor omissions, 5=correct (exact wording NOT required)
   - CRITICAL: ANY direct response to the question content = ANSWER, even if short or partial.
   - CRITICAL: "I don't know", "no idea", "don't remember", "no clue", "not sure" = ANSWER with score 0.
   - CRITICAL: Simple acknowledgments with NO content ("ok", "yes", "I see", "got it", "cool") = FOLLOWUP.
   - IMPORTANT: Same concept in different words = 5/5
   - {category_hint}
   - Give specific feedback on what was right/wrong
   - OPTIONAL (score 3-5 only): One brief sentence matching their motivation type from the profile above.

2. SKIP - They want to skip/move on ("skip", "next", "pass"):
   - Set intent to "skip"

3. END - They want to stop ("end", "stop", "quit", "done"):
   - Set intent to "end"

4. FOLLOWUP - They want a hint about the current question ("hint", "what does this mean", "explain", "help"):
   - Also use for bare acknowledgments ("ok", "yes", "cool") — ask them to try answering
   - Give a real hint drawn from the reference answer. End with "Give it a try!"
   - Do NOT deflect. Do NOT ask unrelated questions back.

5. ASIDE - They asked a genuine curiosity question unrelated to answering the current question:
   - Examples: "are X and Y the same thing?", "I wonder about Z", "how does W work?", "what kind of bot is X?"
   - A message that BOTH answers the current question AND asks a curiosity question = ANSWER (grade it) + address the aside in your feedback
   - For a pure curiosity question with no answer attempt: use aside
   - Answer their question in 2-3 sentences using your knowledge or the study notes above
   - End with: "Now — back to our question." (do not repeat the question text, the system will re-ask it)
   - Do NOT say "let's revisit this later" — answer it now

JSON format only:
{{"intent": "answer|skip|end|followup|aside", "score": null or 0-5, "response": "your text"}}

Rules:
- Only set "score" for intent="answer"
- Keep total response under 5 sentences
- For aside: answer directly, end with "Now — back to our question." """

    def _parse_response(self, text: str) -> Dict[str, Any]:
        """Parse the JSON response from Haiku"""
        import re as _re
        try:
            # Try to extract JSON from the response
            text = text.strip()

            # Handle case where model wraps in markdown code block
            if text.startswith("```"):
                lines = text.split("\n")
                json_lines = []
                in_json = False
                for line in lines:
                    if line.startswith("```") and not in_json:
                        in_json = True
                        continue
                    elif line.startswith("```") and in_json:
                        break
                    elif in_json:
                        json_lines.append(line)
                text = "\n".join(json_lines)

            # If still not pure JSON, try to find the JSON object in mixed text
            # e.g. "Here is my analysis. {"intent": "answer", ...}"
            if not text.startswith("{"):
                match = _re.search(r'\{[^{}]*"intent"[^{}]*\}', text, _re.DOTALL)
                if match:
                    text = match.group(0)
                else:
                    # Try broader match for nested JSON
                    match = _re.search(r'\{.*\}', text, _re.DOTALL)
                    if match:
                        text = match.group(0)

            # Parse JSON
            result = json.loads(text)

            # Validate and normalize
            intent = result.get("intent", "answer").lower()
            if intent not in ["answer", "skip", "end", "followup", "aside", "help"]:
                intent = "answer"  # Default to answer if unclear

            # Normalize "help" to "followup" for consistent handling
            if intent == "help":
                intent = "followup"

            score = result.get("score")
            if score is not None:
                score = max(0, min(5, int(score)))

            response = result.get("response", "")

            return {
                "intent": intent,
                "score": score,
                "response": response,
                "error": False
            }

        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning(f"Failed to parse response: {e}. Raw: {text[:200]}")

            # Fallback: try to extract useful info from non-JSON response
            text_lower = text.lower()

            if "skip" in text_lower:
                return {"intent": "skip", "score": None, "response": "Skipping...", "error": False}
            elif "end" in text_lower or "stop" in text_lower:
                return {"intent": "end", "score": None, "response": "Ending session...", "error": False}
            else:
                # Assume it's an answer attempt - extract any number as score
                import re
                numbers = re.findall(r'\b([0-5])\b', text)
                score = int(numbers[0]) if numbers else 3

                return {
                    "intent": "answer",
                    "score": score,
                    "response": text[:300] if len(text) > 300 else text,
                    "error": False
                }
