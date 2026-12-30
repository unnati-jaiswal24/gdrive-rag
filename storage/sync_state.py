"""SQLite-backed manifest and embedding cache for idempotent synchronization."""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from core.config import SQLITE_PATH

_LOCK = threading.RLock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SyncState:
    def __init__(self, path: str | Path = SQLITE_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """CREATE TABLE IF NOT EXISTS documents (
                    file_id TEXT PRIMARY KEY, file_name TEXT NOT NULL,
                    modified_time TEXT, content_hash TEXT, status TEXT NOT NULL,
                    last_success TEXT, chunk_ids TEXT NOT NULL DEFAULT '[]',
                    raw_path TEXT, mime_type TEXT, folder_path TEXT, pipeline_signature TEXT
                )"""
            )
            columns = {row["name"] for row in db.execute("PRAGMA table_info(documents)")}
            if "pipeline_signature" not in columns:
                db.execute("ALTER TABLE documents ADD COLUMN pipeline_signature TEXT")
            db.execute(
                """CREATE TABLE IF NOT EXISTS embedding_cache (
                    cache_key TEXT PRIMARY KEY, vector TEXT NOT NULL
                )"""
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def get(self, file_id: str) -> dict | None:
        with _LOCK, self._connect() as db:
            row = db.execute("SELECT * FROM documents WHERE file_id=?", (file_id,)).fetchone()
            return dict(row) if row else None

    def all(self) -> list[dict]:
        with _LOCK, self._connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM documents")]

    def save(
        self, *, file_id: str, file_name: str, modified_time: str | None,
        content_hash: str | None, status: str, chunk_ids: list[str] | None = None,
        raw_path: str | None = None, mime_type: str | None = None,
        folder_path: str | None = None, pipeline_signature: str | None = None,
    ) -> None:
        with _LOCK, self._connect() as db:
            db.execute(
                """INSERT INTO documents
                (file_id,file_name,modified_time,content_hash,status,last_success,chunk_ids,raw_path,mime_type,folder_path,pipeline_signature)
                VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(file_id) DO UPDATE SET
                file_name=excluded.file_name, modified_time=excluded.modified_time,
                content_hash=excluded.content_hash, status=excluded.status,
                last_success=CASE WHEN excluded.status='indexed' THEN excluded.last_success ELSE documents.last_success END,
                chunk_ids=excluded.chunk_ids, raw_path=excluded.raw_path,
                mime_type=excluded.mime_type, folder_path=excluded.folder_path, pipeline_signature=excluded.pipeline_signature""",
                (file_id, file_name, modified_time, content_hash, status,
                 _utc_now() if status == "indexed" else None, json.dumps(chunk_ids or []),
                 raw_path, mime_type, folder_path, pipeline_signature),
            )

    def mark_deleted(self, file_id: str) -> None:
        with _LOCK, self._connect() as db:
            db.execute("DELETE FROM documents WHERE file_id=?", (file_id,))

    def get_embeddings(self, cache_keys: list[str]) -> dict[str, list[float]]:
        if not cache_keys:
            return {}
        result: dict[str, list[float]] = {}
        with _LOCK, self._connect() as db:
            for offset in range(0, len(cache_keys), 900):
                batch = cache_keys[offset:offset + 900]
                placeholders = ",".join("?" for _ in batch)
                rows = db.execute(
                    f"SELECT cache_key,vector FROM embedding_cache WHERE cache_key IN ({placeholders})",
                    batch,
                )
                result.update({row["cache_key"]: json.loads(row["vector"]) for row in rows})
        return result

    def save_embeddings(self, values: dict[str, list[float]]) -> None:
        if not values:
            return
        with _LOCK, self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO embedding_cache(cache_key,vector) VALUES (?,?)",
                [(key, json.dumps(vector)) for key, vector in values.items()],
            )
