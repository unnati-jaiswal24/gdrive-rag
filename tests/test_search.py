import unittest

from search.retriever import Retriever


class RetrieverTests(unittest.TestCase):
    def test_passes_query_text_to_hybrid_search(self):
        class Encoder:
            def encode(self, texts): return [[0.0] * 384]

        class Store:
            def search(self, vector, *, query_text, top_k, filters=None):
                self.received = (query_text, top_k, filters)
                return []

        store = Store()
        retriever = Retriever(store=store, encoder=Encoder())
        self.assertEqual(retriever.retrieve("SOP-SEC-014", top_k=3), [])
        self.assertEqual(store.received, ("SOP-SEC-014", 3, []))


if __name__ == "__main__":
    unittest.main()
