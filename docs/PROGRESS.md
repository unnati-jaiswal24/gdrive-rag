# Implementation progress

## Completed in repository

- Google Drive read-only service account connector with recursive, paginated listing and PDF/TXT download plus Google Docs text export.
- Text extraction, conservative cleaning, page-aware chunking with model-token bounds, and deterministic chunk metadata.
- Lazy SentenceTransformers encoder and OpenSearch k-NN index/retrieval modules.
- SQLite document manifest and embedding cache; incremental sync, staged vector versions, deletion reconciliation after successful listing, and restricted-path default deny.
- FastAPI `/health`, `/drive/files`, `/sync-drive`, and `/ask` routes with request/response schemas.
- Ollama and OpenAI-compatible answer generation with grounded context instructions and source ID validation.
- Docker/Compose files, setup docs, decisions, progress, and unit tests.

## Verification status

`python -m compileall -q .` passed. `python -m unittest discover -s tests -v` passed all 9 tests: Drive pagination/recursion and MIME types, Latin-1 and DOCX extraction, cleaning, deterministic bounded chunks including pathological long tokens, SQLite manifest/cache, mocked first/unchanged/deleted sync behavior, and hybrid query forwarding. FastAPI OpenAPI contains `/health`, `/drive/files`, `/sync-drive`, and `/ask`.

Live verification succeeded for the service-account connector (16 Drive files discovered), OpenSearch 2.17.1 (green one-node cluster), embedding model load, and Ollama health configuration. The local `/health` endpoint returned `ready: true`. A test `/ask` returned HTTP 200 with an abstention because the index has no approved documents. A real `/sync-drive` returned 200 with 16 discovered, 16 skipped, 0 failed, and 0 chunks indexed because `PUBLIC_PATH_PREFIXES` is unset. No sample-question answer evaluation is claimed.

## Supplied local dataset check

The 16 files under the archive's `drive_upload/` directory were extracted into ignored `data/sample/`; the archive README and `sync_changes/` content were not executed. The project `.env` credential path was corrected to `./secrets/credentials.json`. Local parsing (without opening the restricted file) extracted text from 10 files, identified 1 empty document, 1 unsupported PNG, 1 corrupt PDF, 1 encrypted PDF, and 1 scanned PDF needing OCR. The `Restricted/` document was not opened. The `PUBLIC_PATH_PREFIXES` allowlist remains unset, so real sync denies all documents until the data owner approves exact public paths.

## Remaining setup

1. Configure `PUBLIC_PATH_PREFIXES` with data-owner-approved paths; empty is intentionally deny-all.
2. Install project requirements and start OpenSearch 2.17.1.
3. Start Ollama with a downloaded model or configure a hosted compatible endpoint.
4. Run the test suite, then `POST /sync-drive`; resolve any individual document failures.
5. Run the 11 sample questions and record retrieval/citation correctness in `EVALUATION.md`.
6. Perform the assignment's Drive version/rename/trash demonstration manually, then sync again. This app does not modify Drive files.


## Hardening and offline acceptance verification

- Added shared access policy checks at retrieval time, page-level chunk citations, refusal to return uncited answers, and safer LLM JSON validation.
- Fixed search visibility before version activation; reprocess when the index is recreated, metadata changes, or model/chunk configuration changes. Failed indexing is purged and marked for retry.
- Added 9 API/regression tests (18 tests total passing), including an offline fixture covering sync, question answering, filtering, updates, moves, index recreation, revocation and deletion.
- Added a live evaluation runner for the 11 questions. Real credentials, owner-approved paths, live OpenSearch and models were unavailable in the verification workspace; no new live answers or metrics are claimed.
