# Architecture

```mermaid
flowchart LR
  Drive[Google Drive v3] --> Sync[SyncService]
  Sync --> Raw[data/raw]
  Sync --> Parse[Parser and Cleaner]
  Parse --> Chunk[Paragraph-aware Chunker]
  Chunk --> Embed[SentenceTransformers]
  Embed --> Cache[(SQLite embedding cache)]
  Embed --> OS[(OpenSearch k-NN index)]
  Sync --> Manifest[(SQLite sync manifest)]
  User[API client] --> Ask[POST /ask]
  Ask --> Retriever[Retriever]
  Retriever --> Embed
  Retriever --> OS
  Retriever --> LLM[Ollama or OpenAI-compatible LLM]
  LLM --> Ask
```

`connectors` owns Drive API authentication, recursive listing, download and native Google Docs export. `processing` extracts, normalizes and chunks text. `embedding` loads the selected model lazily and reuses it. `search` owns index mapping, upserts, cleanup, and filtered vector search. `storage` owns the persistent manifest and embedding cache. `services` orchestrates synchronization and grounded answer generation. `api` validates requests and maps internal errors to safe HTTP responses.

The first sync only removes stale indexed chunks after a complete successful Drive listing. A changed document is written as an inactive content-and-metadata version, then activated and older versions are pruned. The SQLite manifest is updated after indexing succeeds. File IDs remain the stable document identity; local paths are hashed and content-versioned to avoid unsafe names and collisions.

Retrieval always filters for `access_classification=public`, active chunks, and current (non-archived) documents. `PUBLIC_PATH_PREFIXES` is an explicit owner-controlled allowlist. With no configured prefixes, ingestion is default-deny. Filenames or paths containing `restricted`, `compensation`, `salary`, `payroll`, or `confidential` remain denied even if a prefix is allowed. This is a conservative path policy, not a replacement for end-user identity and authorization.

Retrieval rechecks the configured allowlist on returned hits and passes only permitted chunks to the answer model. Citations identify chunks and include the document ID and page, if known. Responses without a valid source ID abstain.
