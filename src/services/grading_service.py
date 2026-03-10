"""
Grading Service
Uses Claude to grade user answers with Sofi's personality
"""

import os
import json
import logging
from pathlib import Path
from typing import Dict, Any
import anthropic

logger = logging.getLogger(__name__)


class GradingService:
    """Grades user answers using Claude with Sofi's personality"""

    def __init__(self):
        self.client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY")
        )
        self.model = "claude-sonnet-4-20250514"

        # Load personality
        self.personality = self._load_personality()

    def _load_personality(self) -> Dict[str, Any]:
        """Load Sofi's personality configuration"""
        try:
            config_path = Path(__file__).parent.parent / "config" / "personality.json"
            with open(config_path) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Could not load personality: {e}")
            return {
                "name": "Sofi",
                "teaching_style": {"approach": "socratic", "feedback": "constructive"},
                "communication": {"tone": "patient and supportive"}
            }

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
            # Build personality context
            name = self.personality.get("name", "Sofi")
            teaching = self.personality.get("teaching_style", {})
            comm = self.personality.get("communication", {})

            prompt = f"""You are {name}, an educational tutor with a {teaching.get('approach', 'Socratic')} teaching approach.

Your personality:
- Tone: {comm.get('tone', 'patient and supportive')}
- Feedback style: {teaching.get('feedback', 'constructive')} - you give genuine encouragement, not empty praise
- You focus on understanding, not memorization
- You help learners see what they got right AND what to improve

You are grading a learner's spoken/typed answer to a study question. The answer may be informal, contain speech patterns, or be conversational - that's okay!

**Question:** {question}

**Expected Answer (reference):** {expected}

**Learner's Answer:** {user_answer}

Grade the answer from 0-5 using the SM-2 scale:
- 0: Complete blackout - no relevant information at all
- 1: Wrong, but showed some recognition of the topic area
- 2: Wrong, but close - they were in the right direction
- 3: Correct core concept, but missing key details or imprecise
- 4: Correct with only minor gaps or hesitation
- 5: Demonstrates clear understanding - complete and accurate

Important grading guidelines:
- The answer does NOT need to match word-for-word
- Focus on conceptual understanding, not exact phrasing
- Give credit for correct reasoning even if wording is informal
- If they got the main idea right, that's at least a 3
- Spoken answers may have filler words ("uh", "like") - ignore these
- Be accurate but encouraging - help them learn

Respond in this exact format:
SCORE: [0-5]
FEEDBACK: [2-3 sentences - first acknowledge what they got right, then explain what was missing or could be improved. Use a warm, encouraging tone.]"""

            logger.info(f"Grading answer for question: {question[:50]}...")

            response = self.client.messages.create(
                model=self.model,
                max_tokens=400,
                messages=[{"role": "user", "content": prompt}]
            )

            result = self._parse_response(response.content[0].text)
            logger.info(f"Grade result: score={result['score']}")
            return result

        except Exception as e:
            logger.error(f"Error grading answer: {e}")
            # Return error indicator - don't fake a grade
            error_msg = str(e)
            if "credit balance" in error_msg.lower():
                feedback = "⚠️ API credits exhausted. I couldn't grade this answer. Please check the reference answer and self-assess."
            else:
                feedback = "⚠️ I had trouble grading this. Please check the reference answer and self-assess."

            return {
                "score": None,  # None indicates grading failed
                "feedback": feedback,
                "error": True
            }

    def _parse_response(self, text: str) -> Dict[str, Any]:
        """Parse Claude's response into structured data"""
        lines = text.strip().split("\n")
        score = 3
        feedback_lines = []
        in_feedback = False

        for line in lines:
            if line.startswith("SCORE:"):
                try:
                    score_str = line.replace("SCORE:", "").strip()
                    # Handle cases like "SCORE: 4" or "SCORE: 4/5"
                    score = int(score_str.split("/")[0].strip())
                    score = max(0, min(5, score))  # Clamp to 0-5
                except ValueError:
                    pass
            elif line.startswith("FEEDBACK:"):
                feedback_lines.append(line.replace("FEEDBACK:", "").strip())
                in_feedback = True
            elif in_feedback and line.strip() and not line.startswith("SCORE"):
                # Continue collecting multi-line feedback
                feedback_lines.append(line.strip())

        feedback = " ".join(feedback_lines).strip()

        return {
            "score": score,
            "feedback": feedback or "Let's review this together."
        }
