"""Environment-backed application configuration."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_DIR / ".env"
if not ENV_FILE.is_file():
    ENV_FILE = PROJECT_DIR.parent / ".env"
load_dotenv(ENV_FILE, override=False)

_credentials_value = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
if _credentials_value:
    _credentials_path = Path(_credentials_value).expanduser()
    if not _credentials_path.is_absolute():
        _credentials_path = ENV_FILE.parent / _credentials_path
    GOOGLE_CREDENTIALS = str(_credentials_path.resolve())
else:
    GOOGLE_CREDENTIALS = ""

DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip()
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


DATA_DIR = Path(os.getenv("DATA_DIR", str(PROJECT_DIR / "data"))).expanduser()
SQLITE_PATH = Path(os.getenv("SQLITE_PATH", str(DATA_DIR / "sync_state.sqlite3"))).expanduser()
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200").rstrip("/")
OPENSEARCH_INDEX = os.getenv("OPENSEARCH_INDEX", "gdrive-rag-v1")
OPENSEARCH_USERNAME = os.getenv("OPENSEARCH_USERNAME", "")
OPENSEARCH_PASSWORD = os.getenv("OPENSEARCH_PASSWORD", "")
OPENSEARCH_CA_CERTS = os.getenv("OPENSEARCH_CA_CERTS", "")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_BATCH_SIZE = max(1, _env_int("EMBEDDING_BATCH_SIZE", 32))
CHUNK_SIZE_TOKENS = max(32, _env_int("CHUNK_SIZE_TOKENS", 200))
CHUNK_OVERLAP_TOKENS = max(0, _env_int("CHUNK_OVERLAP_TOKENS", 30))
TOP_K = max(1, _env_int("TOP_K", 5))
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").lower()
LLM_API_URL = os.getenv("LLM_API_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
REQUEST_TIMEOUT_SECONDS = max(5, _env_int("REQUEST_TIMEOUT_SECONDS", 30))
PUBLIC_PATH_PREFIXES = tuple(
    part.strip().strip("/")
    for part in os.getenv("PUBLIC_PATH_PREFIXES", "").split(",")
    if part.strip()
)


class ConfigurationError(ValueError):
    """Raised when required Google Drive configuration is unavailable."""


def validate_drive_config(*, require_folder: bool = True) -> None:
    if not GOOGLE_CREDENTIALS:
        raise ConfigurationError("GOOGLE_APPLICATION_CREDENTIALS is not set")
    credentials_path = Path(GOOGLE_CREDENTIALS)
    if not credentials_path.is_file():
        raise ConfigurationError("Google service account credential file is missing")
    if require_folder and not DRIVE_FOLDER_ID:
        raise ConfigurationError("GOOGLE_DRIVE_FOLDER_ID is not set")
