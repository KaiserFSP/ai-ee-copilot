"""
Knowledge base module — ChromaDB vector store, embeddings, document loading, and retrieval.
"""
from knowledge.chroma_store import (
    ChromaStore,
    SearchResult,
    get_chroma_store,
    chunk_document,
    chunk_by_structure,
    generate_embeddings,
    seed_knowledge_base,
    SEED_CASES,
    SEED_STANDARDS,
    SEED_DATASHEET_PARAMS,
)

__all__ = [
    "ChromaStore",
    "SearchResult",
    "get_chroma_store",
    "chunk_document",
    "chunk_by_structure",
    "generate_embeddings",
    "seed_knowledge_base",
    "SEED_CASES",
    "SEED_STANDARDS",
    "SEED_DATASHEET_PARAMS",
]
