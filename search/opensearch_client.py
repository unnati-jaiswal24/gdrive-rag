"""OpenSearch vector index and deterministic chunk upsert helpers."""

from typing import Any

from core.config import (
    EMBEDDING_MODEL, OPENSEARCH_CA_CERTS, OPENSEARCH_INDEX, OPENSEARCH_PASSWORD,
    OPENSEARCH_URL, OPENSEARCH_USERNAME, REQUEST_TIMEOUT_SECONDS,
)
from embedding.encoder import EMBEDDING_DIMENSION


class OpenSearchStore:
    def __init__(
        self, url: str = OPENSEARCH_URL, index_name: str = OPENSEARCH_INDEX,
        timeout: int = REQUEST_TIMEOUT_SECONDS,
    ):
        try:
            from opensearchpy import OpenSearch
        except ImportError as exc:
            raise RuntimeError("opensearch-py is not installed") from exc
        self.index_name = index_name
        options = {
            "hosts": [url],
            "timeout": timeout,
            "max_retries": 2,
            "retry_on_timeout": True,
            "http_compress": True,
        }
        if OPENSEARCH_USERNAME:
            options["http_auth"] = (OPENSEARCH_USERNAME, OPENSEARCH_PASSWORD)
        if url.startswith("https://"):
            options["use_ssl"] = True
            options["verify_certs"] = True
            options["ssl_assert_hostname"] = True
            if OPENSEARCH_CA_CERTS:
                options["ca_certs"] = OPENSEARCH_CA_CERTS
        self.client = OpenSearch(
            **options,
        )

    def health(self) -> bool:
        return bool(self.client.ping())

    def ensure_index(self) -> bool:
        if self.client.indices.exists(index=self.index_name):
            return False
        body = {
            "settings": {"index": {"knn": True}},
            "mappings": {
                "properties": {
                    "chunk_id": {"type": "keyword"},
                    "doc_id": {"type": "keyword"},
                    "file_name": {"type": "keyword"},
                    "source": {"type": "keyword"},
                    "mime_type": {"type": "keyword"},
                    "folder_path": {"type": "keyword"},
                    "modified_time": {"type": "date", "ignore_malformed": True},
                    "chunk_index": {"type": "integer"},
                    "page_number": {"type": "integer"},
                    "content_hash": {"type": "keyword"},
                    "duplicate_of": {"type": "keyword"},
                    "embedding_model": {"type": "keyword"},
                    "version_id": {"type": "keyword"},
                    "active": {"type": "boolean"},
                    "archive_status": {"type": "keyword"},
                    "access_classification": {"type": "keyword"},
                    "text": {"type": "text"},
                    "embedding": {
                        "type": "knn_vector",
                        "dimension": EMBEDDING_DIMENSION,
                        "method": {
                            "name": "hnsw",
                            "space_type": "cosinesimil",
                            "engine": "lucene",
                        },
                    },
                }
            },
        }
        self.client.indices.create(index=self.index_name, body=body)
        return True

    def upsert_chunks(self, chunks: list[dict[str, Any]]) -> int:
        if not chunks:
            return 0
        try:
            from opensearchpy.helpers import bulk
        except ImportError as exc:
            raise RuntimeError("opensearch-py helpers are unavailable") from exc
        actions = [
            {
                "_op_type": "index",
                "_index": self.index_name,
                "_id": chunk["chunk_id"],
                "_source": chunk,
            }
            for chunk in chunks
        ]
        success, errors = bulk(self.client, actions, raise_on_error=False, refresh="wait_for")
        if errors:
            raise RuntimeError(f"OpenSearch rejected {len(errors)} chunk writes")
        return success

    def delete_stale_chunks(self, doc_id: str, active_chunk_ids: list[str]) -> int:
        query: dict[str, Any] = {"term": {"doc_id": doc_id}}
        if active_chunk_ids:
            query = {
                "bool": {
                    "filter": [{"term": {"doc_id": doc_id}}],
                    "must_not": [{"terms": {"chunk_id": active_chunk_ids}}],
                }
            }
        result = self.client.delete_by_query(
            index=self.index_name, body={"query": query}, conflicts="proceed", refresh=True
        )
        return int(result.get("deleted", 0))

    def activate_version(self, doc_id: str, version_id: str) -> int:
        result = self.client.update_by_query(
            index=self.index_name,
            body={
                "query": {"bool": {"filter": [
                    {"term": {"doc_id": doc_id}},
                    {"term": {"version_id": version_id}},
                ]}},
                "script": {"source": "ctx._source.active = true", "lang": "painless"},
            },
            refresh=True,
            conflicts="proceed",
        )
        updated = int(result.get("updated", 0))
        if updated == 0:
            raise RuntimeError("OpenSearch did not activate the indexed document version")
        self.client.delete_by_query(
            index=self.index_name,
            body={"query": {"bool": {"filter": [{"term": {"doc_id": doc_id}}],
                                         "must_not": [{"term": {"version_id": version_id}}]}}},
            conflicts="proceed",
            refresh=True,
        )
        return updated

    def delete_document(self, doc_id: str) -> int:
        result = self.client.delete_by_query(
            index=self.index_name,
            body={"query": {"term": {"doc_id": doc_id}}},
            conflicts="proceed",
            refresh=True,
        )
        return int(result.get("deleted", 0))

    def get_document_chunks(self, doc_id: str) -> list[dict[str, Any]]:
        response = self.client.search(
            index=self.index_name,
            body={"size": 10000, "query": {"term": {"doc_id": doc_id}}},
        )
        return [
            {"_id": hit["_id"], **hit.get("_source", {})}
            for hit in response.get("hits", {}).get("hits", [])
        ]

    def search(
        self, vector: list[float], *, query_text: str, top_k: int,
        filters: list[dict] | None = None,
    ) -> list[dict]:
        if not self.client.indices.exists(index=self.index_name):
            return []
        filter_query = [
            {"term": {"access_classification": "public"}},
            {"term": {"active": True}},
            {"term": {"archive_status": "current"}},
            {"term": {"embedding_model": EMBEDDING_MODEL}},
        ]
        if filters:
            filter_query.extend(filters)
        body = {
            "size": top_k,
            "_source": {"excludes": ["embedding"]},
            "query": {
                "bool": {
                    "filter": filter_query,
                    "should": [
                        {"knn": {"embedding": {
                            "vector": vector,
                            "k": top_k,
                            "filter": {"bool": {"filter": filter_query}},
                        }}},
                        {"multi_match": {
                            "query": query_text,
                            "fields": ["text^1.0", "file_name^1.5"],
                            "type": "best_fields",
                        }},
                        {"match_phrase": {"text": {"query": query_text, "boost": 1.2}}},
                    ],
                    "minimum_should_match": 1,
                }
            },
        }
        hits = self.client.search(index=self.index_name, body=body).get("hits", {}).get("hits", [])
        return [{**hit.get("_source", {}), "score": hit.get("_score")} for hit in hits]
