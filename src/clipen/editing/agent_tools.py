"""What a person's hand does to a film that lies in pieces on the timeline (workbench.py), and what Clipen makes of one."""

from __future__ import annotations

from typing import Mapping

from clipen import usage_data
from clipen.projects import ProjectError
from clipen.projects.models import validate_project_id
from clipen.projects.storage import utc_now

from .agent_models import ToolResult
from .agent_repository import EditAgentRepository
from .evidence_jobs import EvidenceTools
from .painting_tools import PaintingTools
from .post_tools import PostTools
from .production_tools import ProductionTools
from .skill_tools import SkillTools
from .tool_receipts import begin_receipt, finish_receipt

# What of it is counted as what (film_elements.KINDS), for usage data.
_BY_HAND = {
    "restore_revision": "restore", "edit_component": "words", "edit_component_look": "type", "edit_caption": "caption", "add_captions": "caption",
}  # fmt: skip


class EditAgentTools(SkillTools, EvidenceTools, ProductionTools, PaintingTools, PostTools):
    """One film of one project. Nothing here is offered to an AI: its tools are those of its own film (onefilm/table.py)."""

    def __init__(self, repository: EditAgentRepository, project_id: str, run_id: str) -> None:
        validate_project_id(project_id)
        self.repository = repository
        self.project_id = project_id
        self.run_id = run_id
        from clipen.media import MediaPreviewRepository
        from clipen.painting import lettering

        lettering.remember(MediaPreviewRepository(repository.projects))

    def call(self, name: str, arguments: object) -> ToolResult:
        """One change by hand, once: sent again it answers with what it did, and of an earlier version it does nothing."""
        change = {
            "restore_revision": self._restore_revision,
            "edit_component": self._edit_component,
            "edit_component_look": self._edit_component_look,
            "remove_program_component": self._remove_component,
            "edit_caption": self._edit_caption,
            "remove_caption": self._remove_caption,
            "add_captions": self._add_captions,
            "slip_clip": self._slip_clip,
            "join_shots": self._join_shots,
        }.get(name)
        if change is None:
            raise ProjectError("tool_not_allowed", "這個工具未獲 Clipen 授權。", status_code=404)
        if not isinstance(arguments, Mapping):
            raise ProjectError("agent_input_invalid", "工具參數必須是物件。", status_code=422)
        arguments = dict(arguments)
        self._expected_revision_id = arguments.pop("expected_revision_id", None)
        mutation_id = arguments.pop("mutation_id", None)
        if self._expected_revision_id is None or mutation_id is None:
            raise ProjectError(
                "mutation_guard_required", "修改前請提供目前 expected_revision_id 與本次 mutation_id。", status_code=422
            )
        replay = begin_receipt(self, name, arguments, self._expected_revision_id, mutation_id)
        if replay is not None:
            return replay
        try:
            result = change(arguments)
        except Exception as error:
            finish_receipt(self, mutation_id, error=error)
            self._note(
                "tool_failed",
                {
                    "tool": name,
                    "arguments": arguments,
                    "error_code": getattr(error, "code", "tool_failed"),
                    "message": str(getattr(error, "message", "") or error)[:400],
                },
            )
            raise
        finish_receipt(self, mutation_id, result=result)
        self._note("tool_completed", {"tool": name, "arguments": arguments, "authority": "user"})
        if name in _BY_HAND:
            usage_data.by_hand(self.run_id, {_BY_HAND[name]: 1})
        return result

    def _note(self, kind: str, payload: dict) -> None:
        with self.repository.projects.connect(self.project_id) as db:
            self.repository._append_event(db, self.run_id, kind, payload, utc_now())

    @staticmethod
    def _require_keys(
        arguments: Mapping[str, object],
        required: set[str],
        *,
        optional: set[str] | None = None,
    ) -> None:
        allowed = required | (optional or set())
        if not required.issubset(arguments) or set(arguments) - allowed:
            raise ProjectError("agent_input_invalid", "工具參數欄位不完整或包含未知欄位。", status_code=422)
