# Google Drive RAG

A small FastAPI application that syncs owner-approved Google Drive documents, extracts and chunks text, embeds it with SentenceTransformers, stores vectors in OpenSearch, and answers questions using retrieved excerpts. It uses direct Python integrations instead of a RAG orchestration framework.

## Architecture

```mermaid
flowchart LR
  Drive[Google Drive] --> Sync[Sync API and service]
  Sync --> Proc[Download, parse, clean, chunk]
  Proc --> Embed[all-MiniLM-L6-v2]
  Embed --> OS[(OpenSearch k-NN)]
  Sync --> DB[(SQLite manifest and embedding cache)]
  Ask[POST /ask] --> Retrieve[Filtered retrieval]
  Retrieve --> OS
  Retrieve --> LLM[Ollama or hosted compatible LLM]
```

## Stack and rationale

- FastAPI and Pydantic provide a small typed API surface.
- Google Drive API v3 uses read-only service account access and native Docs export.
- PyMuPDF extracts PDF text and page numbers; plain text has UTF-8 and Latin-1 decoding; DOCX is extracted with Python's standard ZIP/XML libraries.
- SentenceTransformers `all-MiniLM-L6-v2` produces normalized 384-dimensional vectors.
- OpenSearch is the primary vector store; SQLite provides an idempotent sync manifest and vector cache.
- Ollama is the default local LLM provider. An OpenAI-compatible hosted endpoint is configurable.

## Installation

Requirements: Python 3.12+, Docker with Compose, a Google service account with Drive API access, and either a running Ollama service or an OpenAI-compatible LLM endpoint.

```bash
cd gdrive-rag
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put the service account JSON at `secrets/credentials.json` (create `secrets/` first) and set `GOOGLE_DRIVE_FOLDER_ID` in `.env`. The service account must have at least viewer access to the target folder. Do not paste the JSON into source, add it to Git, or put it in a container build context.

Set `PUBLIC_PATH_PREFIXES` to the exact owner-approved Drive folder prefixes that may be available to the RAG endpoint, for example `Policies,SOPs,Vendor`. An empty setting denies every document. Paths or filenames containing `restricted`, `compensation`, `salary`, `payroll`, or `confidential` remain denied. Confirm the allowlist with the data owner before enabling it; folder sharing by itself does not authorize every RAG user.

## Start dependencies

The Compose file pins OpenSearch 2.17.1 and binds ports only to localhost. Its security plugin is disabled for local development only; do not expose this configuration on a public interface.

```bash
docker compose up -d opensearch
```

For Ollama, install/start Ollama separately and pull a model, for example `ollama pull llama3.1:8b`. For a hosted provider set `LLM_PROVIDER=openai_compatible`, `LLM_API_URL`, `LLM_MODEL`, and (if needed) `LLM_API_KEY` in `.env`.

Run the API locally:

```bash
uvicorn main:app --reload
```

Or run the API and OpenSearch in Compose after creating `.env` and `secrets/credentials.json`:

```bash
docker compose up --build
```

## API

Swagger UI: `http://localhost:8000/docs`.

- `GET /health` reports `ready` and dependency status. It can report HTTP 200 with `status: degraded` while the process is alive but dependencies are unavailable.
- `GET /drive/files` lists Drive metadata for local debugging.
- `POST /sync-drive` downloads, exports, processes, embeds, and indexes approved files. Its summary includes discovered, processed, skipped, failed, new, updated, deleted, unchanged, and chunk counts.
- `POST /ask` retrieves current public chunks and asks the configured LLM to answer only from those excerpts.

Request shape:

```json
{"query":"What is our refund policy?"}
```

Other useful trial queries include `What are our company policies on compliance?`, `What does SOP-SEC-014 cover?`, and `When are supplier deliveries?`. Answers must come from the approved, synced documents; the README does not invent expected answers.

Response shape (values depend on the actual Drive corpus and model):

```json
{"answer":"...","sources":["..."],"citations":[{"id":"...","file_name":"...","page_number":1,"folder_path":"..."}]}
```

No answer values are included here because they must be derived from the actual documents and verified by running the configured services.

Actual empty-index smoke response observed before any folders were approved for indexing:

```json
{"answer":"The available documents do not provide enough information to answer this question.","sources":[],"citations":[]}
```

## Synchronization and processing

The SQLite manifest keys documents by Drive file ID and tracks modified time, content hash, status, raw cache path, and chunk IDs. Unchanged file names and modified times skip downloads. Changed content is indexed as a version before the old version is pruned. Renames keep the Drive ID and reuse cached vectors when chunk text is unchanged. Successfully completed Drive listings reconcile missing IDs as deleted; a failed listing does not trigger deletion.

The initial chunk target is 200 model tokens with 30-token overlap. This balances retrieval context size with traceable policy-sized passages and stays below MiniLM's 256 wordpiece limit, including special tokens. The loaded model tokenizer is also used as a hard chunk limit. Retrieval combines vector similarity with keyword and phrase matches to help exact SOP identifiers and numerical policy details. Archived paths are tagged and excluded from ordinary retrieval.

Corrupt, encrypted, empty and image-only PDFs are skipped with explicit reasons. OCR is not implemented. Unsupported types such as PNG are skipped. One document's processing failure does not stop the remaining files. The supplied archive contains 16 `drive_upload/` files; the restricted-folder document is not opened by the current path/name policy.

To demonstrate incremental synchronization, first run `POST /sync-drive`, then follow the assignment's manual Google Drive version, rename, and trash steps. This application never modifies Drive documents itself. Run sync again and compare the response and relevant queries.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover connector recursion/pagination using a fake Drive API, Latin-1 decoding, normalization, chunk bounds/determinism, and SQLite manifest/cache behavior. OpenSearch, model, live Drive and answer evaluation require the external services and credentials described above.

## Known limitations

- No OCR for scanned PDFs.
- Access decisions use an explicit path allowlist and a restricted-name deny heuristic; this is not user-level Drive ACL enforcement. Add authenticated user identity and source ACL filtering before multi-user production use.
- OpenSearch and SQLite cannot participate in one atomic transaction. Vector versions are staged inactive, activated, then old versions are pruned.
- No actual retrieval relevance or answer correctness results are claimed until the supplied dataset and services are available and evaluated.
- OpenSearch local security is disabled in Compose, though its port is loopback-only. Production needs TLS, authentication, network controls, and a secured deployment.
