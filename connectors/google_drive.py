"""Read-only Google Drive v3 connector with recursive folder traversal."""

import json
import io
import logging
from pathlib import Path
from typing import Any

from google.auth.exceptions import GoogleAuthError
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from core.config import GOOGLE_CREDENTIALS, SCOPES, validate_drive_config

logger = logging.getLogger(__name__)
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME_TYPE = "application/vnd.google-apps.document"
DOCX_MIME_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SUPPORTED_MIME_TYPES = {
    "application/pdf",
    "text/plain",
    GOOGLE_DOC_MIME_TYPE,
    DOCX_MIME_TYPE,
}


class DriveConnectorError(RuntimeError):
    """Safe connector error suitable for mapping to an HTTP response."""


class GoogleDriveConnector:
    def __init__(self) -> None:
        validate_drive_config(require_folder=False)
        try:
            # Validate credential kind before handing it to google-auth. Never log
            # credential contents or exception text from malformed JSON.
            with Path(GOOGLE_CREDENTIALS).open(encoding="utf-8") as credential_file:
                credential_info = json.load(credential_file)
            is_service_account = (
                isinstance(credential_info, dict)
                and credential_info.get("type") == "service_account"
            )
            if not is_service_account:
                raise DriveConnectorError(
                    "Credential file is not a Google service account credential"
                )
            credentials = service_account.Credentials.from_service_account_info(
                credential_info, scopes=SCOPES
            )
            import httplib2
            from google_auth_httplib2 import AuthorizedHttp

            authorized_http = AuthorizedHttp(
                credentials, http=httplib2.Http(timeout=30)
            )
            self.service = build(
                "drive", "v3", http=authorized_http, cache_discovery=False
            )
        except DriveConnectorError:
            raise
        except (OSError, ValueError, KeyError, GoogleAuthError) as exc:
            logger.exception("Unable to load Google Drive service account credentials")
            raise DriveConnectorError(
                "Google Drive credentials are invalid or unreadable"
            ) from exc

    def list_files(self, folder_id: str, path: str = "") -> list[dict[str, Any]]:
        if not folder_id:
            raise ValueError("A Google Drive folder ID is required")
        results: list[dict[str, Any]] = []
        page_token = None
        escaped_folder_id = folder_id.replace("\\", "\\\\").replace("'", "\\'")

        while True:
            try:
                response = (
                    self.service.files()
                    .list(
                        q=f"'{escaped_folder_id}' in parents and trashed = false",
                        fields=(
                            "nextPageToken,files(id,name,mimeType,modifiedTime)"
                        ),
                        pageSize=1000,
                        pageToken=page_token,
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    )
                    .execute(num_retries=3)
                )
            except HttpError as exc:
                status = getattr(exc.resp, "status", None)
                if status in (401, 403):
                    logger.exception("Google Drive rejected the request (HTTP %s)", status)
                    raise DriveConnectorError(
                        "Google Drive authentication or folder access was denied"
                    ) from exc
                logger.exception("Google Drive API request failed (HTTP %s)", status)
                raise DriveConnectorError("Google Drive API request failed") from exc
            except GoogleAuthError as exc:
                logger.exception("Google Drive authentication failed")
                raise DriveConnectorError("Google Drive authentication failed") from exc

            for item in response.get("files", []):
                item_path = f"{path}/{item['name']}"
                if item.get("mimeType") == FOLDER_MIME_TYPE:
                    results.extend(self.list_files(item["id"], item_path))
                    continue
                results.append(
                    {
                        "id": item["id"],
                        "name": item["name"],
                        "mimeType": item.get("mimeType", "application/octet-stream"),
                        "modifiedTime": item.get("modifiedTime"),
                        "path": item_path,
                    }
                )

            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return results

    def download_file(self, file_metadata: dict[str, Any]) -> bytes:
        """Download supported files, exporting native Docs as plain text."""
        file_id = file_metadata.get("id")
        mime_type = file_metadata.get("mimeType")
        if not file_id or mime_type not in SUPPORTED_MIME_TYPES:
            raise DriveConnectorError("File is missing an ID or has an unsupported type")
        try:
            if mime_type == GOOGLE_DOC_MIME_TYPE:
                request = self.service.files().export_media(
                    fileId=file_id, mimeType="text/plain"
                )
                buffer = io.BytesIO()
                downloader = MediaIoBaseDownload(buffer, request, chunksize=1024 * 1024)
                done = False
                while not done:
                    _, done = downloader.next_chunk(num_retries=3)
                    if buffer.tell() > 50 * 1024 * 1024:
                        raise DriveConnectorError("Google Drive export exceeded 50 MiB limit")
                return buffer.getvalue()
            request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request, chunksize=1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk(num_retries=3)
                if buffer.tell() > 50 * 1024 * 1024:
                    raise DriveConnectorError("Google Drive download exceeded 50 MiB limit")
            return buffer.getvalue()
        except DriveConnectorError:
            raise
        except (HttpError, GoogleAuthError, OSError) as exc:
            logger.exception("Google Drive download failed for file ID %s", file_id)
            raise DriveConnectorError("Google Drive could not download a document") from exc
