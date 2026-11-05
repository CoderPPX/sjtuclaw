from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Iterable, Iterator

from agent.conversations.Conversation import ConversationRecord, ConversationType
from agent.conversations.HistoryCodec import (
    historyFromJson,
    historyToJson,
)
from agent.conversations.LegacyMigration import legacyMessagesToHistory, nativeCursor, upgradeStoredHistory


class ConversationRepositoryError(RuntimeError):
    pass


class ConversationNotFoundError(ConversationRepositoryError):
    pass


class ConversationConflictError(ConversationRepositoryError):
    pass


class ConversationRepository:
    """Short-transaction SQLite repository for Session and Chat records."""

    SCHEMA_VERSION = "3"

    def __init__(self, path: Path | str = Path("data/sjtuclaw.db")) -> None:
        self._path = Path(path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self._path), timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=5000")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    async def initialize(self) -> None:
        await asyncio.to_thread(self._initializeSync)

    def initializeSync(self) -> None:
        self._initializeSync()

    def _initializeSync(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversations (
                    owner_type TEXT NOT NULL CHECK (owner_type IN ('session', 'chat')),
                    owner_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    workspace_path TEXT,
                    approval_mode TEXT NOT NULL,
                    model_selection_json TEXT,
                    history_json TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    compacted_up_to INTEGER NOT NULL DEFAULT 0,
                    presented_attachment_ids_json TEXT NOT NULL,
                    skill_usage_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (owner_type, owner_id),
                    CHECK (
                        (owner_type = 'session' AND workspace_path IS NOT NULL) OR
                        (owner_type = 'chat' AND workspace_path IS NULL)
                    )
                );
                CREATE TABLE IF NOT EXISTS conversation_tombstones (
                    owner_type TEXT NOT NULL CHECK (owner_type IN ('session', 'chat')),
                    owner_id TEXT NOT NULL,
                    deleted_at TEXT NOT NULL,
                    PRIMARY KEY (owner_type, owner_id)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    owner_type TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    usage_json TEXT,
                    error TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    FOREIGN KEY (owner_type, owner_id)
                      REFERENCES conversations(owner_type, owner_id)
                      ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS interactions (
                    interaction_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('approval', 'ask_user')),
                    status TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    resolution_json TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT,
                    FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS runs_owner_idx
                  ON runs(owner_type, owner_id, started_at);
                CREATE INDEX IF NOT EXISTS interactions_run_idx
                  ON interactions(run_id, status);
                """
            )


            connection.execute("BEGIN IMMEDIATE")
            version = connection.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
            if version is not None and version["value"] not in {"1", "2", self.SCHEMA_VERSION}:
                raise ConversationRepositoryError(f"Unsupported database schema: {version['value']}")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(conversations)")}
            if "history_revision" not in columns:
                connection.execute("ALTER TABLE conversations ADD COLUMN history_revision INTEGER NOT NULL DEFAULT 0")
            if version is not None and version["value"] == "1":
                for row in connection.execute("SELECT owner_type, owner_id, history_json, compacted_up_to FROM conversations").fetchall():
                    history, cursor = upgradeStoredHistory(historyFromJson(row["history_json"]), row["compacted_up_to"])
                    connection.execute("UPDATE conversations SET history_json=?, compacted_up_to=? WHERE owner_type=? AND owner_id=?",
                        (historyToJson(history), cursor, row["owner_type"], row["owner_id"]))
            connection.execute("INSERT INTO schema_meta(key,value) VALUES ('version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (self.SCHEMA_VERSION,))

    async def create(self, record: ConversationRecord) -> ConversationRecord:
        await asyncio.to_thread(self._createSync, record)
        return record

    def createSync(self, record: ConversationRecord) -> ConversationRecord:
        self._createSync(record)
        return record

    def _createSync(self, record: ConversationRecord) -> None:
        with self._connect() as connection:
            try:
                connection.execute(
                    "DELETE FROM conversation_tombstones WHERE owner_type=? AND owner_id=?",
                    (record.owner_type, record.owner_id),
                )
                connection.execute(
                    """
                    INSERT INTO conversations(
                      owner_type, owner_id, title, workspace_path,
                      approval_mode, model_selection_json, history_json,
                      summary, compacted_up_to, presented_attachment_ids_json,
                      skill_usage_json, created_at, updated_at, version, history_revision
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    self._parameters(record),
                )
            except sqlite3.IntegrityError as error:
                raise ConversationConflictError(
                    f"Conversation already exists or violates schema: {error}"
                ) from error

    async def get(
        self, owner_type: ConversationType, owner_id: str
    ) -> ConversationRecord | None:
        return await asyncio.to_thread(self._getSync, owner_type, owner_id)

    def getSync(
        self, owner_type: ConversationType, owner_id: str
    ) -> ConversationRecord | None:
        return self._getSync(owner_type, owner_id)

    def _getSync(
        self, owner_type: ConversationType, owner_id: str
    ) -> ConversationRecord | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM conversations WHERE owner_type=? AND owner_id=?",
                (owner_type, owner_id),
            ).fetchone()
        return self._recordFromRow(row) if row is not None else None

    async def list(
        self, owner_type: ConversationType | None = None
    ) -> list[ConversationRecord]:
        return await asyncio.to_thread(self._listSync, owner_type)

    def listSync(
        self, owner_type: ConversationType | None = None
    ) -> list[ConversationRecord]:
        return self._listSync(owner_type)

    def _listSync(
        self, owner_type: ConversationType | None
    ) -> list[ConversationRecord]:
        with self._connect() as connection:
            if owner_type is None:
                rows = connection.execute(
                    "SELECT * FROM conversations ORDER BY created_at"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM conversations WHERE owner_type=? ORDER BY created_at",
                    (owner_type,),
                ).fetchall()
        return [self._recordFromRow(row) for row in rows]

    async def update(
        self,
        record: ConversationRecord,
        expected_version: int,
    ) -> ConversationRecord:
        next_record = record.model_copy(
            update={
                "version": expected_version + 1,
                "updated_at": datetime.now(timezone.utc),
            },
            deep=True,
        )
        await asyncio.to_thread(self._updateSync, next_record, expected_version)
        return next_record

    def updateSync(
        self,
        record: ConversationRecord,
        expected_version: int,
    ) -> ConversationRecord:
        next_record = record.model_copy(
            update={
                "version": expected_version + 1,
                "updated_at": datetime.now(timezone.utc),
            },
            deep=True,
        )
        self._updateSync(next_record, expected_version)
        return next_record

    def _updateSync(
        self, record: ConversationRecord, expected_version: int
    ) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute("SELECT * FROM conversations WHERE owner_type=? AND owner_id=?",
                                          (record.owner_type, record.owner_id)).fetchone()
            values = (historyToJson(record.history), record.summary, record.compacted_up_to,
                      json.dumps(record.presented_attachment_ids, ensure_ascii=False),
                      json.dumps(record.skill_usage, ensure_ascii=False))
            changed = previous is not None and values != tuple(previous[key] for key in (
                "history_json", "summary", "compacted_up_to", "presented_attachment_ids_json", "skill_usage_json"))
            cursor = connection.execute(
                """
                UPDATE conversations SET
                  title=?, workspace_path=?, approval_mode=?,
                  model_selection_json=?, history_json=?, summary=?,
                  compacted_up_to=?, presented_attachment_ids_json=?,
                  skill_usage_json=?, updated_at=?, version=?, history_revision=history_revision+?
                WHERE owner_type=? AND owner_id=? AND version=?
                """,
                (
                    record.title,
                    record.workspace_path,
                    record.approval_mode,
                    self._modelJson(record.model_selection),
                    historyToJson(record.history),
                    record.summary,
                    record.compacted_up_to,
                    json.dumps(record.presented_attachment_ids, ensure_ascii=False),
                    json.dumps(record.skill_usage, ensure_ascii=False),
                    record.updated_at.isoformat(),
                    record.version,
                    int(changed),
                    record.owner_type,
                    record.owner_id,
                    expected_version,
                ),
            )
            if cursor.rowcount != 1:
                raise ConversationConflictError(
                    f"Stale conversation version for {record.owner_type}:{record.owner_id}"
                )
            record.history_revision = previous["history_revision"] + int(changed)

    async def commitHistory(
        self, record: ConversationRecord, expected_revision: int, *,
        run_id: str | None = None, status: str | None = None,
        error: str = "", usage: dict[str, Any] | None = None,
    ) -> None:
        """Commit only execution fields and its run outcome in one transaction."""
        await asyncio.to_thread(self._commitHistorySync, record, expected_revision, run_id, status, error, usage)

    def _commitHistorySync(
        self, record: ConversationRecord, expected_revision: int,
        run_id: str | None, status: str | None, error: str, usage: dict[str, Any] | None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            cursor = connection.execute("""UPDATE conversations SET history_json=?, summary=?, compacted_up_to=?,
                presented_attachment_ids_json=?, skill_usage_json=?, updated_at=?, version=version+1,
                history_revision=history_revision+1 WHERE owner_type=? AND owner_id=? AND history_revision=?""",
                (historyToJson(record.history), record.summary, record.compacted_up_to,
                 json.dumps(record.presented_attachment_ids, ensure_ascii=False),
                 json.dumps(record.skill_usage, ensure_ascii=False), now,
                 record.owner_type, record.owner_id, expected_revision))
            if cursor.rowcount != 1:
                raise ConversationConflictError("Conversation history changed before commit")
            if run_id is not None:
                cursor = connection.execute("""UPDATE runs SET status=?, error=?, usage_json=?, finished_at=?
                    WHERE run_id=? AND owner_type=? AND owner_id=?""",
                    (status, error, json.dumps(usage, ensure_ascii=False) if usage is not None else None,
                     now, run_id, record.owner_type, record.owner_id))
                if cursor.rowcount != 1:
                    raise ConversationConflictError("Run no longer exists")
                connection.execute("UPDATE interactions SET status='cancelled', resolved_at=? WHERE run_id=? AND status='pending'", (now, run_id))
        record.history_revision = expected_revision + 1

    async def updateMetadata(
        self, owner_type: ConversationType, owner_id: str, *,
        title: str | None = None, model_selection: Any = None,
    ) -> ConversationRecord | None:
        return await asyncio.to_thread(self.updateMetadataSync, owner_type, owner_id,
                                       title=title, model_selection=model_selection)

    def updateMetadataSync(
        self, owner_type: ConversationType, owner_id: str, *,
        title: str | None = None, model_selection: Any = None,
    ) -> ConversationRecord | None:
        fields, values = [], []
        if title is not None:
            fields.append("title=?")
            values.append(title)
        if model_selection is not None:
            fields.append("model_selection_json=?")
            values.append(self._modelJson(model_selection))
        if not fields:
            return self.getSync(owner_type, owner_id)
        with self._connect() as connection:
            connection.execute("UPDATE conversations SET " + ", ".join(fields) +
                ", updated_at=?, version=version+1 WHERE owner_type=? AND owner_id=?",
                (*values, datetime.now(timezone.utc).isoformat(), owner_type, owner_id))
            row = connection.execute("SELECT * FROM conversations WHERE owner_type=? AND owner_id=?", (owner_type, owner_id)).fetchone()
        return self._recordFromRow(row) if row is not None else None

    def setApprovalModeSync(
        self,
        owner_type: ConversationType,
        owner_id: str,
        approval_mode: str,
    ) -> int:
        """Change one conversation's approval mode; returns the new version.

        Deliberately a single-column write instead of ``updateSync``: the mode
        is set from a copy of the record that a finished run has already moved
        on from, and rewriting the whole row from it would either lose that
        run's history or be rejected by the version check.
        """
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE conversations
                SET approval_mode=?, updated_at=?, version=version + 1
                WHERE owner_type=? AND owner_id=?
                RETURNING version
                """,
                (
                    approval_mode,
                    datetime.now(timezone.utc).isoformat(),
                    owner_type,
                    owner_id,
                ),
            ).fetchone()
        if row is None:
            raise ConversationNotFoundError(
                f"No {owner_type} conversation: {owner_id}"
            )
        return int(row["version"])

    async def delete(self, owner_type: ConversationType, owner_id: str) -> bool:
        return await asyncio.to_thread(self._deleteSync, owner_type, owner_id)

    def deleteSync(self, owner_type: ConversationType, owner_id: str) -> bool:
        return self._deleteSync(owner_type, owner_id)

    def _deleteSync(self, owner_type: ConversationType, owner_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM conversations WHERE owner_type=? AND owner_id=?",
                (owner_type, owner_id),
            )
            if cursor.rowcount == 1:
                connection.execute(
                    """
                    INSERT INTO conversation_tombstones(owner_type, owner_id, deleted_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(owner_type, owner_id) DO UPDATE SET deleted_at=excluded.deleted_at
                    """,
                    (owner_type, owner_id, datetime.now(timezone.utc).isoformat()),
                )
            return cursor.rowcount == 1

    def isTombstonedSync(
        self, owner_type: ConversationType, owner_id: str
    ) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM conversation_tombstones WHERE owner_type=? AND owner_id=?",
                (owner_type, owner_id),
            ).fetchone()
        return row is not None

    async def startRun(
        self,
        run_id: str,
        owner_type: ConversationType,
        owner_id: str,
        source: str,
        input_data: dict[str, Any],
    ) -> None:
        await asyncio.to_thread(
            self._startRunSync,
            run_id,
            owner_type,
            owner_id,
            source,
            input_data,
        )

    def _startRunSync(
        self,
        run_id: str,
        owner_type: ConversationType,
        owner_id: str,
        source: str,
        input_data: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO runs(
                  run_id, owner_type, owner_id, source, status,
                  input_json, started_at
                ) VALUES (?, ?, ?, ?, 'running', ?, ?)
                """,
                (
                    run_id,
                    owner_type,
                    owner_id,
                    source,
                    json.dumps(input_data, ensure_ascii=False),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    async def finishRun(
        self,
        run_id: str,
        status: str,
        *,
        error: str = "",
        usage: dict[str, Any] | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._finishRunSync, run_id, status, error, usage
        )

    def _finishRunSync(
        self,
        run_id: str,
        status: str,
        error: str,
        usage: dict[str, Any] | None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE runs SET status=?, error=?, usage_json=?, finished_at=?
                WHERE run_id=? AND status='running'
                """,
                (
                    status,
                    error,
                    json.dumps(usage, ensure_ascii=False) if usage is not None else None,
                    datetime.now(timezone.utc).isoformat(),
                    run_id,
                ),
            )
            connection.execute("UPDATE interactions SET status='cancelled', resolved_at=? WHERE run_id=? AND status='pending'",
                               (datetime.now(timezone.utc).isoformat(), run_id))


    async def createInteraction(
        self,
        interaction_id: str,
        run_id: str,
        kind: str,
        tool_call_id: str,
        payload: dict[str, Any],
    ) -> None:
        await asyncio.to_thread(
            self._createInteractionSync,
            interaction_id,
            run_id,
            kind,
            tool_call_id,
            payload,
        )

    def _createInteractionSync(
        self,
        interaction_id: str,
        run_id: str,
        kind: str,
        tool_call_id: str,
        payload: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO interactions(
                  interaction_id, run_id, kind, status, tool_call_id,
                  payload_json, created_at
                ) VALUES (?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    interaction_id,
                    run_id,
                    kind,
                    tool_call_id,
                    json.dumps(payload, ensure_ascii=False),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    async def listInteractions(self, kind: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._listInteractionsSync, kind)

    def _listInteractionsSync(self, kind: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("""SELECT interactions.*, runs.owner_type, runs.owner_id
                FROM interactions JOIN runs USING(run_id) WHERE interactions.kind=? ORDER BY created_at""", (kind,)).fetchall()
        return [{"interaction_id": row["interaction_id"], "run_id": row["run_id"], "kind": row["kind"],
                 "owner_type": row["owner_type"], "owner_id": row["owner_id"], "tool_call_id": row["tool_call_id"],
                 "status": row["status"], "payload": json.loads(row["payload_json"]),
                 "resolution": json.loads(row["resolution_json"]) if row["resolution_json"] else None,
                 "created_at": row["created_at"]} for row in rows]

    async def resolveInteraction(
        self,
        interaction_id: str,
        status: str,
        resolution: dict[str, Any] | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._resolveInteractionSync,
            interaction_id,
            status,
            resolution,
        )

    def _resolveInteractionSync(
        self,
        interaction_id: str,
        status: str,
        resolution: dict[str, Any] | None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE interactions SET status=?, resolution_json=?, resolved_at=?
                WHERE interaction_id=?
                """,
                (
                    status,
                    json.dumps(resolution, ensure_ascii=False) if resolution is not None else None,
                    datetime.now(timezone.utc).isoformat(),
                    interaction_id,
                ),
            )

    def abandonRunningSync(self, olderThanSeconds: float = 0.0) -> int:
        """Abandon runs that can no longer be alive, and their open interactions.

        A process that dies leaves its rows at 'running' forever, so startup
        sweeps them. This database may be shared by two live processes, so the
        sweep is bounded by age: only a run older than the longest a turn can
        take is provably nobody's, and a peer's current run is left alone.
        Interactions then follow their run, which also cleans up ones left open
        by a cancelled or failed turn.
        """
        now = datetime.now(timezone.utc)
        cutoff = (now - timedelta(seconds=max(olderThanSeconds, 0.0))).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE runs SET status='abandoned', finished_at=? "
                "WHERE status='running' AND started_at <= ?",
                (now.isoformat(), cutoff),
            )
            connection.execute(
                "UPDATE interactions SET status='abandoned', resolved_at=? "
                "WHERE status='pending' AND run_id IN ("
                "  SELECT run_id FROM runs WHERE status <> 'running')",
                (now.isoformat(),),
            )
            return cursor.rowcount

    async def migrateLegacyFile(
        self,
        path: Path,
        owner_type: ConversationType,
    ) -> ConversationRecord | None:
        """Import one old Session/Chat JSON without modifying the source file."""
        return await asyncio.to_thread(
            self._migrateLegacyFileSync, path, owner_type
        )

    def migrateLegacyTreeSync(
        self,
        sessions_root: Path | None = None,
        chats_root: Path | None = None,
    ) -> tuple[int, int]:
        """Import existing JSON files without modifying or deleting them."""
        self._initializeSync()
        imported = 0
        skipped = 0
        roots = (
            ("session", sessions_root),
            ("chat", chats_root),
        )
        for owner_type, root in roots:
            if root is None or not root.is_dir():
                continue
            for path in sorted(root.glob("*.json")):
                try:
                    owner_id = self._legacyOwnerId(path, owner_type)
                    if self.isTombstonedSync(owner_type, owner_id):
                        skipped += 1
                        continue
                    if self._getSync(owner_type, owner_id) is not None:
                        skipped += 1
                        continue
                    record = self._migrateLegacyFileSync(path, owner_type)
                    if record is None:
                        skipped += 1
                        continue
                    self._createSync(record)
                    imported += 1
                except ConversationConflictError:
                    skipped += 1
                except ConversationRepositoryError:
                    skipped += 1
                except (OSError, ValueError, KeyError, TypeError):
                    # A damaged legacy file must not block healthy SQLite data
                    # or the rest of the import. Keep the source untouched.
                    logging.getLogger(__name__).warning("Skipping invalid legacy conversation: %s", path)
                    skipped += 1
        return imported, skipped

    @staticmethod
    def _legacyOwnerId(path: Path, owner_type: ConversationType) -> str:
        raw = json.loads(path.read_text(encoding="utf-8"))
        key = "session_id" if owner_type == "session" else "chat_id"
        return str(raw[key])

    def _migrateLegacyFileSync(
        self, path: Path, owner_type: ConversationType
    ) -> ConversationRecord | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            history, boundaries = legacyMessagesToHistory(raw.get("messages", []))
            workspace = raw.get("workspace_path") if owner_type == "session" else None
            if owner_type == "session" and not workspace:
                return None
            model_selection = raw.get("model_selection")
            summary_data = raw.get("summary") or {}
            created = self._parseDate(raw.get("created_at"))
            updated = self._parseDate(raw.get("updated_at"))
            return ConversationRecord(
                owner_type=owner_type,
                owner_id=str(raw["session_id"] if owner_type == "session" else raw["chat_id"]),
                title=str(raw.get("title") or ("New Session" if owner_type == "session" else "New Chat")),
                workspace_path=workspace,
                approval_mode=str(raw.get("approval_mode", "ask")),
                model_selection=model_selection,
                history=history,
                summary=str(summary_data.get("content", "")),
                compacted_up_to=nativeCursor(boundaries, int(raw.get("compacted_up_to", 0)), history),
                presented_attachment_ids=[str(value) for value in raw.get("presented_attachment_ids", [])],
                skill_usage=[value for value in raw.get("skill_usage", []) if isinstance(value, dict)],
                created_at=created or datetime.now(timezone.utc),
                updated_at=updated or datetime.now(timezone.utc),
            )
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            raise ConversationRepositoryError(
                f"Failed to migrate legacy conversation {path}: {error}"
            ) from error

    @staticmethod
    def _parseDate(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

    @staticmethod
    def _modelJson(value: dict[str, Any] | None) -> str | None:
        return json.dumps(value, ensure_ascii=False) if value is not None else None

    @classmethod
    def _parameters(cls, record: ConversationRecord) -> tuple[Any, ...]:
        return (
            record.owner_type,
            record.owner_id,
            record.title,
            record.workspace_path,
            record.approval_mode,
            cls._modelJson(record.model_selection),
            historyToJson(record.history),
            record.summary,
            record.compacted_up_to,
            json.dumps(record.presented_attachment_ids, ensure_ascii=False),
            json.dumps(record.skill_usage, ensure_ascii=False),
            record.created_at.isoformat(),
            record.updated_at.isoformat(),
            record.version,
            record.history_revision,
        )

    @classmethod
    def _recordFromRow(cls, row: sqlite3.Row) -> ConversationRecord:
        return ConversationRecord(
            owner_type=row["owner_type"],
            owner_id=row["owner_id"],
            title=row["title"],
            workspace_path=row["workspace_path"],
            approval_mode=row["approval_mode"],
            model_selection=(
                json.loads(row["model_selection_json"])
                if row["model_selection_json"]
                else None
            ),
            history=historyFromJson(row["history_json"]),
            summary=row["summary"],
            compacted_up_to=row["compacted_up_to"],
            presented_attachment_ids=json.loads(row["presented_attachment_ids_json"]),
            skill_usage=json.loads(row["skill_usage_json"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            version=row["version"],
            history_revision=row["history_revision"],
        )
