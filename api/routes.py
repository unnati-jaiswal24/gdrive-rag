"""HTTP routes; service objects are cached so model loads occur once."""

import logging
import importlib.util
from functools import lru_cache

from fastapi import APIRouter, HTTPException

from api.schemas import AskRequest, AskResponse, DriveFilesResponse, SyncResponse
from connectors.google_drive import DriveConnectorError, GoogleDriveConnector
from core.config import (
    DRIVE_FOLDER_ID, PUBLIC_PATH_PREFIXES, LLM_API_KEY, LLM_API_URL, LLM_MODEL, LLM_PROVIDER,
    OLLAMA_MODEL, OLLAMA_URL, ConfigurationError,
    validate_drive_config,
)
from embedding.encoder import get_encoder
from search.opensearch_client import OpenSearchStore
from services.llm_service import LLMError
from services.rag_service import RAGService
from services.sync_service import SyncService

logger = logging.getLogger(__name__)
router = APIRouter()


@lru_cache(maxsize=1)
def _sync_service() -> SyncService:
    return SyncService()


@lru_cache(maxsize=1)
def _rag_service() -> RAGService:
    return RAGService()


@router.get("/health")
def health_check() -> dict:
    dependencies = {
        "google_drive_configured": False,
        "public_allowlist_configured": bool(PUBLIC_PATH_PREFIXES),
        "opensearch": False,
        "embedding_package_installed": importlib.util.find_spec("sentence_transformers") is not None,
        "embedding_model_loaded": get_encoder()._model is not None,
        "llm_provider": LLM_PROVIDER,
        "llm_configured": False,
    }
    try:
        validate_drive_config()
        dependencies["google_drive_configured"] = True
    except ConfigurationError:
        pass
    try:
        dependencies["opensearch"] = OpenSearchStore(timeout=2).health()
    except Exception as exc:
        logger.warning("OpenSearch health check failed: %s", type(exc).__name__)
    if LLM_PROVIDER == "ollama":
        try:
            import requests
            response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=2)
            models = response.json().get("models", []) if response.ok else []
            dependencies["llm_configured"] = any(
                model.get("name", "") == (OLLAMA_MODEL if ":" in OLLAMA_MODEL else f"{OLLAMA_MODEL}:latest")
                for model in models
            )
        except Exception:
            dependencies["llm_configured"] = False
    elif LLM_PROVIDER == "openai_compatible":
        if LLM_API_URL and LLM_MODEL:
            try:
                import requests
                headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}
                dependencies["llm_configured"] = requests.get(
                    f"{LLM_API_URL}/models", headers=headers, timeout=2
                ).ok
            except Exception:
                dependencies["llm_configured"] = False
    ready = all(
        dependencies[name]
        for name in (
            "google_drive_configured", "public_allowlist_configured", "opensearch",
            "embedding_package_installed", "embedding_model_loaded", "llm_configured",
        )
    )
    return {"status": "ready" if ready else "degraded", "ready": ready, "dependencies": dependencies}


@router.get("/drive/files", response_model=DriveFilesResponse)
def get_drive_files() -> DriveFilesResponse:
    try:
        validate_drive_config()
        files = GoogleDriveConnector().list_files(DRIVE_FOLDER_ID)
        return DriveFilesResponse(total_files=len(files), files=files)
    except ConfigurationError as exc:
        logger.error("Google Drive configuration is incomplete: %s", exc)
        raise HTTPException(503, "Google Drive is not configured. Check server configuration.") from exc
    except DriveConnectorError as exc:
        logger.exception("Google Drive file listing failed")
        raise HTTPException(502, "Google Drive could not complete the file listing request.") from exc
    except Exception as exc:
        logger.exception("Unexpected Google Drive file listing error")
        raise HTTPException(500, "An unexpected server error occurred while listing Drive files.") from exc


@router.post("/sync-drive", response_model=SyncResponse)
def sync_drive() -> SyncResponse:
    try:
        return SyncResponse(**_sync_service().sync())
    except DriveConnectorError as exc:
        logger.exception("Drive synchronization failed during discovery")
        raise HTTPException(502, "Google Drive synchronization failed.") from exc
    except (ConfigurationError, RuntimeError) as exc:
        logger.exception("Drive synchronization could not run")
        raise HTTPException(503, "Synchronization is unavailable. Check configuration and dependencies.") from exc
    except Exception as exc:
        logger.exception("Unexpected Drive synchronization failure")
        raise HTTPException(500, "Synchronization failed. See server logs for details.") from exc


@router.post("/ask", response_model=AskResponse)
def ask(request: AskRequest) -> AskResponse:
    try:
        return AskResponse(**_rag_service().ask(
            request.query, file_name=request.file_name,
            mime_type=request.mime_type, folder=request.folder,
        ))
    except ValueError as exc:
        raise HTTPException(422, "Query is invalid.") from exc
    except LLMError as exc:
        logger.exception("LLM answer generation failed")
        raise HTTPException(503, "Answer generation is unavailable.") from exc
    except Exception as exc:
        logger.exception("RAG query failed")
        raise HTTPException(503, "RAG retrieval is unavailable.") from exc
