import hashlib
import json
import math
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI


PROJECT_ROOT = Path(__file__).resolve().parent.parent
COMPANY_KNOWLEDGE_PATH = PROJECT_ROOT / "knowledge" / "company.txt"
EMBEDDINGS_PATH = PROJECT_ROOT / "knowledge" / "embeddings.json"
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 256
TOP_K = 2
MIN_SIMILARITY = 0.35


def load_company_knowledge() -> str:
    """Load the company's plain-text knowledge."""
    return COMPANY_KNOWLEDGE_PATH.read_text(encoding="utf-8")


def split_knowledge(text: str) -> list[str]:
    """Split company knowledge into its natural, paragraph-sized sections."""
    return [section.strip() for section in text.split("\n\n") if section.strip()]


def _source_hash(chunks: list[str]) -> str:
    return hashlib.sha256("\n\n".join(chunks).encode("utf-8")).hexdigest()


async def build_embedding_store(client: AsyncOpenAI) -> dict[str, Any]:
    """Create embeddings for all knowledge chunks and persist them locally."""
    chunks = split_knowledge(load_company_knowledge())
    response = await client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=chunks,
        dimensions=EMBEDDING_DIMENSIONS,
    )
    embeddings_by_index = {
        item.index: item.embedding for item in response.data
    }
    store = {
        "model": EMBEDDING_MODEL,
        "dimensions": EMBEDDING_DIMENSIONS,
        "source_hash": _source_hash(chunks),
        "chunks": [
            {
                "id": index,
                "text": chunk,
                "embedding": embeddings_by_index[index],
            }
            for index, chunk in enumerate(chunks)
        ],
    }
    EMBEDDINGS_PATH.write_text(
        json.dumps(store, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return store


def load_embedding_store() -> dict[str, Any] | None:
    """Load a current local embedding store, or return None if it is stale."""
    if not EMBEDDINGS_PATH.exists():
        return None

    store = json.loads(EMBEDDINGS_PATH.read_text(encoding="utf-8"))
    current_chunks = split_knowledge(load_company_knowledge())
    if (
        store.get("model") != EMBEDDING_MODEL
        or store.get("dimensions") != EMBEDDING_DIMENSIONS
        or store.get("source_hash") != _source_hash(current_chunks)
    ):
        return None
    return store


async def get_embedding_store(client: AsyncOpenAI) -> dict[str, Any]:
    """Return the local store, rebuilding it when missing or stale."""
    return load_embedding_store() or await build_embedding_store(client)


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Calculate cosine similarity between two embedding vectors."""
    if len(left) != len(right):
        raise ValueError("Embedding vectors must have the same dimensions.")

    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0

    dot_product = sum(a * b for a, b in zip(left, right))
    return dot_product / (left_norm * right_norm)


def select_relevant_chunks(
    query_embedding: list[float],
    chunks: list[dict[str, Any]],
    *,
    top_k: int = TOP_K,
    min_similarity: float = MIN_SIMILARITY,
) -> list[str]:
    """Return only the most relevant chunks above the similarity threshold."""
    ranked = sorted(
        (
            (cosine_similarity(query_embedding, chunk["embedding"]), chunk["text"])
            for chunk in chunks
        ),
        key=lambda item: item[0],
        reverse=True,
    )
    return [text for score, text in ranked[:top_k] if score >= min_similarity]


async def retrieve_relevant_chunks(
    client: AsyncOpenAI,
    question: str,
) -> list[str]:
    """Embed a question and retrieve its most relevant local chunks."""
    store = await get_embedding_store(client)
    response = await client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=question,
        dimensions=EMBEDDING_DIMENSIONS,
    )
    return select_relevant_chunks(response.data[0].embedding, store["chunks"])
