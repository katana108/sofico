"""
Grading Service
Uses Claude to grade user answers
"""

import os
import logging
from typing import Dict, Any
import anthropic

logger = logging.getLogger(__name__)


class GradingService:
    """Grades user answers using Claude"""

    def __init__(self):
        self.client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY")
        )
        self.model = "claude-sonnet-4-20250514"

    def grade_answer(
        self,
        question: str,
        expected: str,
        user_answer: str
    ) -> Dict[str, Any]:
        """
        Grade a user's answer against the expected answer.

        Returns:
            {
                "score": int (0-5),
                "feedback": str
            }
        """
        try:
            prompt = f"""You are grading a learner's answer to a study question.

**Question:** {question}

**Expected Answer:** {expected}

**Learner's Answer:** {user_answer}

Grade the answer from 0-5:
- 0: Complete blackout - no relevant information
- 1: Wrong answer, but showed recognition of the topic
- 2: Wrong answer, but the correct answer would have been easy to recall
- 3: Correct, but with difficulty or missing some key points
- 4: Correct, with minor hesitation or small omissions
- 5: Perfect recall - complete and accurate

Important:
- The learner's answer does NOT need to be word-for-word
- Focus on whether they understood the concept
- Give credit for correct reasoning even if wording differs
- Be encouraging but accurate

Respond in this exact format:
SCORE: [0-5]
FEEDBACK: [1-2 sentences of constructive feedback]
MISSING: [If score < 5, what was missing or incorrect. Otherwise write "None"]"""

            response = self.client.messages.create(
                model=self.model,
                max_tokens=300,
                messages=[{"role": "user", "content": prompt}]
            )

            return self._parse_response(response.content[0].text)

        except Exception as e:
            logger.error(f"Error grading answer: {e}")
            # Return a default grade on error
            return {
                "score": 3,
                "feedback": "I had trouble grading this. Please review the expected answer."
            }

    def _parse_response(self, text: str) -> Dict[str, Any]:
        """Parse Claude's response into structured data"""
        lines = text.strip().split("\n")
        score = 3
        feedback = ""

        for line in lines:
            if line.startswith("SCORE:"):
                try:
                    score = int(line.replace("SCORE:", "").strip())
                    score = max(0, min(5, score))  # Clamp to 0-5
                except ValueError:
                    pass
            elif line.startswith("FEEDBACK:"):
                feedback = line.replace("FEEDBACK:", "").strip()
            elif line.startswith("MISSING:"):
                missing = line.replace("MISSING:", "").strip()
                if missing and missing.lower() != "none":
                    feedback += f" Missing: {missing}"

        return {
            "score": score,
            "feedback": feedback or "Answer reviewed."
        }
