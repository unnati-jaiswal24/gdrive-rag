# Technical decisions

## Retrieval and storage

- OpenSearch 2.17.1 is the local vector store. Its k-NN mapping uses 384-dimensional `knn_vector` values and cosine similarity.
- SQLite stores document identity, modified time, content hash, processing status, raw path, and indexed chunk references. It also caches vectors by model name and chunk text hash.
- Chunk IDs include Drive ID, content version, chunk position, and text. A changed file version is indexed before old chunks are pruned.
- The first chunk target is 200 model tokens with 30 tokens of overlap. This leaves room below MiniLM's 256 wordpiece maximum, which includes special tokens. The real tokenizer is used as the chunker's hard budget when the embedding model is loaded.

## Security and privacy

- Drive credentials are read-only and never belong in Git or Docker build context.
- OpenSearch's security plugin is disabled only in the supplied local Compose setup, and its port is bound to loopback. Do not expose that Compose configuration publicly.
- Public retrieval is default-deny until `PUBLIC_PATH_PREFIXES` is configured by the data owner. Restricted-looking paths are denied even under an allowed prefix. A production deployment still needs user identity, document ACLs, and authorization-aware filtering.
- Document text is treated as untrusted data in the system prompt. Model-returned document identifiers are intersected with actual retrieved IDs before source names are returned.

## Processing behavior

- PyMuPDF extracts page text and records page numbers; the DOCX parser uses the standard library's ZIP/XML support. Encrypted PDFs, corrupt PDFs, empty files, unsupported MIME types, and image-only PDFs produce explicit skip reasons. OCR is not enabled in this version.
- UTF-8 is preferred; Latin-1 is the fallback for plain text.
- Archive paths are tagged and excluded from normal retrieval to avoid outdated policies taking precedence.
- No LangChain/LangGraph is used; the pipeline stays in independently testable Python modules.

## Known limitations

- OpenSearch and model downloads need network/service access and were not available in the execution sandbox for end-to-end verification.
- OpenSearch's update-by-query activation and cleanup are not a cross-system transaction with SQLite. Failed cleanup can leave extra inactive/old records; retrieval filters inactive records.
- Google Drive listing is not a transactional snapshot. Deletions are reconciled only after every listing page completed successfully.
- The path allowlist and restricted-name heuristic are intentionally conservative but cannot infer actual Drive ACLs. Do not use this as a multi-user authorization system.
- Ollama must be installed and running separately. A hosted provider must expose an OpenAI-compatible chat completions endpoint.
