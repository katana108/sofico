"""Persist and manage reflective proposals awaiting human review."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4


def _utc_now() -> str:
    """Return a stable UTC timestamp."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ProposalQueueService:
    """Central inbox for self-model and dreaming proposals."""

    def __init__(self, data_service: Any):
        self.data_service = data_service

    def load(self, user_id: str) -> Dict[str, Any]:
        """Load the proposal queue or return a default shell."""
        if hasattr(self.data_service, "load_proposal_queue"):
            try:
                raw = dict(self.data_service.load_proposal_queue(user_id) or {})
                return self._normalize(raw)
            except Exception:
                pass
        return self._default_state()

    def save(self, user_id: str, state: Dict[str, Any]) -> None:
        """Persist the proposal queue."""
        if not hasattr(self.data_service, "save_proposal_queue"):
            raise RuntimeError("Data service does not support proposal queue persistence")
        normalized = self._normalize(state)
        normalized["metadata"]["last_updated"] = _utc_now()
        normalized["metadata"]["pending_count"] = len(
            [item for item in normalized["proposals"] if str(item.get("status", "") or "") == "pending"]
        )
        self.data_service.save_proposal_queue(user_id, normalized)

    def ingest_reflective_entry(self, user_id: str, source: str, entry: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Append proposals distilled from one self-model or dreaming entry."""
        state = self.load(user_id)
        proposals = list(state.get("proposals", []) or [])
        appended: List[Dict[str, Any]] = []
        for proposal in self._build_proposals(source, entry):
            if self._contains_equivalent(proposals, proposal):
                continue
            proposals.append(proposal)
            appended.append(proposal)
        if appended:
            proposals.sort(key=lambda item: str(item.get("created_at", "") or ""), reverse=True)
            state["proposals"] = proposals[:200]
            self.save(user_id, state)
        return appended

    def list_proposals(self, user_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return proposals, optionally filtered by status, newest first."""
        proposals = list(self.load(user_id).get("proposals", []) or [])
        if status:
            proposals = [item for item in proposals if str(item.get("status", "") or "") == status]
        proposals.sort(key=lambda item: str(item.get("created_at", "") or ""), reverse=True)
        return proposals

    def get_proposal(self, user_id: str, proposal_id: str) -> Optional[Dict[str, Any]]:
        """Load one proposal by id."""
        for proposal in self.list_proposals(user_id):
            if str(proposal.get("proposal_id", "") or "") == str(proposal_id or ""):
                return proposal
        return None

    def update_status(self, user_id: str, proposal_id: str, *, status: str, extra: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Update one proposal status and persist the queue."""
        state = self.load(user_id)
        proposals = list(state.get("proposals", []) or [])
        updated: Optional[Dict[str, Any]] = None
        for proposal in proposals:
            if str(proposal.get("proposal_id", "") or "") != str(proposal_id or ""):
                continue
            proposal["status"] = status
            proposal["decided_at"] = _utc_now()
            for key, value in dict(extra or {}).items():
                proposal[key] = value
            updated = dict(proposal)
            break
        if updated is None:
            return None
        state["proposals"] = proposals
        self.save(user_id, state)
        return updated

    def pending_count(self, user_id: str) -> int:
        """Return the count of pending proposals for a learner."""
        return len(self.list_proposals(user_id, status="pending"))

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        now = _utc_now()
        return {
            "proposals": [],
            "metadata": {
                "schema_version": 1,
                "created_at": now,
                "last_updated": now,
                "pending_count": 0,
            },
        }

    def _normalize(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        state = deepcopy(raw or {})
        state.setdefault("proposals", [])
        metadata = dict(state.get("metadata", {}) or {})
        metadata.setdefault("schema_version", 1)
        metadata.setdefault("created_at", _utc_now())
        metadata.setdefault("last_updated", _utc_now())
        state["metadata"] = metadata
        return state

    def _build_proposals(self, source: str, entry: Dict[str, Any]) -> List[Dict[str, Any]]:
        proposals: List[Dict[str, Any]] = []
        source_entry_id = str(entry.get("entry_id", "") or "")
        created_at = str(entry.get("generated_at", "") or "") or _utc_now()
        generated_date = str(entry.get("generated_date", "") or "")

        target_section = "self_model_adaptations" if source == "self_model" else "dreaming_adaptations"
        for item in list(entry.get("candidate_tutor_adaptations", []) or []):
            summary = str(item.get("summary", "") or "").strip()
            rationale = str(item.get("rationale", "") or "").strip()
            if not summary:
                continue
            proposals.append(
                self._proposal_shell(
                    source=source,
                    source_entry_id=source_entry_id,
                    created_at=created_at,
                    generated_date=generated_date,
                    kind="tutor_adaptation",
                    target_file="tutor",
                    section=target_section,
                    summary=summary,
                    rationale=rationale,
                    payload={
                        "summary": summary,
                        "rationale": rationale,
                        "status": str(item.get("status", "") or "candidate"),
                    },
                )
            )

        for item in list(entry.get("proposed_trait_adjustments", []) or []):
            trait = str(item.get("trait", "") or "").strip()
            if not trait:
                continue
            proposals.append(
                self._proposal_shell(
                    source=source,
                    source_entry_id=source_entry_id,
                    created_at=created_at,
                    generated_date=generated_date,
                    kind="trait_adjustment",
                    target_file="tutor",
                    section="ocean",
                    summary=f"Change {trait} from {item.get('current_value', 0)} to {item.get('proposed_value', 0)}",
                    rationale=str(item.get("rationale", "") or "").strip(),
                    payload=dict(item),
                )
            )

        for item in list(entry.get("candidate_learner_model_updates", []) or []):
            target_file = str(item.get("target_file", "") or "").strip()
            section = str(item.get("section", "") or "").strip()
            summary = str(item.get("summary", "") or "").strip()
            rationale = str(item.get("rationale", "") or "").strip()
            if target_file not in {"student_profile", "student_model"} or not section or not summary:
                continue
            proposals.append(
                self._proposal_shell(
                    source=source,
                    source_entry_id=source_entry_id,
                    created_at=created_at,
                    generated_date=generated_date,
                    kind="learner_model_update",
                    target_file=target_file,
                    section=section,
                    summary=summary,
                    rationale=rationale,
                    payload=dict(item),
                )
            )
        return proposals

    def _proposal_shell(
        self,
        *,
        source: str,
        source_entry_id: str,
        created_at: str,
        generated_date: str,
        kind: str,
        target_file: str,
        section: str,
        summary: str,
        rationale: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "proposal_id": uuid4().hex[:10],
            "created_at": created_at,
            "generated_date": generated_date,
            "source": source,
            "source_entry_id": source_entry_id,
            "kind": kind,
            "target_file": target_file,
            "section": section,
            "summary": summary,
            "rationale": rationale,
            "status": "pending",
            "decided_at": "",
            "applied_at": "",
            "payload": payload,
        }

    def _contains_equivalent(self, existing: List[Dict[str, Any]], candidate: Dict[str, Any]) -> bool:
        target = (
            str(candidate.get("source_entry_id", "") or ""),
            str(candidate.get("kind", "") or ""),
            str(candidate.get("target_file", "") or ""),
            str(candidate.get("section", "") or ""),
            str(candidate.get("summary", "") or ""),
        )
        for item in existing:
            current = (
                str(item.get("source_entry_id", "") or ""),
                str(item.get("kind", "") or ""),
                str(item.get("target_file", "") or ""),
                str(item.get("section", "") or ""),
                str(item.get("summary", "") or ""),
            )
            if current == target:
                return True
        return False
