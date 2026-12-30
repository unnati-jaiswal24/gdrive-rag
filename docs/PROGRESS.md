# Implementation progress

## Completed in repository

- Google Drive read-only service account connector with recursive, paginated listing and PDF/TXT download plus Google Docs text export.
- Text extraction, conservative cleaning, page-aware chunking with model-token bounds, and deterministic chunk metadata.
- Lazy SentenceTransformers encoder and OpenSearch k-NN index/retrieval modules.
- SQLite document manifest and embedding cache; incremental sync, staged vector versions, deletion reconciliation after successful listing, and restricted-path default deny.
- FastAPI `/health`, `/drive/files`, `/sync-drive`, and `/ask` routes with request/response schemas.
- Ollama and OpenAI-compatible answer generation with grounded context instructions and source ID validation.
- Docker/Compose files, setup docs, decisions, progress, and unit tests.

## Initial verification (historical)

`python -m compileall -q .` passed. `python -m unittest discover -s tests -v` passed all 9 tests: Drive pagination/recursion and MIME types, Latin-1 and DOCX extraction, cleaning, deterministic bounded chunks including pathological long tokens, SQLite manifest/cache, mocked first/unchanged/deleted sync behavior, and hybrid query forwarding. FastAPI OpenAPI contains `/health`, `/drive/files`, `/sync-drive`, and `/ask`.

Live verification succeeded for the service-account connector (16 Drive files discovered), OpenSearch 2.17.1 (green one-node cluster), embedding model load, and Ollama health configuration. The local `/health` endpoint returned `ready: true`. A test `/ask` returned HTTP 200 with an abstention because the index has no approved documents. A real `/sync-drive` returned 200 with 16 discovered, 16 skipped, 0 failed, and 0 chunks indexed because `PUBLIC_PATH_PREFIXES` is unset. No sample-question answer evaluation is claimed.

## Supplied local dataset check

The 16 files under the archive's `drive_upload/` directory were extracted into ignored `data/sample/`; the archive README and `sync_changes/` content were not executed. The project `.env` credential path was corrected to `./secrets/credentials.json`. Local parsing (without opening the restricted file) extracted text from 10 files, identified 1 empty document, 1 unsupported PNG, 1 corrupt PDF, 1 encrypted PDF, and 1 scanned PDF needing OCR. The `Restricted/` document was not opened. Initially the allowlist was unset; the subsequent local trial configured it.

## Remaining acceptance checks

1. Run the 11 sample questions and verify answer support, citations, abstention and restricted-query behavior against the authorized originals.
2. Perform the approved Drive update/rename/trash demonstration manually, then sync again. This app does not modify Drive files.
3. Keep evaluation transcripts, company documents and credentials outside the public repository.
4. Dedicated async ingestion and deployment are optional and not implemented.


## Hardening and offline acceptance verification

- Added shared access policy checks at retrieval time, page-level chunk citations, refusal to return uncited answers, and safer LLM JSON validation.
- Fixed search visibility before version activation; reprocess when the index is recreated, metadata changes, or model/chunk configuration changes. Failed indexing is purged and marked for retry.
- Added 9 API/regression tests (18 tests total passing), including an offline fixture covering sync, question answering, filtering, updates, moves, index recreation, revocation and deletion.
- Added a live evaluation runner for the 11 questions. The offline verification workspace had no live credentials or services; the subsequent developer-local trial results are recorded below.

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

See [EVALUATION.md](EVALUATION.md) for the remaining evaluation plan.
