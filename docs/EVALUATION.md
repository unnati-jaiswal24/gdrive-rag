# Evaluation record

No sample-question answers or retrieval metrics are recorded yet. Live Drive discovery returned 16 files; OpenSearch and the embedding model are running. The real sync skipped all 16 because the public path allowlist is intentionally empty, so there are no indexed source documents to evaluate. A harmless `/ask` smoke test returned an abstention with an empty source list, as expected.

The supplied archive contains 16 `drive_upload/` files. Local parsing extracted text from 10 files; identified one empty text file, one unsupported image, one corrupt PDF, one encrypted PDF, and one scanned PDF without embedded text; and did not open the restricted-folder document. No question-level answer or retrieval metric has been evaluated.

## Questions to evaluate after first successful sync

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
| Citation accuracy | Not run |
| Restricted-content exclusion | Not run against live index |
| Sync/query latency | Not run |
