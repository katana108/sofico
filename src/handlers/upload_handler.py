"""
Upload Handler
Processes uploaded documents into study materials
"""

import logging
import os
import yaml
from pathlib import Path
from datetime import date
from typing import Dict, Any, Optional

from services.document_parser_service import DocumentParserService
from services.file_extraction_service import FileExtractionService

logger = logging.getLogger(__name__)


class UploadHandler:
    """Handles document uploads and processing"""

    def __init__(self, gitlab_service, slack_app=None):
        self.data_service = gitlab_service
        self.slack_app = slack_app
        self.parser = DocumentParserService()
        self.extractor = FileExtractionService(slack_client=slack_app)

    def handle(self, event, say):
        """Handle upload/process request — process inline text if present, otherwise show instructions"""
        import re
        user = event.get("user")
        raw_text = re.sub(r'<@[A-Z0-9]+>', '', event.get("text", "")).strip()

        # Strip common command prefixes to get the actual content
        content = raw_text
        for prefix in [
            "process this.", "process this,", "process this",
            "process the text above", "create a study doc",
            "create study doc", "process my notes",
        ]:
            if content.lower().startswith(prefix):
                content = content[len(prefix):].strip()
                break

        # If there's substantial content inline, process it directly
        if len(content.strip()) >= 50:
            self.process_text(content.strip(), user, say)
        else:
            say(
                "To create a study document:\n\n"
                "*Option 1: Paste your text*\n"
                "- Say `process this` and paste your notes in the same message\n\n"
                "*Option 2: Upload a file*\n"
                "- Upload a PDF, text, or DOCX file directly in chat\n\n"
                "_Tip: You can include a topic name — e.g. `process this [your notes] topic: Adobe Illustrator`_"
            )

    def handle_file_upload(self, event, say):
        """Handle a file upload event"""
        try:
            user = event.get("user_id") or event.get("user")
            file_id = event.get("file_id")

            if not self.slack_app:
                say("File uploads require Slack app configuration. Please paste text instead.")
                return

            say("Got your file! Extracting text... 📄")

            # Get file info from Slack
            file_info = self.slack_app.client.files_info(file=file_id)["file"]

            # Extract text
            text = self.extractor.extract_from_slack_file(file_info)

            if not text or len(text.strip()) < 50:
                say("I couldn't extract enough text from that file. Could you try:\n"
                    "- A different file format\n"
                    "- Pasting the text directly in chat")
                return

            say(f"Extracted {len(text)} characters. Generating personalized study materials... 🧠")

            # Process into study document
            result = self.parser.parse_document(
                content=text,
                user_id=user,
                topic_hint=None,  # TODO: Extract from message context
                user_instructions=None,
                data_service=self.data_service
            )

            # Save the study document
            self._save_study_document(user, result, say)

        except Exception as e:
            logger.error(f"Error processing file upload: {e}")
            say(f"Sorry, I encountered an error processing that file:\n{str(e)}\n\n"
                f"Try pasting the text directly, or contact support if this persists.")

    def process_text(
        self,
        text: str,
        user: str,
        say,
        topic_hint: Optional[str] = None,
        user_instructions: Optional[str] = None
    ):
        """Process pasted text into a study document"""
        try:
            if len(text.strip()) < 50:
                say("That text seems too short to create a meaningful study document. "
                    "Please provide more content (at least a paragraph or two).")
                return

            say(f"Processing your text ({len(text)} characters)... 🧠")

            # Parse into study document
            result = self.parser.parse_document(
                content=text,
                user_id=user,
                topic_hint=topic_hint,
                user_instructions=user_instructions,
                data_service=self.data_service
            )

            # Save the study document
            self._save_study_document(user, result, say)

        except Exception as e:
            logger.error(f"Error processing text: {e}")
            say(f"Sorry, I encountered an error:\n{str(e)}\n\n"
                f"Please try again or contact support if this persists.")

    def _save_study_document(self, user: str, result: Dict[str, Any], say):
        """Save study document and update index"""
        try:
            topic = result["topic"]
            study_doc = result["study_document"]
            questions = result["questions"]
            tags = result["tags"]

            # Determine paths
            from services.local_file_service import LocalFileService
            if isinstance(self.data_service, LocalFileService):
                # Local file service
                user_folder = self.data_service._user_folder(user)
                learner_path = self.data_service.base_path / user_folder
                topics_root = learner_path / "topics"

                # Check if this document belongs in an existing topic folder
                existing_topics = [
                    d.name for d in topics_root.iterdir()
                    if d.is_dir() and not d.name.startswith('.')
                ] if topics_root.exists() else []

                original_topic = topic  # keep original for filename
                matched_topic = self.parser.find_matching_topic(topic, tags, existing_topics)

                if matched_topic:
                    folder_topic = matched_topic
                    merged = True
                else:
                    folder_topic = topic
                    merged = False

                topic_path = topics_root / folder_topic
                topic_path.mkdir(parents=True, exist_ok=True)

                # Save study document — use original topic name as filename when merging
                doc_filename = original_topic if merged else folder_topic
                doc_path = topic_path / f"{doc_filename}.md"
                with open(doc_path, 'w') as f:
                    f.write(study_doc)

                # Update or create index
                index_path = topic_path / "_index.yaml"
                self._update_index(index_path, questions, tags, folder_topic)

                if merged:
                    say(
                        f"✅ *Study document added to existing topic!*\n\n"
                        f"**Folder:** {folder_topic}\n"
                        f"**File:** `{doc_filename}.md`\n"
                        f"**Questions added:** {len(questions)}\n"
                        f"**Tags:** {', '.join(tags)}\n\n"
                        f"Ready to study? Say *\"quiz me on {folder_topic}\"* to start!"
                    )
                else:
                    say(
                        f"✅ *Study document created!*\n\n"
                        f"**Topic:** {folder_topic}\n"
                        f"**Questions:** {len(questions)} across all 4 categories\n"
                        f"**Tags:** {', '.join(tags)}\n\n"
                        f"Ready to study? Say *\"quiz me on {folder_topic}\"* to start!"
                    )

                logger.info(f"Saved study document for user {user}, topic {folder_topic} (merged={merged})")

            else:
                # GitLab service - TODO: implement GitLab save
                say("GitLab upload is not yet implemented. Using local files for now.")
                logger.warning("GitLab document save not implemented")

        except Exception as e:
            logger.error(f"Error saving study document: {e}")
            raise

    def _update_index(self, index_path: Path, questions: list, tags: list, topic: str):
        """Update or create topic index with new questions"""
        try:
            # Load existing index or create new
            if index_path.exists():
                with open(index_path, 'r') as f:
                    index_data = yaml.safe_load(f) or {}
            else:
                index_data = {
                    "topic": topic,
                    "last_updated": date.today().isoformat(),
                    "questions": []
                }

            # Add tags to questions
            for q in questions:
                q["tags"] = tags  # Use document tags for all questions

            # Append new questions
            existing_ids = {q["id"] for q in index_data.get("questions", [])}
            for q in questions:
                if q["id"] not in existing_ids:
                    index_data["questions"].append(q)

            # Update timestamp
            index_data["last_updated"] = date.today().isoformat()

            # Save index
            with open(index_path, 'w') as f:
                yaml.dump(index_data, f, default_flow_style=False, allow_unicode=True)

            logger.info(f"Updated index for topic {topic}: {len(questions)} new questions")

        except Exception as e:
            logger.error(f"Error updating index: {e}")
            raise
