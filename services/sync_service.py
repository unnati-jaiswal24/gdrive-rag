"""Incremental Google Drive ingestion into local raw storage and OpenSearch."""

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from connectors.google_drive import (
    DriveConnectorError, GoogleDriveConnector, SUPPORTED_MIME_TYPES,
)
from core.config import (
    CHUNK_OVERLAP_TOKENS, CHUNK_SIZE_TOKENS, DATA_DIR, EMBEDDING_MODEL,
    PUBLIC_PATH_PREFIXES, DRIVE_FOLDER_ID, OPENSEARCH_INDEX, OPENSEARCH_URL, validate_drive_config,
)
from core.access import denial_reason
from embedding.encoder import EMBEDDING_DIMENSION, get_encoder
from processing.chunker import chunk_pages
from processing.cleaner import clean_text
from processing.parser import DocumentProcessingError, TextPage, extract_text
from search.opensearch_client import OpenSearchStore
from storage.sync_state import SyncState

logger = logging.getLogger(__name__)
_SYNC_LOCK = threading.Lock()


class SyncService:
    def __init__(self, drive=None, store=None, encoder=None, state=None):
        self.drive = drive or GoogleDriveConnector()
        self.store = store or OpenSearchStore()
        self.encoder = encoder or get_encoder()
        self.state = state or SyncState()
        self.raw_dir = DATA_DIR / "raw"

    def sync(self) -> dict:
        if not _SYNC_LOCK.acquire(blocking=False):
            raise RuntimeError("A Drive synchronization is already running")
        started = time.monotonic()
        summary = {
            "documents_discovered": 0, "documents_processed": 0,
            "documents_skipped": 0, "documents_failed": 0,
            "new_documents": 0, "updated_documents": 0,
            "deleted_documents": 0, "unchanged_documents": 0,
            "chunks_indexed": 0, "failures": [],
        }
        try:
            validate_drive_config()
            files = self.drive.list_files(DRIVE_FOLDER_ID)
            summary["documents_discovered"] = len(files)
            index_created = self.store.ensure_index()
            pipeline_signature = hashlib.sha256(json.dumps([
                "pipeline-v2", EMBEDDING_MODEL, CHUNK_SIZE_TOKENS, CHUNK_OVERLAP_TOKENS,
                OPENSEARCH_URL, OPENSEARCH_INDEX,
            ]).encode()).hexdigest()
            self.raw_dir.mkdir(parents=True, exist_ok=True)
            seen_ids: set[str] = set()
            for metadata in files:
                file_id = metadata["id"]
                seen_ids.add(file_id)
                old = self.state.get(file_id)
                reason = denial_reason(metadata.get("path", ""), PUBLIC_PATH_PREFIXES)
                if reason:
                    self.store.delete_document(file_id)
                    if old:
                        if old.get("raw_path"):
                            Path(old["raw_path"]).unlink(missing_ok=True)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=None,
                        status=f"denied:{reason}", mime_type=metadata.get("mimeType"),
                        folder_path=metadata.get("path", "").rsplit("/", 1)[0],
                    )
                    summary["documents_skipped"] += 1
                    summary["failures"].append({"file_id": file_id, "reason": reason})
                    continue
                if metadata.get("mimeType") not in SUPPORTED_MIME_TYPES:
                    self.store.delete_document(file_id)
                    if old and old.get("raw_path"):
                        Path(old["raw_path"]).unlink(missing_ok=True)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=None,
                        status="skipped_unsupported", mime_type=metadata.get("mimeType"),
                        folder_path=metadata.get("path", "").rsplit("/", 1)[0],
                    )
                    summary["documents_skipped"] += 1
                    summary["failures"].append({"file_id": file_id, "reason": "unsupported_mime_type"})
                    continue
                folder_path = metadata.get("path", "").rsplit("/", 1)[0]
                if (
                    not index_created and old and old.get("status") == "indexed"
                    and metadata.get("modifiedTime")
                    and old.get("modified_time") == metadata.get("modifiedTime")
                    and old.get("file_name") == metadata["name"]
                    and old.get("mime_type") == metadata["mimeType"]
                    and old.get("folder_path") == folder_path
                    and old.get("pipeline_signature") == pipeline_signature
                ):
                    summary["unchanged_documents"] += 1
                    continue
                raw_path = None
                try:
                    raw_bytes = self.drive.download_file(metadata)
                    content_hash = hashlib.sha256(raw_bytes).hexdigest()
                    suffix = {
                        "application/pdf": ".pdf",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
                    }.get(metadata["mimeType"], ".txt")
                    file_key = hashlib.sha256(file_id.encode()).hexdigest()
                    raw_path = self.raw_dir / f"{file_key}-{content_hash[:16]}{suffix}"
                    if not raw_path.exists():
                        fd, temporary = tempfile.mkstemp(dir=self.raw_dir, prefix=".download-")
                        try:
                            with os.fdopen(fd, "wb") as output:
                                output.write(raw_bytes)
                            os.replace(temporary, raw_path)
                        finally:
                            Path(temporary).unlink(missing_ok=True)
                    pages = extract_text(raw_path, metadata["mimeType"])
                    pages = [TextPage(clean_text(page.text), page.page_number) for page in pages]
                    if not any(page.text for page in pages):
                        raise DocumentProcessingError("empty_document")
                    folder_path = metadata.get("path", "").rsplit("/", 1)[0]
                    duplicate = next(
                        (
                            item["file_id"] for item in self.state.all()
                            if item["file_id"] != file_id
                            and item.get("status") == "indexed"
                            and item.get("content_hash") == content_hash
                        ),
                        None,
                    )
                    chunks = chunk_pages(
                        pages, doc_id=file_id, file_name=metadata["name"],
                        mime_type=metadata["mimeType"], folder_path=folder_path,
                        modified_time=metadata.get("modifiedTime"), content_hash=content_hash,
                        access_classification="public", chunk_size=CHUNK_SIZE_TOKENS,
                        overlap=CHUNK_OVERLAP_TOKENS, token_counter=self.encoder.token_count,
                        duplicate_of=duplicate,
                    )
                    if not chunks:
                        raise DocumentProcessingError("empty_document")
                    cache_keys = [
                        hashlib.sha256(
                            f"{EMBEDDING_MODEL}\0{CHUNK_SIZE_TOKENS}\0{CHUNK_OVERLAP_TOKENS}\0{content_hash}\0{chunk['text']}".encode()
                        ).hexdigest()
                        for chunk in chunks
                    ]
                    cached = self.state.get_embeddings(cache_keys)
                    cached = {
                        key: vector for key, vector in cached.items()
                        if len(vector) == EMBEDDING_DIMENSION
                    }
                    missing = [(key, chunk["text"]) for key, chunk in zip(cache_keys, chunks) if key not in cached]
                    if missing:
                        vectors = self.encoder.encode([text for _, text in missing])
                        new_cache = {key: vector for (key, _), vector in zip(missing, vectors)}
                        self.state.save_embeddings(new_cache)
                        cached.update(new_cache)
                    version_id = hashlib.sha256(json.dumps([
                        content_hash, metadata["name"], folder_path, metadata["mimeType"],
                        metadata.get("modifiedTime"), pipeline_signature,
                    ]).encode()).hexdigest()
                    for chunk, key in zip(chunks, cache_keys):
                        chunk["version_id"] = version_id
                        chunk["chunk_id"] = hashlib.sha256(
                            f"{version_id}:{chunk['chunk_id']}".encode()
                        ).hexdigest()
                        chunk["embedding_model"] = EMBEDDING_MODEL
                        chunk["embedding"] = cached[key]
                    self.store.upsert_chunks(chunks)
                    self.store.activate_version(file_id, version_id)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=content_hash,
                        status="indexed", chunk_ids=[chunk["chunk_id"] for chunk in chunks],
                        raw_path=str(raw_path), mime_type=metadata["mimeType"],
                        folder_path=folder_path, pipeline_signature=pipeline_signature,
                    )
                    if old and old.get("raw_path") and old["raw_path"] != str(raw_path):
                        Path(old["raw_path"]).unlink(missing_ok=True)
                    is_new = not old or old.get("status") != "indexed"
                    summary["new_documents" if is_new else "updated_documents"] += 1
                    summary["documents_processed"] += 1
                    summary["chunks_indexed"] += len(chunks)
                except DriveConnectorError:
                    self.store.delete_document(file_id)
                    if old:
                        if old.get("raw_path"):
                            Path(old["raw_path"]).unlink(missing_ok=True)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=None,
                        status="failed:drive_download", mime_type=metadata.get("mimeType"),
                        folder_path=metadata.get("path", "").rsplit("/", 1)[0],
                    )
                    summary["documents_failed"] += 1
                    summary["failures"].append({"file_id": file_id, "reason": "drive_download_failed"})
                except DocumentProcessingError as exc:
                    if raw_path is not None:
                        raw_path.unlink(missing_ok=True)
                    self.store.delete_document(file_id)
                    if old:
                        if old.get("raw_path"):
                            Path(old["raw_path"]).unlink(missing_ok=True)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=None,
                        status=f"skipped:{exc.reason}", mime_type=metadata.get("mimeType"),
                        folder_path=metadata.get("path", "").rsplit("/", 1)[0],
                    )
                    summary["documents_skipped"] += 1
                    summary["failures"].append({"file_id": file_id, "reason": exc.reason})
                except Exception as exc:
                    logger.exception("Document synchronization failed for Drive ID %s", file_id)
                    # Fail closed and mark for retry; never keep a partly indexed version.
                    self.store.delete_document(file_id)
                    if raw_path is not None:
                        raw_path.unlink(missing_ok=True)
                    if old and old.get("raw_path"):
                        Path(old["raw_path"]).unlink(missing_ok=True)
                    self.state.save(
                        file_id=file_id, file_name=metadata["name"],
                        modified_time=metadata.get("modifiedTime"), content_hash=None,
                        status="failed:processing_or_indexing", mime_type=metadata.get("mimeType"),
                        folder_path=folder_path,
                    )
                    summary["documents_failed"] += 1
                    summary["failures"].append({"file_id": file_id, "reason": "processing_or_indexing_failed"})

            # Only reconcile deletions after the complete Drive listing succeeded.
            for old in self.state.all():
                if old["file_id"] in seen_ids:
                    continue
                self.store.delete_document(old["file_id"])
                if old.get("raw_path"):
                    Path(old["raw_path"]).unlink(missing_ok=True)
                self.state.mark_deleted(old["file_id"])
                summary["deleted_documents"] += 1
            summary["processing_duration_seconds"] = round(time.monotonic() - started, 3)
            return summary
        finally:
            _SYNC_LOCK.release()
