"""What the analysis of earlier versions left in a project. Nothing is analysed ahead of a film any more; the tables stay
as they are, and one that was under way when Clipen closed is marked as ended."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping

from clipen.projects import ProjectError, ProjectRepository
from clipen.projects.storage import utc_now, validate_project_id


class PreparationRepository:
    def __init__(self, projects: ProjectRepository) -> None:
        self.projects = projects

    def interrupt_incomplete(self, project_id: str) -> int:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                rows = connection.execute(
                    "SELECT run_id, operation_id, started_at FROM preparation_runs "
                    "WHERE state IN ('queued', 'running', 'cancelling')"
                ).fetchall()
                now = utc_now()
                for row in rows:
                    connection.execute(
                        "UPDATE preparation_runs SET state = 'interrupted', "
                        "phase = 'interrupted', error_code = 'controller_restarted', "
                        "started_at = ?, completed_at = ? WHERE run_id = ?",
                        (row["started_at"] or now, now, row["run_id"]),
                    )
                    self._append_event(
                        connection,
                        project_id,
                        row["operation_id"],
                        "interrupted",
                        {"phase": "interrupted", "error_code": "controller_restarted"},
                        now,
                    )
                connection.commit()
                return len(rows)
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法恢復素材分析狀態。", status_code=500) from error

    @staticmethod
    def _append_event(
        connection: sqlite3.Connection,
        project_id: str,
        operation_id: str,
        event_type: str,
        payload: Mapping[str, object],
        created_at: str,
    ) -> None:
        seed = json.dumps(
            {
                "operation": operation_id,
                "type": event_type,
                "payload": payload,
                "created_at": created_at,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        event_id = "evt_" + hashlib.sha256(seed).hexdigest()[:32]
        connection.execute(
            "INSERT INTO operation_events "
            "(event_id, project_id, operation_id, event_type, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event_id,
                project_id,
                operation_id,
                event_type,
                json.dumps(payload, sort_keys=True, separators=(",", ":")),
                created_at,
            ),
        )
