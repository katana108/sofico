#!/usr/bin/env python3
"""Migrate learner files to the split student_profile/student_model layout.

This script is intentionally conservative:
- back up old files first
- build / normalize canonical files
- verify reload
- delete only the old profile.yaml when verification succeeds
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict

import yaml

from orchestrator.student_model import StudentModelStore
from orchestrator.student_profile import StudentProfileStore
from services.local_file_service import LocalFileService
from services.tutor_config_service import TutorConfigService


def load_user_map(learners_root: Path) -> Dict[str, str]:
    path = learners_root / "user_map.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def user_id_for_folder(folder: str, user_map: Dict[str, str]) -> str:
    for user_id, mapped_folder in user_map.items():
        if mapped_folder == folder:
            return user_id
    return folder


def backup_if_present(path: Path) -> None:
    if not path.exists():
        return
    backup = path.with_name(f"{path.stem}.pre-migration{path.suffix}")
    if backup.exists():
        return
    shutil.copy2(path, backup)


def ensure_tutor_shape(user_id: str, tutor_service: TutorConfigService) -> None:
    raw = tutor_service.load_raw(user_id)
    if not raw:
        return
    raw.setdefault("teaching_style", "")
    raw.setdefault("learner_requested_style", "")
    tutor_service.save(user_id, raw)


def ensure_memory_md(user_id: str, data_service: LocalFileService) -> None:
    memory = data_service.load_memory(user_id)
    if memory:
        data_service.save_memory(user_id, memory)


def migrate_one(
    *,
    user_id: str,
    learner_dir: Path,
    model_store: StudentModelStore,
    profile_store: StudentProfileStore,
    data_service: LocalFileService,
    tutor_service: TutorConfigService,
) -> None:
    old_profile = learner_dir / "profile.yaml"
    model_path = learner_dir / "student_model.yaml"

    if not old_profile.exists() and not model_path.exists():
        return

    backup_if_present(old_profile)
    backup_if_present(model_path)

    profile = profile_store.load(user_id)
    profile_store.save(user_id, profile)

    model = model_store.load(user_id)
    model_store.save(user_id, model)

    ensure_tutor_shape(user_id, tutor_service)
    ensure_memory_md(user_id, data_service)

    reloaded_profile = profile_store.load(user_id)
    reloaded_model = model_store.load(user_id)
    assert reloaded_profile.identity is not None
    assert reloaded_model.metadata is not None
    assert (learner_dir / "student_profile.yaml").exists()
    assert (learner_dir / "student_model.yaml").exists()
    assert (learner_dir / "student_profile.md").exists()
    assert (learner_dir / "student_model.md").exists()

    if old_profile.exists():
        old_profile.unlink()


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    learners_root = Path(project_root / "learners")
    user_map = load_user_map(learners_root)

    data_service = LocalFileService(str(learners_root))
    tutor_service = TutorConfigService(data_service)
    model_store = StudentModelStore(project_root)
    profile_store = StudentProfileStore(project_root)

    for learner_dir in sorted(learners_root.iterdir()):
        if not learner_dir.is_dir() or learner_dir.name.startswith("."):
            continue
        if learner_dir.name in {"archive", "__pycache__"}:
            continue
        mapped_folder = user_map.get(learner_dir.name)
        if mapped_folder and mapped_folder != learner_dir.name:
            print(f"skipping alias folder {learner_dir.name} -> {mapped_folder}")
            continue
        user_id = user_id_for_folder(learner_dir.name, user_map)
        migrate_one(
            user_id=user_id,
            learner_dir=learner_dir,
            model_store=model_store,
            profile_store=profile_store,
            data_service=data_service,
            tutor_service=tutor_service,
        )
        print(f"migrated {learner_dir.name}")


if __name__ == "__main__":
    main()
