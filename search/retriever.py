"""Query embedding and filtered OpenSearch retrieval."""

from core.config import TOP_K
from core.access import denial_reason
from embedding.encoder import get_encoder
from search.opensearch_client import OpenSearchStore


class Retriever:
    def __init__(self, store=None, encoder=None):
        self.store = store or OpenSearchStore()
        self.encoder = encoder or get_encoder()

    def retrieve(
        self, query: str, *, top_k: int = TOP_K, file_name: str | None = None,
        mime_type: str | None = None, folder: str | None = None,
    ) -> list[dict]:
        query = query.strip()
        if not query or len(query) > 4000:
            raise ValueError("Query must contain 1 to 4000 characters")
        filters = []
        if file_name:
            filters.append({"term": {"file_name": file_name}})
        if mime_type:
            filters.append({"term": {"mime_type": mime_type}})
        if folder:
            filters.append({"term": {"folder_path": folder.strip("/")}})
        vector = self.encoder.encode([query])[0]
        hits = self.store.search(
            vector, query_text=query, top_k=top_k, filters=filters
        )
        # Suppress near-duplicate overlapping chunks from the same document.
        selected: list[dict] = []
        for hit in hits:
            if denial_reason(f"{hit.get('folder_path', '')}/{hit.get('file_name', '')}"):
                continue
            words = set(hit.get("text", "").lower().split())
            duplicate = any(
                prior.get("doc_id") == hit.get("doc_id")
                and len(words & set(prior.get("text", "").lower().split())) / max(1, len(words | set(prior.get("text", "").lower().split()))) > 0.8
                for prior in selected
            )
            if not duplicate:
                selected.append(hit)
        return selected
