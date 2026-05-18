"""Approve/reject reflective proposals and write changes into canonical files."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict
from uuid import uuid4


def _utc_now() -> str:
    """Return a stable UTC timestamp."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


_PROFILE_SECTIONS = {
    "biographical",
    "emotional_landscape",
    "values",
    "self_narrative",
    "unspoken",
}

_MODEL_SECTIONS = {
    "inferred_profile",
    "progress_patterns",
    "relationship_memory",
    "motivations",
    "limitations",
    "relationship_dynamics",
}


class ProposalApplicationService:
    """Apply approved reflective proposals and persist the result."""

    def __init__(self, *, data_service: Any, tutor_config_service: Any, proposal_queue_service: Any):
        self.data_service = data_service
        self.tutor_config_service = tutor_config_service
        self.proposal_queue_service = proposal_queue_service

    def approve(self, user_id: str, proposal_id: str) -> Dict[str, Any]:
        """Approve one proposal, apply it immediately, and persist the outcome."""
        proposal = self.proposal_queue_service.get_proposal(user_id, proposal_id)
        if not proposal:
            return {"status": "error", "message": f"No proposal with id `{proposal_id}` was found."}
        if str(proposal.get("status", "") or "") != "pending":
            return {
                "status": "error",
                "message": f"Proposal `{proposal_id}` is already `{proposal.get('status', 'unknown')}`.",
            }

        kind = str(proposal.get("kind", "") or "")
        try:
            if kind == "trait_adjustment":
                message = self._apply_trait_adjustment(user_id, proposal)
            elif kind == "tutor_adaptation":
                message = self._apply_tutor_adaptation(user_id, proposal)
            elif kind == "learner_model_update":
                message = self._apply_learner_model_update(user_id, proposal)
            else:
                return {"status": "error", "message": f"Unsupported proposal kind `{kind}`."}
        except Exception as exc:
            return {"status": "error", "message": f"Could not apply proposal `{proposal_id}`: {exc}"}

        applied_at = _utc_now()
        self.proposal_queue_service.update_status(
            user_id,
            proposal_id,
            status="approved",
            extra={"applied_at": applied_at},
        )
        return {"status": "ok", "message": message}

    def reject(self, user_id: str, proposal_id: str) -> Dict[str, Any]:
        """Reject one proposal and persist the decision."""
        proposal = self.proposal_queue_service.get_proposal(user_id, proposal_id)
        if not proposal:
            return {"status": "error", "message": f"No proposal with id `{proposal_id}` was found."}
        if str(proposal.get("status", "") or "") != "pending":
            return {
                "status": "error",
                "message": f"Proposal `{proposal_id}` is already `{proposal.get('status', 'unknown')}`.",
            }

        self.proposal_queue_service.update_status(user_id, proposal_id, status="rejected")
        self._sync_candidate_status(user_id, proposal, status="rejected")
        return {"status": "ok", "message": f"Rejected proposal `{proposal_id}`."}

    def _apply_trait_adjustment(self, user_id: str, proposal: Dict[str, Any]) -> str:
        raw = dict(self.tutor_config_service.load_raw(user_id) or {})
        ocean = dict(raw.get("ocean", {}) or {})
        payload = dict(proposal.get("payload", {}) or {})
        trait = str(payload.get("trait", "") or "").strip()
        proposed_value = int(payload.get("proposed_value", 0) or 0)
        ocean[trait] = max(-10, min(10, proposed_value))
        raw["ocean"] = ocean
        raw["ocean_source"] = "explicit"
        self.tutor_config_service.save(user_id, raw)
        self._sync_candidate_status(user_id, proposal, status="approved")
        return f"Applied OCEAN change: {trait} is now {ocean[trait]}."

    def _apply_tutor_adaptation(self, user_id: str, proposal: Dict[str, Any]) -> str:
        self._sync_candidate_status(user_id, proposal, status="approved")
        return f"Approved tutor adaptation: {proposal.get('summary', 'adaptation')}."

    def _apply_learner_model_update(self, user_id: str, proposal: Dict[str, Any]) -> str:
        payload = dict(proposal.get("payload", {}) or {})
        target_file = str(proposal.get("target_file", "") or "")
        section = str(proposal.get("section", "") or "")
        summary = str(proposal.get("summary", "") or "").strip()
        rationale = str(proposal.get("rationale", "") or "").strip()

        entry = {
            "entry_id": uuid4().hex,
            "summary": summary,
            "section": section,
            "evidence": [rationale] if rationale else [],
            "confidence": 0.75,
            "source": "reflective_approval",
            "status": "active",
            "superseded_by": "",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "metadata": {
                "proposal_id": proposal.get("proposal_id", ""),
                "source_reflection": proposal.get("source", ""),
                "source_entry_id": proposal.get("source_entry_id", ""),
                "target_file": target_file,
            },
        }

        if target_file == "student_profile":
            if section not in _PROFILE_SECTIONS:
                raise ValueError(f"Unsupported student_profile section `{section}`")
            raw = dict(self.data_service.load_student_profile(user_id) or {})
            items = list(raw.get(section, []) or [])
            items.append(entry)
            raw[section] = items[-50:]
            raw["metadata"] = self._merged_metadata(raw.get("metadata", {}))
            self.data_service.save_student_profile(user_id, raw)
        elif target_file == "student_model":
            if section not in _MODEL_SECTIONS:
                raise ValueError(f"Unsupported student_model section `{section}`")
            raw = dict(self.data_service.load_student_model(user_id) or {})
            items = list(raw.get(section, []) or [])
            items.append(entry)
            raw[section] = items[-50:]
            raw["metadata"] = self._merged_metadata(raw.get("metadata", {}))
            self.data_service.save_student_model(user_id, raw)
        else:
            raise ValueError(f"Unsupported learner-model target `{target_file}`")

        return f"Applied learner-model update to {target_file}.{section}: {summary}"

    def _sync_candidate_status(self, user_id: str, proposal: Dict[str, Any], *, status: str) -> None:
        raw = dict(self.tutor_config_service.load_raw(user_id) or {})
        changed = False
        decided_at = _utc_now()

        if str(proposal.get("kind", "") or "") == "tutor_adaptation":
            section = str(proposal.get("section", "") or "")
            items = list(raw.get(section, []) or [])
            found = False
            for item in items:
                if (
                    str(item.get("source_entry_id", "") or "") == str(proposal.get("source_entry_id", "") or "")
                    and str(item.get("summary", "") or "") == str(proposal.get("summary", "") or "")
                ):
                    item["status"] = status
                    item["decided_at"] = decided_at
                    changed = True
                    found = True
                    break
            if not found:
                payload = dict(proposal.get("payload", {}) or {})
                items.append(
                    {
                        **payload,
                        "source": proposal.get("source", ""),
                        "source_entry_id": proposal.get("source_entry_id", ""),
                        "generated_at": proposal.get("created_at", ""),
                        "generated_date": proposal.get("generated_date", ""),
                        "status": status,
                        "decided_at": decided_at,
                    }
                )
                changed = True
            raw[section] = items

        if str(proposal.get("kind", "") or "") == "trait_adjustment":
            items = list(raw.get("proposed_trait_adjustments", []) or [])
            payload = dict(proposal.get("payload", {}) or {})
            found = False
            for item in items:
                if (
                    str(item.get("source_entry_id", "") or "") == str(proposal.get("source_entry_id", "") or "")
                    and str(item.get("trait", "") or "") == str(payload.get("trait", "") or "")
                    and int(item.get("proposed_value", 0) or 0) == int(payload.get("proposed_value", 0) or 0)
                ):
                    item["status"] = status
                    item["decided_at"] = decided_at
                    changed = True
                    found = True
                    break
            if not found:
                items.append(
                    {
                        **payload,
                        "source": proposal.get("source", ""),
                        "source_entry_id": proposal.get("source_entry_id", ""),
                        "generated_at": proposal.get("created_at", ""),
                        "generated_date": proposal.get("generated_date", ""),
                        "status": status,
                        "decided_at": decided_at,
                    }
                )
                changed = True
            raw["proposed_trait_adjustments"] = items

        if changed:
            self.tutor_config_service.save(user_id, raw)

    @staticmethod
    def _merged_metadata(raw_metadata: Dict[str, Any]) -> Dict[str, Any]:
        metadata = deepcopy(raw_metadata or {})
        metadata["last_updated"] = _utc_now()
        return metadata
