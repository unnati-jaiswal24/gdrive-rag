"""Offline API integration tests; external providers use explicit test doubles."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient

from main import app
from processing.chunker import approximate_token_count, chunk_pages
from processing.parser import TextPage
from search.opensearch_client import OpenSearchStore
from search.retriever import Retriever
from services.llm_service import LLMService, LLMError
from services.rag_service import RAGService, ABSTENTION
from services.sync_service import SyncService
from storage.sync_state import SyncState


class FakeDrive:
    def __init__(self):
        self.files = [
            {"id": "refund", "name": "Refund.txt", "mimeType": "text/plain",
             "modifiedTime": "t1", "path": "/Policies/Refund.txt"},
            {"id": "private", "name": "Salary.txt", "mimeType": "text/plain",
             "modifiedTime": "t1", "path": "/Restricted/Salary.txt"},
        ]
        self.downloads = []
        self.text = b"Refunds are accepted within thirty days."

    def list_files(self, folder):
        return list(self.files)

    def download_file(self, metadata):
        self.downloads.append(metadata["id"])
        assert metadata["id"] != "private"
        return self.text


class FakeEncoder:
    def token_count(self, text):
        return approximate_token_count(text)

    def encode(self, texts):
        return [[0.1] * 384 for _ in texts]


class FakeStore:
    def __init__(self):
        self.chunks = {}
        self.created = True

    def ensure_index(self):
        created, self.created = self.created, False
        return created

    def upsert_chunks(self, chunks):
        self.chunks.update({c["chunk_id"]: dict(c) for c in chunks})
        return len(chunks)

    def activate_version(self, doc_id, version_id):
        for key, chunk in list(self.chunks.items()):
            if chunk["doc_id"] == doc_id:
                if chunk["version_id"] == version_id:
                    chunk["active"] = True
                else:
                    del self.chunks[key]

    def delete_document(self, doc_id):
        self.chunks = {k: c for k, c in self.chunks.items() if c["doc_id"] != doc_id}

    def search(self, vector, *, query_text, top_k, filters):
        return [
            c for c in self.chunks.values()
            if c["active"] and c["archive_status"] == "current"
            and all(c.get(k) == v for f in filters for k, v in f["term"].items())
        ][:top_k]


class FakeLLM:
    def answer(self, question, context, allowed_ids):
        # A test double, not a real model or a retrieval quality measurement.
        lines = [line for line in context.splitlines() if line.startswith("Refunds")]
        if "refund" in question.lower() and lines:
            return {"answer": lines[0], "source_ids": allowed_ids[:1]}
        return {"answer": ABSTENTION, "source_ids": []}


class APIFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.drive, self.store, self.encoder = FakeDrive(), FakeStore(), FakeEncoder()
        root = Path(self.temp.name)
        self.sync = SyncService(self.drive, self.store, self.encoder, SyncState(root / "state.sqlite3"))
        self.sync.raw_dir = root / "raw"
        self.rag = RAGService(Retriever(self.store, self.encoder), FakeLLM())
        for target, value in [
            ("api.routes._sync_service", lambda: self.sync),
            ("api.routes._rag_service", lambda: self.rag),
            ("services.sync_service.validate_drive_config", lambda: None),
            ("services.sync_service.PUBLIC_PATH_PREFIXES", ("Policies",)),
            ("core.access.PUBLIC_PATH_PREFIXES", ("Policies",)),
        ]:
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def sync_now(self):
        response = self.client.post("/sync-drive")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def ask(self, **kwargs):
        response = self.client.post("/ask", json={"query": "What is our refund policy?", **kwargs})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_ingest_query_filter_abstain_update_move_rebuild_delete(self):
        first = self.sync_now()
        self.assertEqual(first["documents_processed"], 1)
        self.assertEqual(first["documents_skipped"], 1)
        self.assertEqual(self.drive.downloads, ["refund"])
        answer = self.ask()
        self.assertEqual(answer["answer"], "Refunds are accepted within thirty days.")
        self.assertEqual(answer["sources"], ["Refund.txt"])
        self.assertEqual(answer["citations"][0]["doc_id"], "refund")
        self.assertEqual(self.ask(file_name="missing.txt")["answer"], ABSTENTION)
        self.assertEqual(self.ask(query="What is the CEO's salary?")["sources"], [])
        self.assertEqual(self.sync_now()["unchanged_documents"], 1)
        self.assertEqual(self.drive.downloads, ["refund"])
        self.drive.text = b"Refunds are accepted within fourteen days."
        self.drive.files[0]["modifiedTime"] = "t2"
        self.assertEqual(self.sync_now()["updated_documents"], 1)
        self.assertEqual(self.ask()["answer"], self.drive.text.decode())
        self.drive.files[0]["path"] = "/Policies/New/Refund.txt"
        self.assertEqual(self.sync_now()["updated_documents"], 1)
        self.assertEqual(self.ask()["citations"][0]["folder_path"], "/Policies/New")
        self.store.chunks.clear()
        self.store.created = True
        self.assertEqual(self.sync_now()["documents_processed"], 1)
        self.assertEqual(self.ask()["sources"], ["Refund.txt"])
        self.drive.files = []
        self.assertEqual(self.sync_now()["deleted_documents"], 2)
        self.assertEqual(self.ask()["sources"], [])

    def test_revoked_allowlist_blocks_existing_index(self):
        self.sync_now()
        with patch("core.access.PUBLIC_PATH_PREFIXES", ()):
            self.assertEqual(self.ask()["answer"], ABSTENTION)

    def test_invalid_citation_cannot_produce_answer(self):
        self.sync_now()
        self.rag.llm = Mock()
        self.rag.llm.answer.return_value = {"answer": "Unsupported claim", "source_ids": ["invented"]}
        self.assertEqual(self.ask()["answer"], ABSTENTION)

    def test_invalid_api_query(self):
        self.assertEqual(self.client.post("/ask", json={"query": " "}).status_code, 422)

    def test_failed_index_is_retried(self):
        self.sync_now()
        self.drive.files[0]["modifiedTime"] = "t2"
        with patch.object(self.store, "activate_version", side_effect=RuntimeError("test failure")):
            self.assertEqual(self.sync_now()["documents_failed"], 1)
        self.assertEqual(self.ask()["sources"], [])
        self.assertEqual(self.sync_now()["documents_processed"], 1)


class RegressionTests(unittest.TestCase):
    def test_page_citations_use_chunk_ids(self):
        hits = [
            {"chunk_id": "c1", "doc_id": "doc", "file_name": "policy.pdf", "page_number": 1, "text": "First page"},
            {"chunk_id": "c2", "doc_id": "doc", "file_name": "policy.pdf", "page_number": 2, "text": "Refund policy"},
        ]
        retriever, llm = Mock(), Mock()
        retriever.retrieve.return_value = hits
        llm.answer.return_value = {"answer": "Refund policy", "source_ids": ["c2"]}
        result = RAGService(retriever, llm).ask("Refund?")
        self.assertEqual(result["citations"][0]["page_number"], 2)

    def test_page_overlap_does_not_cross_citation_boundary(self):
        chunks = chunk_pages([TextPage("First page.", 1), TextPage("Second page.", 2)],
            doc_id="doc", file_name="policy.pdf", mime_type="application/pdf",
            folder_path="Policies", modified_time=None, content_hash="abc",
            access_classification="public", chunk_size=20, overlap=5)
        self.assertNotIn("First page", chunks[1]["text"])

    def test_bulk_waits_for_search_visibility(self):
        store = OpenSearchStore.__new__(OpenSearchStore)
        store.client, store.index_name = Mock(), "test"
        with patch("opensearchpy.helpers.bulk", return_value=(1, [])) as bulk:
            store.upsert_chunks([{"chunk_id": "abc"}])
            self.assertEqual(bulk.call_args.kwargs["refresh"], "wait_for")

    def test_llm_malformed_json_shape(self):
        with patch("services.llm_service.LLM_PROVIDER", "ollama"), patch("services.llm_service.requests.post") as post:
            post.return_value.json.return_value = {"message": {"content": "[]"}}
            with self.assertRaises(LLMError):
                LLMService().answer("q", "context", ["id"])
