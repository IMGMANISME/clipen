"""Transactional storage and publish semantics for media inventories."""

from __future__ import annotations

import hashlib
import json
import sqlite3

from clipen.places import read_id
from clipen.projects import mounts
from clipen.projects.models import (
    DirectoryRole,
    ProjectError,
    validate_project_id,
    validate_request_id,
    validate_revision,
)
from clipen.projects.storage import ProjectRepository, command_digest, utc_now

from .models import (
    AssetCandidate,
    AssetKind,
    InventoryCounts,
    InventoryItem,
    InventoryPage,
    InventoryRoot,
    InventoryRun,
    InventoryState,
    ItemStatus,
    MediaStream,
    ProbeStatus,
    make_run_id,
    validate_run_id,
)

_TERMINAL_STATES = frozenset(
    {
        InventoryState.SUCCEEDED,
        InventoryState.FAILED,
        InventoryState.CANCELLED,
        InventoryState.INTERRUPTED,
    }
)
_TRANSITIONS = {
    InventoryState.QUEUED: {
        InventoryState.RUNNING,
        InventoryState.CANCELLED,
        InventoryState.INTERRUPTED,
    },
    InventoryState.RUNNING: {
        InventoryState.CANCELLING,
        InventoryState.SUCCEEDED,
        InventoryState.FAILED,
        InventoryState.CANCELLED,
        InventoryState.INTERRUPTED,
    },
    InventoryState.CANCELLING: {
        InventoryState.CANCELLED,
        InventoryState.FAILED,
        InventoryState.INTERRUPTED,
    },
}


class InventoryRepository:
    def __init__(self, projects: ProjectRepository) -> None:
        self.projects = projects

    def create_run(
        self,
        project_id: str,
        request_id: object,
        expected_revision: object,
    ) -> InventoryRun:
        run, _ = self.create_run_with_status(project_id, request_id, expected_revision)
        return run

    def create_run_with_status(
        self,
        project_id: str,
        request_id: object,
        expected_revision: object,
    ) -> tuple[InventoryRun, bool]:
        """Create a queued run and report whether this call created it.

        The boolean prevents a replayed request from accidentally scheduling an old
        queued run in a new controller process.
        """
        validate_project_id(project_id)
        normalized_request = validate_request_id(request_id)
        revision = validate_revision(expected_revision)
        request_hash = command_digest({"expected_revision": revision})
        run_id = make_run_id(project_id, normalized_request)
        # Added footage lives in the project's own folder; point at it where the project is now.
        if (self.projects.root / project_id / self.projects.ADDED_FOOTAGE).is_dir():
            self.projects.added_footage_folder(project_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                receipt = connection.execute(
                    "SELECT command_type, request_hash, run_id FROM inventory_command_receipts WHERE request_id = ?",
                    (normalized_request,),
                ).fetchone()
                if receipt is not None:
                    if receipt["command_type"] != "start_inventory" or receipt["request_hash"] != request_hash:
                        raise ProjectError(
                            "request_reused",
                            "這次操作的識別資訊已用於不同內容。",
                            status_code=409,
                        )
                    replay = self._read_run(connection, receipt["run_id"])
                    connection.rollback()
                    return replay, False

                project = connection.execute(
                    "SELECT revision FROM project WHERE project_id = ?", (project_id,)
                ).fetchone()
                if project is None:
                    raise ProjectError("project_not_found", "找不到這個作品。", status_code=404)
                if project["revision"] != revision:
                    raise ProjectError(
                        "revision_conflict",
                        "作品已在其他分頁更新，請重新載入最新內容。",
                        status_code=409,
                    )
                roots = self._roots(connection)
                if DirectoryRole.SOURCE not in {root.role for root in roots}:
                    raise ProjectError(
                        "source_required",
                        "請先選擇毛片資料夾。",
                        status_code=409,
                    )
                incomplete = connection.execute(
                    "SELECT run_id FROM inventory_runs WHERE state IN ('queued', 'running', 'cancelling')"
                ).fetchall()
                for row in incomplete:
                    going = self._read_run(connection, row["run_id"])
                    if self._which(going.roots) == self._which(roots) and going.state is not InventoryState.CANCELLING:
                        # What is asked for is being done already.
                        connection.rollback()
                        return going, False
                    self._leave(connection, row["run_id"])
                roots_json = json.dumps(
                    [root.to_storage() for root in roots],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                fingerprint = hashlib.sha256(
                    json.dumps(
                        {
                            "project_revision": revision,
                            "roots": json.loads(roots_json),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()
                now = utc_now()
                connection.execute(
                    "INSERT INTO inventory_runs "
                    "(run_id, project_id, request_id, project_revision, input_fingerprint, "
                    "roots_json, state, phase, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'queued', 'preparing', ?)",
                    (
                        run_id,
                        project_id,
                        normalized_request,
                        revision,
                        fingerprint,
                        roots_json,
                        now,
                    ),
                )
                connection.execute(
                    "INSERT INTO inventory_command_receipts "
                    "(request_id, command_type, request_hash, run_id, created_at) "
                    "VALUES (?, 'start_inventory', ?, ?, ?)",
                    (normalized_request, request_hash, run_id, now),
                )
                created = self._read_run(connection, run_id)
                connection.commit()
                return created, True
            except ProjectError:
                connection.rollback()
                raise
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
                connection.rollback()
                raise ProjectError("storage_corrupt", "Clipen 無法讀取素材檢查紀錄。", status_code=500) from error
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法建立素材檢查。", status_code=500) from error

    def get_run(self, project_id: str, run_id: object) -> InventoryRun:
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        with self.projects.connect(project_id) as connection:
            run = self._read_run(connection, normalized_run)
        if run.project_id != project_id:
            raise ProjectError("inventory_not_found", "找不到這次素材檢查。", status_code=404)
        return run

    def current_run(self, project_id: str) -> InventoryRun | None:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as connection:
            row = connection.execute("SELECT run_id FROM current_inventory WHERE slot = 1").fetchone()
            return None if row is None else self._read_run(connection, row["run_id"])

    def latest_run(self, project_id: str) -> InventoryRun | None:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as connection:
            row = connection.execute("SELECT run_id FROM inventory_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            return None if row is None else self._read_run(connection, row["run_id"])

    def latest_here(self, project_id: str) -> InventoryRun | None:
        """The last check of the footage folder the project has now. What became of a check of another one is nothing to tell."""
        run = self.latest_run(project_id)
        if run is None:
            return None
        with self.projects.connect(project_id) as connection:
            now = [root for root in self._roots(connection) if root.role is DirectoryRole.SOURCE]
        return run if self._which(now) == self._which(root for root in run.roots if root.role is DirectoryRole.SOURCE) else None

    def list_items(
        self,
        project_id: str,
        run_id: object,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> InventoryPage:
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        if (
            isinstance(offset, bool)
            or not isinstance(offset, int)
            or offset < 0
            or isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 200
        ):
            raise ProjectError("pagination_invalid", "素材清單頁碼無效。", status_code=422)
        with self.projects.connect(project_id) as connection:
            run = self._read_run(connection, normalized_run)
            if run.project_id != project_id:
                raise ProjectError("inventory_not_found", "找不到這次素材檢查。", status_code=404)
            total = connection.execute(
                "SELECT COUNT(*) FROM inventory_items WHERE run_id = ?",
                (normalized_run,),
            ).fetchone()[0]
            counts = {"video": 0, "audio": 0, "image": 0, "unknown": 0, "ignored": 0, "hidden": 0}
            for row in connection.execute(
                "SELECT kind, status, (substr(display_name, 1, 2) = '._' OR display_name = '.DS_Store') AS hidden, "
                "COUNT(*) AS n FROM inventory_items WHERE run_id = ? GROUP BY kind, status, hidden",
                (normalized_run,),
            ):
                if row["status"] != ItemStatus.IGNORED.value:
                    key = row["kind"] if row["kind"] in counts else "unknown"
                elif row["hidden"]:
                    key = "hidden"
                else:
                    key = "ignored"
                counts[key] += row["n"]
            rows = connection.execute(
                "SELECT i.asset_id, a.role, a.relative_path, i.display_name, i.kind, "
                "i.status, i.issue_code, v.version_id, v.size_bytes, v.probe_status, "
                "v.probe_json FROM inventory_items i "
                "JOIN assets a ON a.asset_id = i.asset_id "
                "LEFT JOIN asset_versions v ON v.version_id = i.version_id "
                "WHERE i.run_id = ? "
                "ORDER BY CASE i.status WHEN 'needs_attention' THEN ? "
                "WHEN 'usable' THEN 1 ELSE 2 END, i.display_name COLLATE NOCASE, i.asset_id "
                "LIMIT ? OFFSET ?",
                # What needs a look stands first once the check is over; till then nothing moves that is already on the page.
                (normalized_run, 0 if run.completed_at else 1, limit, offset),
            ).fetchall()
            version_ids = [row["version_id"] for row in rows if row["version_id"]]
            streams_by_version: dict[str, list[MediaStream]] = {}
            if version_ids:
                placeholders = ",".join("?" for _ in version_ids)
                stream_rows = connection.execute(
                    "SELECT version_id, stream_index, kind, codec, details_json "
                    f"FROM media_streams WHERE version_id IN ({placeholders}) "
                    "ORDER BY version_id, stream_index",
                    version_ids,
                ).fetchall()
                for stream_row in stream_rows:
                    try:
                        details = json.loads(stream_row["details_json"])
                        stream = MediaStream(
                            stream_row["stream_index"],
                            stream_row["kind"],
                            stream_row["codec"],
                            details,
                        )
                    except (json.JSONDecodeError, TypeError, ValueError) as error:
                        raise ProjectError(
                            "storage_corrupt",
                            "Clipen 無法讀取素材清單。",
                            status_code=500,
                        ) from error
                    streams_by_version.setdefault(stream_row["version_id"], []).append(stream)
            try:
                items = tuple(
                    InventoryItem(
                        row["asset_id"],
                        DirectoryRole(row["role"]),
                        row["relative_path"],
                        row["display_name"],
                        AssetKind(row["kind"]),
                        ItemStatus(row["status"]),
                        row["issue_code"],
                        row["size_bytes"],
                        None if row["probe_status"] is None else ProbeStatus(row["probe_status"]),
                        None if row["probe_json"] is None else json.loads(row["probe_json"]),
                        tuple(streams_by_version.get(row["version_id"], ())),
                        row["version_id"],
                    )
                    for row in rows
                )
                return InventoryPage(items, total, offset, limit, counts)
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                raise ProjectError("storage_corrupt", "Clipen 無法讀取素材清單。", status_code=500) from error

    @staticmethod
    def _leave(connection: sqlite3.Connection, run_id: str) -> None:
        """Over at once, whatever its worker is still reading: nothing it finds from here on is taken (stage_items, publish)."""
        now = utc_now()
        connection.execute(
            "UPDATE inventory_runs SET state = 'cancelled', phase = 'cancelled', error_code = NULL, "
            "started_at = COALESCE(started_at, ?), completed_at = ? WHERE run_id = ?",
            (now, now, run_id),
        )

    def leave_others(self, project_id: str) -> tuple[str, ...]:
        """Ends every check of footage the project no longer has, and tells which: the person chose another folder, or none."""
        validate_project_id(project_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                roots = self._roots(connection)
                rows = connection.execute("SELECT run_id FROM inventory_runs WHERE state IN ('queued', 'running', 'cancelling')").fetchall()
                left = tuple(row["run_id"] for row in rows if self._which(self._read_run(connection, row["run_id"]).roots) != self._which(roots))
                for run_id in left:
                    self._leave(connection, run_id)
                connection.commit()
                return left
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法取消素材檢查。", status_code=500) from error

    def incomplete(self, project_id: str) -> set[str]:
        with self.projects.connect(project_id) as connection:
            return {row["run_id"] for row in connection.execute("SELECT run_id FROM inventory_runs WHERE state IN ('queued', 'running', 'cancelling')")}

    @staticmethod
    def _roots(connection: sqlite3.Connection) -> tuple[InventoryRoot, ...]:
        """The folders of footage the project has now."""
        rows = connection.execute(
            "SELECT role, canonical_path, device, inode, saved_at FROM project_directories WHERE role IN ('source', 'added') ORDER BY role"
        ).fetchall()
        return tuple(
            InventoryRoot(
                DirectoryRole(row["role"]),
                mounts.now(connection, row["role"], row["canonical_path"], read_id(row["inode"])),
                read_id(row["device"]),
                read_id(row["inode"]),
                row["saved_at"],
            )
            for row in rows
        )

    @staticmethod
    def _which(roots) -> list:
        """What the folders are told by, wherever their disks stand now."""
        return [(root.role, root.inode, root.saved_at) for root in roots]

    def request_cancel(self, project_id: str, run_id: object) -> InventoryRun:
        """Idempotently request cancellation without reviving terminal work."""
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                current = self._read_run(connection, normalized_run)
                if current.project_id != project_id:
                    raise ProjectError("inventory_not_found", "找不到這次素材檢查。", status_code=404)
                if current.state in _TERMINAL_STATES or current.state is InventoryState.CANCELLING:
                    connection.rollback()
                    return current
                now = utc_now()
                if current.state is InventoryState.QUEUED:
                    connection.execute(
                        "UPDATE inventory_runs SET state = 'cancelled', phase = 'cancelled', "
                        "error_code = NULL, started_at = ?, completed_at = ? WHERE run_id = ?",
                        (now, now, normalized_run),
                    )
                else:
                    connection.execute(
                        "UPDATE inventory_runs SET state = 'cancelling', phase = 'cancelling' WHERE run_id = ?",
                        (normalized_run,),
                    )
                updated = self._read_run(connection, normalized_run)
                connection.commit()
                return updated
            except ProjectError:
                connection.rollback()
                raise
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法取消素材檢查。", status_code=500) from error

    def transition(
        self,
        project_id: str,
        run_id: object,
        target: InventoryState,
        *,
        phase: str,
        error_code: str | None = None,
    ) -> InventoryRun:
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        if not phase or len(phase) > 40 or not phase.replace("_", "a").isalnum():
            raise ValueError("inventory phase is invalid")
        if target is InventoryState.SUCCEEDED:
            raise ValueError("use publish() to complete a successful inventory")
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                current = self._read_run(connection, normalized_run)
                if current.project_id != project_id:
                    raise ProjectError("inventory_not_found", "找不到這次素材檢查。", status_code=404)
                if target not in _TRANSITIONS.get(current.state, set()):
                    raise ProjectError(
                        "inventory_state_conflict",
                        "這次素材檢查的狀態已經改變。",
                        status_code=409,
                    )
                now = utc_now()
                started = current.started_at or now
                completed = now if target in _TERMINAL_STATES else None
                connection.execute(
                    "UPDATE inventory_runs SET state = ?, phase = ?, error_code = ?, "
                    "started_at = ?, completed_at = ? WHERE run_id = ?",
                    (target.value, phase, error_code, started, completed, normalized_run),
                )
                updated = self._read_run(connection, normalized_run)
                connection.commit()
                return updated
            except ProjectError:
                connection.rollback()
                raise
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法更新素材檢查。", status_code=500) from error

    def publish(self, project_id: str, run_id: object) -> InventoryRun:
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                current = self._read_run(connection, normalized_run)
                if current.project_id != project_id or current.state is not InventoryState.RUNNING:
                    raise ProjectError(
                        "inventory_state_conflict",
                        "這次素材檢查目前不能完成。",
                        status_code=409,
                    )
                current_roots = self._roots(connection)
                if self._which(current_roots) != self._which(current.roots):
                    raise ProjectError(
                        "inventory_input_changed",
                        "素材位置已更新，請重新檢查素材。",
                        status_code=409,
                    )
                counts = connection.execute(
                    "SELECT COUNT(*) AS discovered, "
                    "SUM(CASE WHEN v.probe_status IS NOT NULL "
                    "              AND v.probe_status != 'pending' THEN 1 ELSE 0 END) AS probed, "
                    "SUM(CASE WHEN i.status = 'usable' THEN 1 ELSE 0 END) AS usable, "
                    "SUM(CASE WHEN i.status = 'needs_attention' THEN 1 ELSE 0 END) AS issues, "
                    "SUM(CASE WHEN i.status = 'ignored' THEN 1 ELSE 0 END) AS ignored "
                    "FROM inventory_items i LEFT JOIN asset_versions v "
                    "ON v.version_id = i.version_id WHERE i.run_id = ?",
                    (normalized_run,),
                ).fetchone()
                observed = InventoryCounts(
                    counts["discovered"],
                    counts["probed"] or 0,
                    counts["usable"] or 0,
                    counts["issues"] or 0,
                    counts["ignored"] or 0,
                )
                if observed != current.counts:
                    raise ProjectError(
                        "inventory_incomplete",
                        "素材檢查結果尚未整理完成。",
                        status_code=409,
                    )
                now = utc_now()
                connection.execute(
                    "UPDATE inventory_runs SET state = 'succeeded', phase = 'completed', "
                    "error_code = NULL, completed_at = ? WHERE run_id = ?",
                    (now, normalized_run),
                )
                connection.execute(
                    "INSERT INTO current_inventory (slot, run_id) VALUES (1, ?) "
                    "ON CONFLICT(slot) DO UPDATE SET run_id = excluded.run_id",
                    (normalized_run,),
                )
                published = self._read_run(connection, normalized_run)
                connection.commit()
                return published
            except ProjectError:
                connection.rollback()
                raise
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法發布素材檢查結果。", status_code=500) from error

    def stage_items(
        self,
        project_id: str,
        run_id: object,
        candidates: tuple[AssetCandidate, ...],
    ) -> InventoryRun:
        validate_project_id(project_id)
        normalized_run = validate_run_id(run_id)
        if not candidates or len(candidates) > 100:
            raise ValueError("inventory stage batch must contain 1 to 100 items")
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                run = self._read_run(connection, normalized_run)
                if run.project_id != project_id or run.state is not InventoryState.RUNNING:
                    raise ProjectError(
                        "inventory_state_conflict",
                        "這次素材檢查目前不能保存結果。",
                        status_code=409,
                    )
                now = utc_now()
                probed_increment = 0
                usable_increment = 0
                issue_increment = 0
                ignored_increment = 0
                for candidate in candidates:
                    self._insert_candidate(
                        connection,
                        project_id,
                        normalized_run,
                        candidate,
                        now,
                    )
                    probed_increment += int(
                        candidate.probe_status is not None and candidate.probe_status.value != "pending"
                    )
                    usable_increment += int(candidate.status is ItemStatus.USABLE)
                    issue_increment += int(candidate.status is ItemStatus.NEEDS_ATTENTION)
                    ignored_increment += int(candidate.status is ItemStatus.IGNORED)
                connection.execute(
                    "UPDATE inventory_runs SET discovered_count = discovered_count + ?, "
                    "probed_count = probed_count + ?, usable_count = usable_count + ?, "
                    "issue_count = issue_count + ?, ignored_count = ignored_count + ? "
                    "WHERE run_id = ?",
                    (
                        len(candidates),
                        probed_increment,
                        usable_increment,
                        issue_increment,
                        ignored_increment,
                        normalized_run,
                    ),
                )
                updated = self._read_run(connection, normalized_run)
                connection.commit()
                return updated
            except ProjectError:
                connection.rollback()
                raise
            except (TypeError, ValueError) as error:
                connection.rollback()
                raise ProjectError(
                    "inventory_item_invalid", "Clipen 無法保存這個素材項目。", status_code=500
                ) from error
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法保存素材檢查結果。", status_code=500) from error

    @staticmethod
    def _insert_candidate(
        connection: sqlite3.Connection,
        project_id: str,
        run_id: str,
        candidate: AssetCandidate,
        now: str,
    ) -> None:
        asset_id = candidate.asset_id(project_id)
        version_id = candidate.version_id(project_id)
        existing = connection.execute(
            "SELECT 1 FROM inventory_items WHERE run_id = ? AND asset_id = ?",
            (run_id, asset_id),
        ).fetchone()
        if existing is not None:
            raise ProjectError(
                "inventory_item_conflict",
                "素材檢查出現重複項目。",
                status_code=409,
            )
        connection.execute(
            "INSERT INTO assets (asset_id, project_id, role, relative_path, first_seen_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(asset_id) DO NOTHING",
            (asset_id, project_id, candidate.role.value, candidate.relative_path, now),
        )
        if version_id is not None:
            probe_json = (
                None
                if candidate.probe is None
                else json.dumps(
                    candidate.probe,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            )
            connection.execute(
                "INSERT INTO asset_versions "
                "(version_id, asset_id, size_bytes, mtime_ns, fingerprint, "
                "probe_status, probe_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                # A file an earlier Clipen could not read, and this one can.
                "ON CONFLICT(version_id) DO UPDATE SET probe_status=excluded.probe_status, probe_json=excluded.probe_json "
                "WHERE asset_versions.probe_status<>'ready' AND excluded.probe_status='ready'",
                (
                    version_id,
                    asset_id,
                    candidate.size_bytes,
                    candidate.mtime_ns,
                    candidate.fingerprint,
                    candidate.probe_status.value,
                    probe_json,
                    now,
                ),
            )
            for stream in candidate.streams:
                connection.execute(
                    "INSERT INTO media_streams "
                    "(version_id, stream_index, kind, codec, details_json) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                    (
                        version_id,
                        stream.stream_index,
                        stream.kind,
                        stream.codec,
                        json.dumps(
                            stream.details,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                    ),
                )
                if candidate.kind is AssetKind.IMAGE:
                    # An earlier Clipen had the size of a photo as it lies in its file, or of one tile of it.
                    connection.execute(
                        "UPDATE media_streams SET codec=?, details_json=? WHERE version_id=? AND stream_index=? AND details_json<>?",
                        (
                            stream.codec,
                            (told := json.dumps(stream.details, sort_keys=True, separators=(",", ":"))),
                            version_id,
                            stream.stream_index,
                            told,
                        ),
                    )
                # Enrich legacy probe rows with newly understood disposition flags.
                # Do not replace the immutable source version or its time mapping.
                flags = {
                    key: stream.details[key] for key in ("attached_pic", "timed_thumbnails") if key in stream.details
                }
                if flags:
                    existing_details = connection.execute(
                        "SELECT details_json FROM media_streams WHERE version_id=? AND stream_index=?",
                        (version_id, stream.stream_index),
                    ).fetchone()[0]
                    details = json.loads(existing_details)
                    if any(details.get(key) != value for key, value in flags.items()):
                        details.update(flags)
                        connection.execute(
                            "UPDATE media_streams SET details_json=? WHERE version_id=? AND stream_index=?",
                            (
                                json.dumps(details, sort_keys=True, separators=(",", ":")),
                                version_id,
                                stream.stream_index,
                            ),
                        )
        connection.execute(
            "INSERT INTO inventory_items "
            "(run_id, asset_id, version_id, display_name, kind, status, issue_code) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                asset_id,
                version_id,
                candidate.display_name,
                candidate.kind.value,
                candidate.status.value,
                candidate.issue_code,
            ),
        )

    def interrupt_incomplete(self, project_id: str) -> int:
        validate_project_id(project_id)
        with self.projects.connect(project_id) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                now = utc_now()
                cursor = connection.execute(
                    "UPDATE inventory_runs SET state = 'interrupted', phase = 'interrupted', "
                    "error_code = 'controller_restarted', "
                    "started_at = COALESCE(started_at, ?), completed_at = ? "
                    "WHERE state IN ('queued', 'running', 'cancelling')",
                    (now, now),
                )
                connection.commit()
                return cursor.rowcount
            except sqlite3.Error as error:
                connection.rollback()
                raise ProjectError("storage_failed", "Clipen 無法恢復素材檢查。", status_code=500) from error

    @staticmethod
    def _read_run(connection: sqlite3.Connection, run_id: str) -> InventoryRun:
        row = connection.execute(
            "SELECT run_id, project_id, project_revision, input_fingerprint, roots_json, "
            "state, phase, discovered_count, probed_count, usable_count, issue_count, "
            "ignored_count, error_code, created_at, started_at, completed_at "
            "FROM inventory_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ProjectError("inventory_not_found", "找不到這次素材檢查。", status_code=404)
        try:
            roots_value = json.loads(row["roots_json"])
            if not isinstance(roots_value, list):
                raise ValueError("inventory roots must be a list")
            return InventoryRun(
                run_id=row["run_id"],
                project_id=row["project_id"],
                project_revision=row["project_revision"],
                input_fingerprint=row["input_fingerprint"],
                roots=tuple(InventoryRoot.from_storage(value) for value in roots_value),
                state=InventoryState(row["state"]),
                phase=row["phase"],
                counts=InventoryCounts(
                    row["discovered_count"],
                    row["probed_count"],
                    row["usable_count"],
                    row["issue_count"],
                    row["ignored_count"],
                ),
                error_code=row["error_code"],
                created_at=row["created_at"],
                started_at=row["started_at"],
                completed_at=row["completed_at"],
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise ProjectError("storage_corrupt", "Clipen 無法讀取素材檢查紀錄。", status_code=500) from error
