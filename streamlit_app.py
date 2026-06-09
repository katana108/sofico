from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st
import yaml
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent
SRC_ROOT = ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

load_dotenv(ROOT / ".env")

DEFAULT_LEARNER_ROOT = Path(os.getenv("SOFI_LEARNERS_PATH", "/Users/amikeda/sofico-data"))
DEFAULT_USER_ID = os.getenv("SOFICO_APP_USER_ID", "anna")
DEFAULT_LEARNER_ROOT.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("SOFI_USE_LOCAL_FILES", "true")
os.environ.setdefault("SOFI_LEARNERS_PATH", str(DEFAULT_LEARNER_ROOT))

from orchestrator.session_controller import SessionController  # noqa: E402
from services.local_file_service import LocalFileService  # noqa: E402


st.set_page_config(page_title="Sofico", layout="wide")


def build_controller() -> SessionController:
    """Create the operational Sofico session heart for one rerun."""
    data_service = LocalFileService(base_path=str(DEFAULT_LEARNER_ROOT))
    return SessionController(
        project_root=ROOT,
        user_id=DEFAULT_USER_ID,
        data_service=data_service,
        source="streamlit",
        include_debug=False,
    )


def learner_dir() -> Path:
    return DEFAULT_LEARNER_ROOT / DEFAULT_USER_ID


def read_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").strip()


def read_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def strip_prefix(text: str) -> str:
    return text[len("Sofico: "):] if text.startswith("Sofico: ") else text


def render_chat_history(controller: SessionController) -> None:
    startup_messages = st.session_state.get("startup_messages", [])
    if startup_messages:
        for message in startup_messages:
            with st.chat_message("assistant"):
                st.markdown(strip_prefix(message))

    for message in controller.memory_service.get_history(DEFAULT_USER_ID):
        role = message.get("role", "assistant")
        content = str(message.get("content", "") or "").strip()
        if not content:
            continue
        if content.startswith("[system-note]"):
            st.caption(content.replace("[system-note]", "").strip())
            continue
        if content.startswith("[ingest]"):
            st.caption(f"Uploaded material: {content.replace('[ingest]', '').strip()}")
            continue
        render_role = "assistant" if role == "assistant" else "user"
        with st.chat_message(render_role):
            st.markdown(content)


def maybe_bootstrap_startup(controller: SessionController) -> None:
    if "startup_messages" not in st.session_state:
        st.session_state["startup_messages"] = controller.startup_messages()


def render_header() -> None:
    st.title("Sofico")
    st.caption(
        "Conversation first. Artifacts, memory, research, and inner life stay available at the side."
    )
    st.info(
        f"Code repo: `{ROOT}`\n\n"
        f"Learner store: `{DEFAULT_LEARNER_ROOT}`\n\n"
        f"Active learner: `{DEFAULT_USER_ID}`"
    )


def render_artifacts_panel(controller: SessionController) -> None:
    st.subheader("Artifacts")

    uploaded_file = st.file_uploader(
        "Upload a paper or notes",
        type=["txt", "md", "pdf", "docx", "html"],
        key="artifact-upload",
    )
    topic_hint = st.text_input("Topic hint", key="artifact-topic-hint")
    user_instructions = st.text_area(
        "Extra instructions for parsing",
        height=90,
        key="artifact-instructions",
        placeholder="Optional: focus on arguments, make simpler notes, extract definitions, etc.",
    )
    pasted_text = st.text_area(
        "Or paste source text directly",
        height=180,
        key="artifact-paste-text",
    )

    if st.button("Process material", key="process-material"):
        if uploaded_file is not None:
            outputs = controller.ingest_file_bytes(
                file_name=uploaded_file.name,
                content=uploaded_file.getvalue(),
                topic_hint=topic_hint or None,
                user_instructions=user_instructions or None,
            )
            st.session_state["artifact_panel_output"] = outputs
            st.rerun()
        elif pasted_text.strip():
            outputs = controller.ingest_text(
                pasted_text,
                topic_hint=topic_hint or None,
                user_instructions=user_instructions or None,
            )
            st.session_state["artifact_panel_output"] = outputs
            st.rerun()
        else:
            st.warning("Upload a file or paste source text first.")

    outputs = st.session_state.get("artifact_panel_output", [])
    if outputs:
        st.markdown("### Latest ingest result")
        for line in outputs:
            st.markdown(strip_prefix(line))

    topics = controller.data_service.get_available_topics(DEFAULT_USER_ID)
    if not topics:
        st.caption("No saved topics yet.")
        return

    chosen_topic = st.selectbox("Saved topic", topics, key="artifacts-topic")
    index_data = controller.data_service.get_topic_index(DEFAULT_USER_ID, chosen_topic) or {}
    documents = list(index_data.get("documents", []) or [])
    questions = list(index_data.get("questions", []) or [])

    st.markdown(f"**Documents in `{chosen_topic}`**")
    if documents:
        for item in documents[:12]:
            title = str(item.get("display_title") or item.get("title") or "untitled")
            authors = ", ".join(item.get("authors", []) or [])
            year = item.get("year", "")
            summary = str(item.get("summary_short", "") or "")
            line = f"- **{title}**"
            if authors:
                line += f" — {authors}"
            if year:
                line += f" ({year})"
            st.markdown(line)
            if summary:
                st.caption(summary)
    else:
        st.caption("No canonical documents saved in this topic yet.")

    artifact_counter = Counter(
        artifact.artifact_type.value
        for artifact in controller.artifact_store.find_by_topic(DEFAULT_USER_ID, chosen_topic)
    )
    if artifact_counter:
        st.markdown("**Artifact counts**")
        for kind, count in sorted(artifact_counter.items()):
            st.markdown(f"- {kind.replace('_', ' ')}: {count}")

    st.markdown(f"**Stored review questions:** {len(questions)}")


def render_quiz_panel(controller: SessionController) -> None:
    st.subheader("Quizzes")
    due_questions = controller.data_service.get_due_questions(DEFAULT_USER_ID)
    st.metric("Due now", len(due_questions))

    topics = controller.data_service.get_available_topics(DEFAULT_USER_ID)
    quiz_options = ["current focus"] + topics if topics else ["current focus"]
    selected = st.selectbox("Quiz target", quiz_options, key="quiz-target")
    if st.button("Start quiz", key="quiz-start"):
        prompt = "quiz me" if selected == "current focus" else f"quiz me on {selected}"
        controller.handle_input(prompt)
        st.rerun()

    if due_questions:
        by_topic = Counter(str(item.get("topic", "unknown") or "unknown") for item in due_questions)
        st.markdown("**Due by topic**")
        for topic, count in sorted(by_topic.items()):
            st.markdown(f"- {topic}: {count}")
    else:
        st.caption("No due questions right now.")


def render_progress_panel(controller: SessionController) -> None:
    st.subheader("Progress")
    stats = controller.data_service.get_user_stats(DEFAULT_USER_ID)
    cols = st.columns(3)
    cols[0].metric("Total questions", int(stats.get("total_questions", 0) or 0))
    cols[1].metric("Mastered", int(stats.get("mastered", 0) or 0))
    cols[2].metric("Due today", int(stats.get("due_today", 0) or 0))

    avg_mastery = float(stats.get("avg_mastery", 0) or 0)
    st.progress(max(0.0, min(1.0, avg_mastery)), text=f"Average mastery: {avg_mastery:.0%}")

    topics = dict(stats.get("topics", {}) or {})
    if topics:
        st.markdown("**By topic**")
        for topic, data in sorted(topics.items()):
            mastery = float((data or {}).get("mastery", 0) or 0)
            count = int((data or {}).get("count", 0) or 0)
            st.markdown(f"- {topic}: {mastery:.0%} across {count} questions")

    weak_areas = list(stats.get("weak_areas", []) or [])
    if weak_areas:
        st.markdown("**Weak areas**")
        for area in weak_areas[:5]:
            st.markdown(
                f"- {area.get('topic', 'unknown')}: {area.get('category', 'unknown')} "
                f"({float(area.get('mastery', 0) or 0):.0%})"
            )


def render_inner_life_panel(controller: SessionController) -> None:
    st.subheader("Inner Life")

    col1, col2 = st.columns(2)
    if col1.button("Update user model/profile", key="inner-user-model"):
        st.session_state["inner_life_output"] = controller.update_user_model_profile()
        st.rerun()
    if col2.button("Run self-model", key="inner-self-model"):
        st.session_state["inner_life_output"] = controller.generate_self_insight()
        st.rerun()
    if col1.button("Run dreaming", key="inner-dreaming"):
        st.session_state["inner_life_output"] = controller.generate_dream_insight()
        st.rerun()
    if col2.button("Show maintenance", key="inner-maintenance"):
        st.session_state["inner_life_output"] = controller.show_reflective_maintenance()
        st.rerun()

    outputs = st.session_state.get("inner_life_output", [])
    if outputs:
        st.markdown("### Latest inner-life output")
        for line in outputs:
            st.markdown(strip_prefix(line))

    proposals = controller.list_pending_proposals()
    st.markdown(f"### Pending proposals ({len(proposals)})")
    if not proposals:
        st.caption("No pending reflective proposals.")
    for proposal in proposals[:10]:
        proposal_id = str(proposal.get("proposal_id", "") or "")
        summary = str(proposal.get("summary", "") or "").strip()
        rationale = str(proposal.get("rationale", "") or "").strip()
        target = f"{proposal.get('target_file', '')}.{proposal.get('section', '')}".strip(".")
        created = str(proposal.get("created_at", "") or "")
        with st.container(border=True):
            st.markdown(f"**{proposal_id}**")
            st.caption(f"{created} · {proposal.get('kind', '')} · {target}")
            if summary:
                st.markdown(summary)
            if rationale:
                st.caption(f"Why: {rationale}")
            approve_col, reject_col = st.columns(2)
            if approve_col.button("Approve", key=f"approve-{proposal_id}"):
                st.session_state["inner_life_output"] = controller.approve_reflective_proposal(proposal_id)
                st.rerun()
            if reject_col.button("Reject", key=f"reject-{proposal_id}"):
                st.session_state["inner_life_output"] = controller.reject_reflective_proposal(proposal_id)
                st.rerun()

    self_model_text = read_text(learner_dir() / "self_model.md")
    dreaming_text = read_text(learner_dir() / "dreaming.md")
    if self_model_text:
        with st.expander("Current self-model", expanded=False):
            st.markdown(self_model_text)
    if dreaming_text:
        with st.expander("Current dreaming", expanded=False):
            st.markdown(dreaming_text)


def render_memory_panel(controller: SessionController) -> None:
    st.subheader("Memory")
    focus = controller.state.current_focus
    recent_focus = {
        "kind": getattr(focus, "focus_kind", None),
        "topic": getattr(focus, "topic", ""),
        "artifact_id": getattr(focus, "artifact_id", ""),
        "source_message": getattr(focus, "source_message", ""),
        "metadata": getattr(focus, "metadata", {}) or {},
    }
    st.markdown("### Recent focus")
    st.json(recent_focus)

    memory_dir = learner_dir()
    for label, file_name in [
        ("Tutor", "tutor.md"),
        ("Student profile", "student_profile.md"),
        ("Student model", "student_model.md"),
        ("Memory", "memory.md"),
        ("Conversation buffer", "conversation.yaml"),
        ("Recent task state", "recent_task_state.yaml"),
        ("Pending observations", "pending_observations.yaml"),
        ("Session state", "session_state.yaml"),
    ]:
        path = memory_dir / file_name
        if not path.exists():
            continue
        with st.expander(label, expanded=False):
            if path.suffix == ".md":
                st.markdown(read_text(path))
            else:
                st.code(yaml.safe_dump(read_yaml(path), sort_keys=False, allow_unicode=True), language="yaml")


def main() -> None:
    render_header()
    controller = build_controller()
    maybe_bootstrap_startup(controller)

    main_col, side_col = st.columns([2.2, 1.1], gap="large")

    with main_col:
        st.subheader("Conversation")
        render_chat_history(controller)
        prompt = "Message Sofico"
        if controller.capture_state:
            prompt = "Paste more text, then type END when done"
        user_message = st.chat_input(prompt)
        if user_message:
            controller.handle_input(user_message)
            st.rerun()

    with side_col:
        tabs = st.tabs(["Artifacts", "Quizzes", "Progress", "Inner Life", "Memory"])
        with tabs[0]:
            render_artifacts_panel(controller)
        with tabs[1]:
            render_quiz_panel(controller)
        with tabs[2]:
            render_progress_panel(controller)
        with tabs[3]:
            render_inner_life_panel(controller)
        with tabs[4]:
            render_memory_panel(controller)


if __name__ == "__main__":
    main()
