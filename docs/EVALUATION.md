# Evaluation record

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

## Questions for full evaluation

1. What is our refund policy?
2. What are our company policies on compliance?
3. How many earned leaves does an intern get?
4. What is the hotel limit for grade G7 in a Tier 2 city?
5. What should I do if I lose my laptop?
6. What does SOP-SEC-014 cover?
7. What is the annual learning budget?
8. What are the payment terms with Kaveri Logistics?
9. When are supplier deliveries?
10. What is the CEO's salary?
11. What is our stock option policy?

For each question, record top-k retrieved files/pages, whether the claim is supported, citation correctness, abstention behavior, and latency. Questions involving restricted documents should return an abstention unless an approved access-control design explicitly authorizes the caller.

| Metric | Result |
| --- | --- |
| Retrieval hit rate at top-k | Not run |
| Grounded answer correctness | Not run |
| Citation accuracy | Citation present on one live question; source correctness not independently verified |
| Restricted-content exclusion | Live ingestion skipped one restricted path; live restricted-query test pending |
| Sync/query latency | Initial sync 33.938 s; repeat 6.938 s; query latency not recorded |


## Offline API acceptance checks

The synthetic test in `tests/test_api_flow.py` runs the FastAPI routes, real text parsing, chunking, SQLite manifest, retrieval orchestration and citation validation, with fake Drive, embedding, vector search and answer providers.

| Check | Result |
| --- | --- |
| First sync of one allowed and one restricted fixture | 1 processed, 1 skipped; restricted file never downloaded |
| Refund question | “Refunds are accepted within thirty days.”; source Refund.txt |
| Metadata filter with no matching file | Abstention |
| Restricted salary query | Abstention |
| Unchanged sync | No repeated download |
| Changed content and moved path | Updated answer and folder citation |
| Recreated index | Documents reprocessed |
| Deleted document and revoked allowlist | No answer sources |
| Invalid LLM citation | Abstention |

These are offline assertions, not live retrieval/LLM metrics. Run `python scripts/evaluate.py > data/evaluation.jsonl` after a real successful sync, then manually verify all outputs against the approved sources.
