"""Bounded retrieval context and citation validation."""

from core.config import TOP_K
from search.retriever import Retriever
from services.llm_service import LLMService

MAX_CONTEXT_CHARS = 16000
ABSTENTION = "The available documents do not provide enough information to answer this question."


def abstain() -> dict:
    return {"answer": ABSTENTION, "sources": [], "citations": []}


class RAGService:
    def __init__(self, retriever=None, llm=None):
        self.retriever = retriever or Retriever()
        self.llm = llm or LLMService()

    def ask(
        self, query: str, *, top_k: int = TOP_K, file_name: str | None = None,
        mime_type: str | None = None, folder: str | None = None,
    ) -> dict:
        hits = self.retriever.retrieve(
            query, top_k=top_k, file_name=file_name,
            mime_type=mime_type, folder=folder,
        )
        if not hits:
            return abstain()
        parts: list[str] = []
        source_by_id: dict[str, dict] = {}
        used = 0
        for hit in hits:
            source_id = hit["chunk_id"]
            text = hit["text"]
            block = f"[source_id={source_id}; file={hit['file_name']}; page={hit.get('page_number') or 'n/a'}]\n{text}"
            if used + len(block) + 7 > MAX_CONTEXT_CHARS:
                continue
            parts.append(block)
            used += len(block) + 7
            source_by_id.setdefault(source_id, {
                "id": source_id,
                "doc_id": hit["doc_id"],
                "file_name": hit["file_name"],
                "page_number": hit.get("page_number"),
                "folder_path": hit.get("folder_path", ""),
            })
        if not parts:
            return abstain()
        generated = self.llm.answer(query, "\n\n---\n\n".join(parts), list(source_by_id))
        cited = [source_by_id[source_id] for source_id in generated["source_ids"] if source_id in source_by_id]
        if not cited:
            return abstain()
        return {
            "answer": generated["answer"],
            "sources": list(dict.fromkeys(source["file_name"] for source in cited)),
            "citations": cited,
        }
