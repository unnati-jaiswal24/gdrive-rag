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
{"answer":"...","sources":["..."],"citations":[{"id":"chunk-id","doc_id":"drive-file-id","file_name":"...","page_number":1,"folder_path":"..."}]}
```

Actual company answer text and source identifiers are not published. The synthetic example below demonstrates the response format without exposing private data.

Actual empty-index smoke response observed before any folders were approved for indexing:

```json
{"answer":"The available documents do not provide enough information to answer this question.","sources":[],"citations":[]}
```

## Live trial results — 30 December 2026

Observed from the developer's local FastAPI responses after configuring the approved path allowlist:

| Metric | Initial indexing | Immediate repeat sync |
| --- | ---: | ---: |
| HTTP status | 200 | 200 |
| Documents discovered | 16 | 16 |
| Documents processed | 10 | 0 |
| Documents skipped | 6 | 6 |
| Documents failed | 0 | 0 |
| New documents | 10 | 0 |
| Unchanged documents | 0 | 10 |
| Chunks indexed in this run | 40 | 0 |
| Duration (seconds) | 33.938 | 6.938 |

The immediate repeat sync was approximately 4.89 times as fast (79.56% less elapsed time), with no unchanged documents re-embedded. This is a single observed comparison, not a benchmark.

The six skips were reported as one restricted path, one unsupported MIME type, one encrypted PDF, one corrupt/unreadable PDF, one scanned PDF requiring OCR, and one empty document.

A live `POST /ask` compliance-policy question returned a nonempty answer, one source filename and one chunk-level citation referencing the Policies folder. The original policy text and Drive/chunk identifiers are omitted from this public repository. This verifies end-to-end execution and citation presence, not factual accuracy against the original source.

## Synchronization and processing

The SQLite manifest keys documents by Drive file ID and tracks modified time, content hash, status, raw cache path, and chunk IDs. Unchanged file names, modified times, MIME types, folder paths and pipeline settings skip downloads. A recreated index forces ingestion again; changed model or chunk settings trigger reprocessing. Changed content or metadata is indexed as a distinct, inactive version, made search-visible, activated, then the old version is pruned. Renames keep the Drive ID and reuse cached vectors when chunk text is unchanged. Successfully completed Drive listings reconcile missing IDs as deleted; a failed listing does not trigger deletion.

The initial chunk target is 200 model tokens with 30-token overlap. This balances retrieval context size with traceable policy-sized passages and stays below MiniLM's 256 wordpiece limit, including special tokens. The loaded model tokenizer is also used as a hard chunk limit. Retrieval combines vector similarity with keyword and phrase matches to help exact SOP identifiers and numerical policy details. Archived paths are tagged and excluded from ordinary retrieval.

Corrupt, encrypted, empty and image-only PDFs are skipped with explicit reasons. OCR is not implemented. Unsupported types such as PNG are skipped. One document's processing failure does not stop the remaining files. The supplied archive contains 16 `drive_upload/` files; the restricted-folder document is not opened by the current path/name policy.

To demonstrate incremental synchronization, first run `POST /sync-drive`, then follow the assignment's manual Google Drive version, rename, and trash steps. This application never modifies Drive documents itself. Run sync again and compare the response and relevant queries.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover connector recursion/pagination, parsing, chunk boundaries, SQLite state and cache, search refresh, and API-level ingestion/query/update/move/deletion and failure recovery with test doubles for Drive, embeddings, OpenSearch and the LLM. The API test uses a **synthetic** policy, not the actual company data:

```json
{"query":"What is our refund policy?"}
```
```json
{"answer":"Refunds are accepted within thirty days.","sources":["Refund.txt"]}
```

This shows the answer and sources fields asserted by the offline API test (citation metadata is omitted here). It is not a real company policy or live model output.

### Live acceptance test

Once the owner-approved paths and dependencies are configured, run:

```bash
curl -sS http://127.0.0.1:8000/health
curl -sS -X POST http://127.0.0.1:8000/sync-drive
curl -sS -X POST http://127.0.0.1:8000/ask \
  -H 'Content-Type: application/json' \
  -d '{"query":"What is our refund policy?"}'
python scripts/evaluate.py > data/evaluation.jsonl
```

Require a nonzero indexed chunk count and inspect the actual answers and citations against the approved documents. The evaluation script records responses and latency for 11 assignment questions; it does not score factual correctness automatically. Keep the output private and do not commit company data. Repeat sync to verify unchanged counts, then perform the approved rename/update/trash tests. See [evaluation record](docs/EVALUATION.md).

## Known limitations

- No OCR for scanned PDFs.
- API requests execute in FastAPI’s thread pool; ingestion is sequential with batched embeddings and a single-process sync lock, not a distributed async job queue. Run one API worker for this local trial.
- Retrieval rechecks the current configured path allowlist before sending context to the LLM. Changes in Drive permissions or document locations require another successful sync; the app does not implement caller-specific ACLs. Citation checking validates source IDs, not factual entailment.
- Access decisions use an explicit path allowlist and a restricted-name deny heuristic; this is not user-level Drive ACL enforcement. Add authenticated user identity and source ACL filtering before multi-user production use.
- OpenSearch and SQLite cannot participate in one atomic transaction. Vector versions are staged inactive, activated, then old versions are pruned.
- A live answer and citation have been observed; full question-level relevance, factual correctness, restricted-query behavior and live update/rename/delete verification remain pending.
- OpenSearch local security is disabled in Compose, though its port is loopback-only. Production needs TLS, authentication, network controls, and a secured deployment.
