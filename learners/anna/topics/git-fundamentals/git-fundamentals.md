---
topic: "git_fundamentals"
tags: ["git", "version_control", "command", "procedure", "workflow"]
last_reviewed: null
next_review: null
overall_mastery: 0.0
total_sessions: 0

mastery_scores:
  Q1: 0.0
  Q2: 0.0
  Q3: 0.0
  Q4: 0.0
  Q5: 0.0
  Q6: 0.0
  Q7: 0.0
  Q8: 0.0
  Q9: 0.0
  Q10: 0.0
  Q11: 0.0
  Q12: 0.0
  Q13: 0.0
  Q14: 0.0
  Q15: 0.0
---

# Git Fundamentals

Git is a version control system — a time machine for files. Every change you save (commit) becomes a named snapshot in history you can return to. GitLab and GitHub are remote platforms that host Git repositories, enabling collaboration and backup.

The basic metaphor: your local folder is your desk; the remote repository is a shared office filing cabinet. `git push` files the work; `git pull` retrieves the latest from others.

---

## Core Concepts

**Repository (repo):** A folder tracked by Git, containing all files plus their full change history.

**Commit:** A saved snapshot of staged changes. Has a message, author, timestamp, and a unique hash (ID).

**Branch:** A parallel copy of the project for isolated work. `main` is the default production branch.

**Remote:** A hosted version of the repo (e.g., on GitLab). `origin` is the conventional name for the primary remote.

**Staging area:** A waiting room between edits and commits. `git add` moves files there; `git commit` saves them permanently.

---

## Standard Workflow

```
edit files → git add → git commit → git push
```

To get others' changes:
```
git pull
```

To start fresh from a remote repo:
```
git clone <url>
```

---

## Understanding Check: Anki Questions

**Q1:** What is a Git repository?

**A1:** A folder tracked by Git containing all project files plus the full history of every change made to them.

**Q2:** What does `git add` do?

**A2:** Moves changed files into the staging area — a waiting room preparing them for the next commit.

**Q3:** What is the difference between `git add` and `git commit`?

**A3:** `git add` stages changes (selects what to save); `git commit` permanently records the snapshot to history. Two separate steps.

**Q4:** What does `git push` do?

**A4:** Uploads your local commits to the remote repository (e.g., GitLab), making them available to others.

**Q5:** What does `git pull` do?

**A5:** Downloads and merges the latest commits from the remote into your local branch.

**Q6:** What is a branch in Git?

**A6:** A parallel version of the project where changes can be made independently without affecting the main codebase.

**Q7:** What is a merge conflict and why does it occur?

**A7:** It occurs when two branches change the same line of a file differently. Git cannot auto-decide which version wins and requires manual resolution.

**Q8:** What does `git clone <url>` do?

**A8:** Copies an entire remote repository to your local machine for the first time, including full history.

**Q9:** Write the three commands to stage, commit, and push a file called `notes.md`.

**A9:** `git add notes.md` → `git commit -m "your message"` → `git push`

**Q10:** What command shows you which files are modified, staged, or untracked?

**A10:** `git status`

**Q11:** What command shows the history of commits on the current branch?

**A11:** `git log`

**Q12:** How do you create and switch to a new branch called `feature-x`?

**A12:** `git checkout -b feature-x`

**Q13:** What is the purpose of a commit message?

**A13:** To describe what changed and why, making the project history human-readable. A good message is brief but specific.

**Q14:** How does Git branching support parallel development?

**A14:** Each branch is an isolated experiment. Multiple developers (or features) evolve simultaneously without interfering. Branches merge back to main when ready.

**Q15:** What is the difference between Git (the tool) and GitLab (the platform)?

**A15:** Git is the version control software running locally. GitLab is a web platform that hosts Git repositories remotely and adds collaboration features like merge requests, CI/CD, and issue tracking.
