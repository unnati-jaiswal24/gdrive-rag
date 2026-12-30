"""Lazy SentenceTransformers encoder shared by document and query paths."""

from functools import lru_cache
from threading import Lock

from core.config import EMBEDDING_BATCH_SIZE, EMBEDDING_MODEL

EMBEDDING_DIMENSION = 384


class EmbeddingError(RuntimeError):
    pass


class Encoder:
    def __init__(self, model_name: str = EMBEDDING_MODEL, batch_size: int = EMBEDDING_BATCH_SIZE):
        self.model_name = model_name
        self.batch_size = batch_size
        self._model = None
        self._load_lock = Lock()

    @property
    def model(self):
        with self._load_lock:
            if self._model is None:
                try:
                    from sentence_transformers import SentenceTransformer
                except ImportError as exc:
                    raise EmbeddingError("sentence-transformers is not installed") from exc
                model = SentenceTransformer(self.model_name)
                if model.get_embedding_dimension() != EMBEDDING_DIMENSION:
                    raise EmbeddingError("Configured embedding model must produce 384 dimensions")
                model.max_seq_length = min(256, int(model.max_seq_length))
                self._model = model
        return self._model

    def token_count(self, text: str) -> int:
        return len(self.model.tokenizer(text, add_special_tokens=True, truncation=False)["input_ids"])

    def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        for text in texts:
            if self.token_count(text) > self.model.max_seq_length:
                raise EmbeddingError("Embedding input exceeds the model token limit")
        values = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        result = values.tolist()
        if any(len(vector) != EMBEDDING_DIMENSION for vector in result):
            raise EmbeddingError("Embedding dimension validation failed")
        return result


@lru_cache(maxsize=4)
def get_encoder(model_name: str = EMBEDDING_MODEL, batch_size: int = EMBEDDING_BATCH_SIZE) -> Encoder:
    """Return a process-wide encoder so the model is loaded only once."""
    return Encoder(model_name=model_name, batch_size=batch_size)
