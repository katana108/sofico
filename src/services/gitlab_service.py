"""
GitLab Service
Reads and writes learner data from GitLab repos
"""

import os
import logging
import yaml
from datetime import date, datetime
from typing import List, Dict, Any, Optional
import gitlab

logger = logging.getLogger(__name__)


class GitLabService:
    """Manages GitLab operations for learner repos"""

    def __init__(self):
        self.gl = gitlab.Gitlab(
            url=os.getenv("GITLAB_URL", "https://gitlab.com"),
            private_token=os.getenv("GITLAB_ACCESS_TOKEN")
        )
        self.gl.auth()

        # Base path for learner repos
        self.base_project = os.getenv(
            "GITLAB_LEARNERS_PROJECT",
            "the-smithy1/agents/sofi"
        )
        self.learners_path = "learners"

    def get_due_questions(self, user_id: str) -> List[Dict[str, Any]]:
        """Get all questions due for review for a user"""
        questions = []
        today = date.today().isoformat()

        try:
            project = self.gl.projects.get(self.base_project)
            learner_path = f"{self.learners_path}/{self._user_folder(user_id)}"

            # Get all topic folders
            topics = self._list_folders(project, f"{learner_path}/topics")

            for topic in topics:
                index_path = f"{learner_path}/topics/{topic}/_index.yaml"
                try:
                    index_content = self._read_file(project, index_path)
                    index_data = yaml.safe_load(index_content)

                    for q in index_data.get("questions", []):
                        next_review = q.get("next_review")
                        # Include if no review date set or if due
                        if next_review is None or next_review <= today:
                            q["topic"] = topic
                            questions.append(q)

                except Exception as e:
                    logger.warning(f"Could not read index for {topic}: {e}")
                    continue

            # Sort by mastery (lowest first) then by last_reviewed (oldest first)
            questions.sort(key=lambda q: (
                q.get("mastery", 0),
                q.get("last_reviewed") or "1900-01-01"
            ))

            return questions

        except Exception as e:
            logger.error(f"Error getting due questions: {e}")
            return []

    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        """Get statistics for a user"""
        stats = {
            "total_questions": 0,
            "mastered": 0,
            "avg_mastery": 0,
            "total_sessions": 0,
            "due_today": 0,
            "topics": {},
            "weak_areas": []
        }

        try:
            project = self.gl.projects.get(self.base_project)
            learner_path = f"{self.learners_path}/{self._user_folder(user_id)}"
            today = date.today().isoformat()

            # Get all topic folders
            topics = self._list_folders(project, f"{learner_path}/topics")
            all_questions = []

            for topic in topics:
                index_path = f"{learner_path}/topics/{topic}/_index.yaml"
                try:
                    index_content = self._read_file(project, index_path)
                    index_data = yaml.safe_load(index_content)

                    topic_questions = index_data.get("questions", [])
                    topic_mastery = []

                    for q in topic_questions:
                        q["topic"] = topic
                        all_questions.append(q)
                        topic_mastery.append(q.get("mastery", 0))

                        if q.get("next_review") and q["next_review"] <= today:
                            stats["due_today"] += 1

                    if topic_mastery:
                        stats["topics"][topic] = {
                            "mastery": sum(topic_mastery) / len(topic_mastery),
                            "count": len(topic_mastery)
                        }

                except Exception:
                    continue

            # Calculate overall stats
            stats["total_questions"] = len(all_questions)
            if all_questions:
                masteries = [q.get("mastery", 0) for q in all_questions]
                stats["avg_mastery"] = sum(masteries) / len(masteries)
                stats["mastered"] = sum(1 for m in masteries if m >= 0.8)

            # Find weak areas (lowest mastery by topic+category)
            weak = {}
            for q in all_questions:
                key = (q["topic"], q.get("category", "unknown"))
                if key not in weak:
                    weak[key] = []
                weak[key].append(q.get("mastery", 0))

            weak_areas = [
                {
                    "topic": k[0],
                    "category": k[1],
                    "mastery": sum(v) / len(v)
                }
                for k, v in weak.items()
            ]
            weak_areas.sort(key=lambda x: x["mastery"])
            stats["weak_areas"] = weak_areas[:5]

            # Count sessions
            try:
                sessions = self._list_files(project, f"{learner_path}/sessions")
                stats["total_sessions"] = len(sessions)
            except Exception:
                pass

            return stats

        except Exception as e:
            logger.error(f"Error getting user stats: {e}")
            return stats

    def save_session_results(self, user_id: str, session: Dict[str, Any]):
        """Save session results - update indexes and create session log"""
        try:
            project = self.gl.projects.get(self.base_project)
            learner_path = f"{self.learners_path}/{self._user_folder(user_id)}"
            today = date.today().isoformat()

            # Group results by topic to update indexes
            by_topic = {}
            for result in session.get("results", []):
                if result.get("skipped"):
                    continue
                q_id = result.get("question_id", "")
                # Parse topic from question_id (format: "doc.md#Q1")
                # We stored topic in the question during session
                # For now, we'll need to look it up
                # This is a simplified version

            # Create session log
            session_content = self._format_session_log(session)
            session_path = f"{learner_path}/sessions/{today}.md"

            self._write_file(project, session_path, session_content)

            logger.info(f"Saved session for {user_id}")

        except Exception as e:
            logger.error(f"Error saving session: {e}")
            raise

    def _format_session_log(self, session: Dict[str, Any]) -> str:
        """Format session data as markdown log"""
        results = session.get("results", [])
        answered = [r for r in results if not r.get("skipped")]

        if answered:
            avg_score = sum(r["score"] for r in answered) / len(answered)
        else:
            avg_score = 0

        # Get unique topics
        questions = session.get("questions", [])
        topics = list(set(q.get("topic", "unknown") for q in questions))

        content = f"""---
date: {session.get('started_at', date.today().isoformat())}
questions_reviewed: {len(results)}
topics: {topics}
average_score: {avg_score:.2f}
---

## Session Summary

- Questions: {len(results)}
- Answered: {len(answered)}
- Skipped: {len(results) - len(answered)}
- Average score: {avg_score:.1f}/5

## Questions Reviewed

| # | Question | Score |
|---|----------|-------|
"""
        for i, r in enumerate(results, 1):
            if r.get("skipped"):
                content += f"| {i} | (skipped) | - |\n"
            else:
                content += f"| {i} | {r.get('question_id', '?')} | {r.get('score', 0)}/5 |\n"

        return content

    def _user_folder(self, user_id: str) -> str:
        """Convert Slack user ID to folder name"""
        # TODO: Map Slack IDs to folder names
        # For now, use a simple mapping
        user_map = {
            # Add mappings as needed
        }
        return user_map.get(user_id, "anna")  # Default to anna for testing

    def _list_folders(self, project, path: str) -> List[str]:
        """List folders in a path"""
        try:
            items = project.repository_tree(path=path, ref="main")
            return [item["name"] for item in items if item["type"] == "tree"]
        except Exception:
            return []

    def _list_files(self, project, path: str) -> List[str]:
        """List files in a path"""
        try:
            items = project.repository_tree(path=path, ref="main")
            return [item["name"] for item in items if item["type"] == "blob"]
        except Exception:
            return []

    def _read_file(self, project, path: str) -> str:
        """Read file content from GitLab"""
        f = project.files.get(file_path=path, ref="main")
        return f.decode().decode("utf-8")

    def _write_file(self, project, path: str, content: str):
        """Write or update file in GitLab"""
        try:
            # Try to update existing file
            f = project.files.get(file_path=path, ref="main")
            f.content = content
            f.save(branch="main", commit_message=f"Update {path}")
        except Exception:
            # Create new file
            project.files.create({
                "file_path": path,
                "branch": "main",
                "content": content,
                "commit_message": f"Create {path}"
            })
