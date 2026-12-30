from typing import Any

from pydantic import BaseModel, Field


class DriveFile(BaseModel):
    id: str
    name: str
    mimeType: str
    modifiedTime: str | None = None
    path: str


class DriveFilesResponse(BaseModel):
    total_files: int
    files: list[DriveFile]


class AskRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    file_name: str | None = Field(default=None, max_length=512)
    mime_type: str | None = Field(default=None, max_length=256)
    folder: str | None = Field(default=None, max_length=1024)


class AskResponse(BaseModel):
    answer: str
    sources: list[str]
    citations: list[dict[str, Any]] = Field(default_factory=list)


class SyncResponse(BaseModel):
    documents_discovered: int
    documents_processed: int
    documents_skipped: int
    documents_failed: int
    new_documents: int
    updated_documents: int
    deleted_documents: int
    unchanged_documents: int
    chunks_indexed: int
    processing_duration_seconds: float
    failures: list[dict[str, str]] = Field(default_factory=list)
