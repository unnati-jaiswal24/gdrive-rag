"""Deterministic paragraph-aware chunking with a hard token-count guard."""

import hashlib
import re
from typing import Callable

from processing.parser import TextPage


def approximate_token_count(text: str) -> int:
    # Conservative word-plus-punctuation approximation used before the model loads.
    return max(1, len(re.findall(r"\w+|[^\w\s]", text))) if text else 0


def chunk_pages(
    pages: list[TextPage],
    *,
    doc_id: str,
    file_name: str,
    mime_type: str,
    folder_path: str,
    modified_time: str | None,
    content_hash: str,
    access_classification: str,
    duplicate_of: str | None = None,
    chunk_size: int = 200,
    overlap: int = 30,
    token_counter: Callable[[str], int] = approximate_token_count,
) -> list[dict]:
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk size must be positive and overlap smaller than chunk size")
    chunks: list[dict] = []
    for page in pages:
        text = page.text.strip()
        if not text:
            continue
        units = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n\s*\n", text) if part.strip()]
        current = ""
        page_chunks: list[str] = []
        for unit in units:
            candidate = f"{current}\n\n{unit}".strip() if current else unit
            if token_counter(candidate) <= chunk_size:
                current = candidate
                continue
            if current:
                page_chunks.append(current)
            if token_counter(unit) <= chunk_size:
                current = unit
                continue
            # Hard split long single paragraphs so no serialized input exceeds budget.
            words = unit.split()
            piece: list[str] = []
            for word in words:
                trial = " ".join((*piece, word))
                if token_counter(trial) <= chunk_size:
                    piece.append(word)
                else:
                    if piece:
                        page_chunks.append(" ".join(piece))
                    if token_counter(word) <= chunk_size:
                        piece = [word]
                    else:
                        piece = []
                        fragment = ""
                        for character in word:
                            candidate_fragment = fragment + character
                            if token_counter(candidate_fragment) <= chunk_size:
                                fragment = candidate_fragment
                            else:
                                if fragment:
                                    page_chunks.append(fragment)
                                fragment = character
                        if fragment:
                            piece = [fragment]
            current = " ".join(piece)
        if current:
            page_chunks.append(current)

        # Add overlap from the previous chunk only when it still fits the hard limit.
        for chunk_text in page_chunks:
            if chunks and overlap and chunks[-1]["page_number"] == page.page_number:
                prior_words = chunks[-1]["text"].split()[-overlap:]
                while prior_words:
                    overlap_text = " ".join(prior_words)
                    candidate = f"{overlap_text}\n{chunk_text}".strip()
                    if token_counter(overlap_text) <= overlap and token_counter(candidate) <= chunk_size:
                        chunk_text = candidate
                        break
                    prior_words.pop(0)
            index = len(chunks)
            chunk_id = hashlib.sha256(
                f"{doc_id}:{content_hash}:{index}:{chunk_text}".encode()
            ).hexdigest()
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "file_name": file_name,
                    "source": "gdrive",
                    "mime_type": mime_type,
                    "folder_path": folder_path,
                    "modified_time": modified_time,
                    "chunk_index": index,
                    "page_number": page.page_number,
                    "content_hash": content_hash,
                    "duplicate_of": duplicate_of,
                    "version_id": content_hash,
                    "active": False,
                    "archive_status": "archived"
                    if "archive" in f"{folder_path}/{file_name}".lower()
                    else "current",
                    "access_classification": access_classification,
                    "text": chunk_text,
                }
            )
    return chunks
