"""Ollama embeddings, Chroma vector index and vector evidence retrieval."""

from typing import Any
import json
import time

import requests

from graphdb_pipeline import config
from graphdb_pipeline.ollama_client import OLLAMA_KEEP_ALIVE
from table_optimization import create_enhanced_row_text
from table_optimization import detect_field_type


_vector_query_embedding: list[float] | None = None



def ollama_embed_texts(texts: list[str], batch_size: int = config.VECTOR_BATCH_SIZE) -> list[list[float]]:
    """Create local embeddings in bounded batches and reject malformed Ollama responses."""
    if batch_size is None:
        batch_size = config.VECTOR_BATCH_SIZE
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    embeddings: list[list[float]] = []
    for offset in range(0, len(texts), batch_size):
        batch = texts[offset:offset + batch_size]
        response = requests.post(
            f"{config.OLLAMA_BASE_URL.rstrip('/')}/api/embed",
            json={"model": config.OLLAMA_EMBED_MODEL, "input": batch, "keep_alive": OLLAMA_KEEP_ALIVE},
            timeout=180,
        )
        if response.status_code == 404:
            raise RuntimeError(
                f"Ollama embedding model {config.OLLAMA_EMBED_MODEL!r} is unavailable. "
                f"Install it with `ollama pull {config.OLLAMA_EMBED_MODEL}` or set OLLAMA_EMBED_MODEL."
            )
        response.raise_for_status()
        vectors = response.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(batch):
            raise ValueError("Ollama returned an unexpected embedding count")
        if any(not isinstance(vector, list) or not vector for vector in vectors):
            raise ValueError("Ollama returned an empty or malformed embedding vector")
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise ValueError("Ollama returned embedding vectors with inconsistent dimensions")
        embeddings.extend(vectors)
    return embeddings


def embed_texts(texts: list[str], batch_size: int = config.VECTOR_BATCH_SIZE) -> list[list[float]]:
    """Select the configured local or Hugging Face embedding backend."""
    if batch_size is None:
        batch_size = config.VECTOR_BATCH_SIZE
    if config.EMBEDDING_BACKEND == "transformers":
        from graphdb_pipeline.inference import embed_texts as transformers_embed_texts

        return transformers_embed_texts(
            texts,
            model_id=config.TRANSFORMERS_EMBEDDING_MODEL_ID,
            batch_size=batch_size,
        )
    return ollama_embed_texts(texts, batch_size)


vector_index_timing = {}



def vector_passage_text(row: dict[str, Any]) -> str:
    """Return field-typed text for table rows and the verbatim text otherwise."""
    if row["label"] != "TableRow" or not row.get("cells_json"):
        return row["text"]
    cells = json.loads(row["cells_json"])
    field_types = {header: detect_field_type(header) for header in cells}
    return create_enhanced_row_text(cells, field_types)



def build_vector_index(corpus, documents, collection) -> int:
    """Embed graph source nodes and upsert them into Chroma with filing/page provenance."""
    filing_ids = [document["filing_id"] for document in documents]
    rows = corpus.content_nodes(filing_ids=filing_ids)
    rows = [row for row in rows if isinstance(row.get("text"), str) and row["text"].strip()]
    if not rows:
        raise ValueError("No parsed paragraph or table-row nodes are available to index")
    embedded = 0
    embed_seconds = 0.0
    upsert_seconds = 0.0
    for filing_id in filing_ids:
        filing_rows = [row for row in rows if row["filing_id"] == filing_id]
        existing = collection.get(where={"filing_id": filing_id}, include=["documents"])
        current = {str(row["node_id"]): vector_passage_text(row) for row in filing_rows}
        if dict(zip(existing["ids"], existing["documents"])) == current:
            continue  # exactly these passages are already indexed
        if existing["ids"]:
            collection.delete(ids=existing["ids"])
        for offset in range(0, len(filing_rows), config.VECTOR_BATCH_SIZE):
            batch = filing_rows[offset:offset + config.VECTOR_BATCH_SIZE]
            embed_started = time.perf_counter()
            batch_vectors = embed_texts([vector_passage_text(row) for row in batch])
            embed_seconds += time.perf_counter() - embed_started
            upsert_started = time.perf_counter()
            collection.upsert(
                ids=[str(row["node_id"]) for row in batch],
                documents=[vector_passage_text(row) for row in batch],
                embeddings=batch_vectors,
                metadatas=[{
                    "filing_id": str(row["filing_id"]),
                    "seq_id": str(row["seq_id"]),
                    "symbol": str(row["symbol"]),
                    "label": str(row["label"]),
                    "page": int(row["page"]),
                } for row in batch],
            )
            upsert_seconds += time.perf_counter() - upsert_started
        embedded += len(filing_rows)
    vector_index_timing.update({
        "embed_seconds": embed_seconds,
        "upsert_seconds": upsert_seconds,
        "passages_embedded": embedded,
        "passages_reused": len(rows) - embedded,
    })
    embedding_model = (
        config.TRANSFORMERS_EMBEDDING_MODEL_ID
        if config.EMBEDDING_BACKEND == "transformers"
        else config.OLLAMA_EMBED_MODEL
    )
    print(
        f"Embedded {embedded} new or changed passages and reused {len(rows) - embedded} "
        f"already indexed; collection={config.VECTOR_COLLECTION_NAME!r}, model={embedding_model!r}."
    )
    return len(rows)



def retrieve_vector_order_evidence(
    document: dict[str, str],
    collection,
    max_nodes: int = 24,
    max_chars: int | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve cosine-nearest passages from one filing and preserve source-node provenance."""
    global _vector_query_embedding
    if max_chars is None:
        max_chars = config.MAX_EVIDENCE_CHARS_PER_CALL
    if max_nodes < 1 or max_chars < 1:
        raise ValueError("max_nodes and max_chars must both be positive")
    if collection.count() == 0:
        raise RuntimeError("The Chroma index is empty; build it before running the comparison")
    if query is None and _vector_query_embedding is None:
        _vector_query_embedding = embed_texts([config.VECTOR_QUERY])[0]
    query_embedding = _vector_query_embedding if query is None else embed_texts([query])[0]
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(max_nodes, collection.count()),
        where={"filing_id": document["filing_id"]},
        include=["documents", "metadatas", "distances"],
    )
    ids = result.get("ids", [[]])[0]
    texts = result.get("documents", [[]])[0]
    metadatas = result.get("metadatas", [[]])[0]
    distances = result.get("distances", [[]])[0]
    selected = []
    used_chars = 0
    for node_id, passage, metadata, distance in zip(ids, texts, metadatas, distances):
        if not passage or not metadata:
            continue
        if metadata.get("filing_id") != document["filing_id"]:
            raise ValueError("Vector retrieval crossed the filing boundary")
        if len(passage) > max_chars - used_chars:
            continue
        selected.append({
            "filing_id": metadata["filing_id"], "seq_id": metadata["seq_id"],
            "symbol": metadata["symbol"], "node_id": str(node_id),
            "label": metadata["label"], "page": int(metadata["page"]),
            "text": passage, "relevance": 1.0 - float(distance),
        })
        used_chars += len(passage)
        if len(selected) == max_nodes:
            break
    return selected
