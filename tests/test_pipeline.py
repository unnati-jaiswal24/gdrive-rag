import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch
from pathlib import Path

from processing.chunker import chunk_pages
from processing.cleaner import clean_text
from processing.parser import TextPage, extract_text
from processing.chunker import approximate_token_count
from services.sync_service import SyncService
from storage.sync_state import SyncState


class ProcessingTests(unittest.TestCase):
    def test_latin1_text_decodes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latin.txt"
            path.write_bytes("caf\xe9".encode("latin-1"))
            pages = extract_text(path, "text/plain")
            self.assertEqual(pages[0].text, "café")

    def test_docx_text_is_extracted_without_optional_framework(self):
        document_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>SOP-SEC-014</w:t></w:r></w:p>
          <w:p><w:r><w:t>Keep the paragraphs.</w:t></w:r></w:p></w:body>
        </w:document>'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.docx"
            with ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", document_xml)
            pages = extract_text(path, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
            self.assertIn("SOP-SEC-014", pages[0].text)
            self.assertIn("Keep the paragraphs.", pages[0].text)

    def test_cleaner_preserves_paragraphs_and_identifiers(self):
        self.assertEqual(clean_text("SOP-SEC-014\t  applies.\n\n  Keep  30 days."), "SOP-SEC-014 applies.\n\nKeep 30 days.")

    def test_chunker_is_deterministic_and_bounded(self):
        pages = [TextPage(" ".join(f"token{i}" for i in range(410)), 3)]
        count = lambda value: len(value.split())
        first = chunk_pages(
            pages, doc_id="id", file_name="a.txt", mime_type="text/plain",
            folder_path="Policies", modified_time=None, content_hash="hash",
            access_classification="public", chunk_size=200, overlap=30,
            token_counter=count,
        )
        second = chunk_pages(
            pages, doc_id="id", file_name="a.txt", mime_type="text/plain",
            folder_path="Policies", modified_time=None, content_hash="hash",
            access_classification="public", chunk_size=200, overlap=30,
            token_counter=count,
        )
        self.assertEqual([c["chunk_id"] for c in first], [c["chunk_id"] for c in second])
        self.assertTrue(all(count(c["text"]) <= 200 for c in first))
        self.assertTrue(all(c["page_number"] == 3 for c in first))

    def test_chunker_splits_pathological_long_token(self):
        chunks = chunk_pages(
            [TextPage("x" * 55)], doc_id="id", file_name="a.txt",
            mime_type="text/plain", folder_path="Policies", modified_time=None,
            content_hash="hash", access_classification="public",
            chunk_size=10, overlap=0, token_counter=len,
        )
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk["text"]) <= 10 for chunk in chunks))


class StateTests(unittest.TestCase):
    def test_manifest_and_embedding_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            state = SyncState(Path(directory) / "state.sqlite3")
            state.save(file_id="id", file_name="old.txt", modified_time="t", content_hash="h", status="indexed", chunk_ids=["c"])
            self.assertEqual(state.get("id")["file_name"], "old.txt")
            state.save_embeddings({"cache": [0.1, 0.2]})
            self.assertEqual(state.get_embeddings(["cache"])["cache"], [0.1, 0.2])
            state.mark_deleted("id")
            self.assertIsNone(state.get("id"))


class SyncTests(unittest.TestCase):
    def test_first_sync_then_unchanged_then_delete(self):
        class Drive:
            files = [{
                "id": "drive-id", "name": "Refund.txt", "mimeType": "text/plain",
                "modifiedTime": "2026-01-01T00:00:00Z", "path": "/Policies/Refund.txt",
            }]
            downloads = 0
            def list_files(self, _folder_id): return list(self.files)
            def download_file(self, _metadata):
                self.downloads += 1
                return b"Refunds are accepted within thirty days."

        class Encoder:
            def token_count(self, text): return approximate_token_count(text)
            def encode(self, texts): return [[0.0] * 384 for _ in texts]

        class Store:
            def __init__(self): self.docs = set()
            def ensure_index(self): pass
            def upsert_chunks(self, chunks): self.docs.add(chunks[0]["doc_id"]); return len(chunks)
            def activate_version(self, _doc_id, _version): return 1
            def delete_document(self, doc_id): self.docs.discard(doc_id); return 1

        with tempfile.TemporaryDirectory() as directory:
            drive, store = Drive(), Store()
            service = SyncService(drive=drive, store=store, encoder=Encoder(), state=SyncState(Path(directory) / "state.db"))
            service.raw_dir = Path(directory) / "raw"
            with patch("services.sync_service.validate_drive_config"), patch("services.sync_service.PUBLIC_PATH_PREFIXES", ("Policies",)):
                first = service.sync()
                second = service.sync()
                self.assertEqual(first["new_documents"], 1)
                self.assertEqual(first["chunks_indexed"], 1)
                self.assertEqual(second["unchanged_documents"], 1)
                self.assertEqual(drive.downloads, 1)
                drive.files = []
                third = service.sync()
                self.assertEqual(third["deleted_documents"], 1)
                self.assertFalse(store.docs)


if __name__ == "__main__":
    unittest.main()
