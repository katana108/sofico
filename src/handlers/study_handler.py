"""
Study Handler
Manages quiz sessions with spaced repetition and interleaving
"""

import logging
from datetime import date
from typing import List, Dict, Any

logger = logging.getLogger(__name__)


class StudyHandler:
    """Handles study/quiz sessions"""

    def __init__(self, gitlab_service, sm2_service, grading_service):
        self.gitlab = gitlab_service
        self.sm2 = sm2_service
        self.grading = grading_service
        self.active_sessions = {}  # user_id -> session state

    def handle(self, event, say):
        """Handle study request"""
        user = event.get("user")
        text = event.get("text", "").lower()

        # Check if user has an active session
        if user in self.active_sessions:
            self._handle_answer(user, text, say)
        else:
            self._start_session(user, text, say)

    def _start_session(self, user: str, text: str, say):
        """Start a new study session"""
        say("Let me find your due questions...")

        try:
            # Get due questions from GitLab
            questions = self.gitlab.get_due_questions(user)

            if not questions:
                say(
                    "No questions due for review today! "
                    "Upload some study material or check back tomorrow."
                )
                return

            # Apply interleaving - shuffle across topics
            questions = self._interleave_questions(questions)

            # Limit to session size
            session_size = 15  # TODO: Get from user config
            questions = questions[:session_size]

            # Store session state
            self.active_sessions[user] = {
                "questions": questions,
                "current_index": 0,
                "results": [],
                "started_at": date.today().isoformat()
            }

            say(
                f"Starting study session with {len(questions)} questions.\n"
                f"Topics: {', '.join(set(q['topic'] for q in questions))}\n\n"
                f"Answer in your own words. I'll grade and give feedback.\n"
                f"Type `skip` to skip, `end` to finish early.\n\n"
                f"---"
            )

            self._ask_next_question(user, say)

        except Exception as e:
            logger.error(f"Error starting session: {e}")
            say(f"Sorry, I couldn't start the session. Error: {str(e)}")

    def _ask_next_question(self, user: str, say):
        """Ask the next question in the session"""
        session = self.active_sessions.get(user)
        if not session:
            return

        idx = session["current_index"]
        questions = session["questions"]

        if idx >= len(questions):
            self._end_session(user, say)
            return

        q = questions[idx]
        say(
            f"*Question {idx + 1}/{len(questions)}* ({q['topic']} - {q['category']})\n\n"
            f"{q['text']}"
        )

    def _handle_answer(self, user: str, answer: str, say):
        """Handle user's answer to current question"""
        session = self.active_sessions.get(user)
        if not session:
            return

        # Check for special commands
        if answer.strip().lower() == "skip":
            session["results"].append({"skipped": True})
            session["current_index"] += 1
            say("Skipped. Moving on...")
            self._ask_next_question(user, say)
            return

        if answer.strip().lower() == "end":
            self._end_session(user, say)
            return

        # Get current question
        idx = session["current_index"]
        q = session["questions"][idx]

        # Grade the answer using AI
        say("Grading...")
        grade_result = self.grading.grade_answer(
            question=q["text"],
            expected=q["answer"],
            user_answer=answer
        )

        # Update SM-2 scheduling
        new_schedule = self.sm2.update_schedule(
            q,
            grade_result["score"]
        )

        # Store result
        session["results"].append({
            "question_id": q["id"],
            "score": grade_result["score"],
            "feedback": grade_result["feedback"],
            "new_schedule": new_schedule
        })

        # Show feedback
        score_emoji = ["", "", "", "", "", ""][grade_result["score"]]
        say(
            f"{score_emoji} *Score: {grade_result['score']}/5*\n\n"
            f"{grade_result['feedback']}\n\n"
            f"*Expected answer:* {q['answer']}\n\n"
            f"---"
        )

        # Move to next question
        session["current_index"] += 1
        self._ask_next_question(user, say)

    def _end_session(self, user: str, say):
        """End the session and save results"""
        session = self.active_sessions.get(user)
        if not session:
            return

        results = session["results"]
        total = len(results)
        answered = [r for r in results if not r.get("skipped")]
        skipped = total - len(answered)

        if answered:
            avg_score = sum(r["score"] for r in answered) / len(answered)
        else:
            avg_score = 0

        # Save results to GitLab
        try:
            self.gitlab.save_session_results(user, session)
            say(
                f"*Session Complete!*\n\n"
                f"Questions: {total}\n"
                f"Answered: {len(answered)}\n"
                f"Skipped: {skipped}\n"
                f"Average score: {avg_score:.1f}/5\n\n"
                f"Your progress has been saved. See you next time!"
            )
        except Exception as e:
            logger.error(f"Error saving session: {e}")
            say(f"Session ended but I couldn't save results: {str(e)}")

        # Clean up
        del self.active_sessions[user]

    def _interleave_questions(self, questions: List[Dict]) -> List[Dict]:
        """Shuffle questions to interleave topics"""
        from random import shuffle

        # Group by topic
        by_topic = {}
        for q in questions:
            topic = q.get("topic", "unknown")
            if topic not in by_topic:
                by_topic[topic] = []
            by_topic[topic].append(q)

        # Interleave: take one from each topic in rotation
        result = []
        topic_lists = list(by_topic.values())

        # Shuffle within each topic
        for lst in topic_lists:
            shuffle(lst)

        # Round-robin through topics
        while any(topic_lists):
            for lst in topic_lists:
                if lst:
                    result.append(lst.pop(0))
            topic_lists = [lst for lst in topic_lists if lst]

        return result
