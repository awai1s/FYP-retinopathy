from __future__ import annotations
import json
from pathlib import Path
from importlib.metadata import version
from typing import Any
import numpy as np
from .corpus import PHASE2_ARTIFACTS, load_model_config, corpus_fingerprint


def model_keys() -> list[str]:
    return list(load_model_config()["models"].keys())


def get_model_spec(model_key: str) -> dict[str, Any]:
    models = load_model_config()["models"]
    if model_key not in models:
        raise ValueError(f"Unknown model key '{model_key}'. Choose one of: {', '.join(models)}")
    return models[model_key]


def index_path(model_key: str) -> Path:
    return PHASE2_ARTIFACTS / f"dense_{model_key}.npz"


def build_dense_index(
    chunks: list[dict[str, Any]],
    corpus_meta: dict[str, Any],
    model_key: str,
    batch_size: int = 16,
) -> dict[str, Any]:
    """Embed all chunks and save a compact local NumPy index."""
    spec = get_model_spec(model_key)
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:
        raise RuntimeError("FastEmbed is missing. Install rag_phase2/requirements.txt in the Phase 2 environment.") from exc

    model_name = spec["model_name"]
    # Fail early with a helpful message if the installed FastEmbed registry does not include this ID.
    supported = {row.get("model") for row in TextEmbedding.list_supported_models()}
    if model_name not in supported:
        raise RuntimeError(
            f"Model '{model_name}' is not in this FastEmbed installation. "
            "Check the package version and run: python -m pip install -r .\\rag_phase2\\requirements.txt"
        )

    print(f"Loading embedding model: {model_name}")
    embedding_model = TextEmbedding(model_name=model_name, threads=2, cuda=False)
    texts = [str(row["text"]) for row in chunks]
    print(f"Embedding {len(texts)} chunks (batch size {batch_size})...")
    # FastEmbed applies model-specific passage formatting in this method.
    raw_vectors = list(embedding_model.passage_embed(texts, batch_size=batch_size))
    vectors = np.asarray(raw_vectors, dtype=np.float32)
    if vectors.ndim != 2 or vectors.shape[0] != len(chunks):
        raise RuntimeError(f"Unexpected embedding matrix shape: {vectors.shape}")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise RuntimeError("The embedding model returned a zero-length vector for at least one chunk.")
    vectors = vectors / norms

    PHASE2_ARTIFACTS.mkdir(parents=True, exist_ok=True)
    path = index_path(model_key)
    tmp_path = path.with_suffix(".tmp.npz")
    np.savez_compressed(
        tmp_path,
        chunk_ids=np.asarray([row["chunk_id"] for row in chunks], dtype=str),
        embeddings=vectors,
        corpus_fingerprint=np.asarray(corpus_meta["corpus_fingerprint"]),
        model_key=np.asarray(model_key),
        model_name=np.asarray(model_name),
        dimension=np.asarray(vectors.shape[1], dtype=np.int32),
    )
    tmp_path.replace(path)

    manifest = {
        "schema_version": "1.0",
        "model_key": model_key,
        "model_name": model_name,
        "language_scope": spec["language_scope"],
        "dimension": int(vectors.shape[1]),
        "chunks": int(vectors.shape[0]),
        "corpus_fingerprint": corpus_meta["corpus_fingerprint"],
        "index_file": path.name,
        "query_embedding_method": "TextEmbedding.query_embed",
        "passage_embedding_method": "TextEmbedding.passage_embed",
        "normalized": True,
        "fastembed_version": version("fastembed"),
        "numpy_version": np.__version__,
        "created_by": "EyeCare AI RAG Phase 2",
    }
    (PHASE2_ARTIFACTS / f"dense_{model_key}_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return manifest


def load_dense_index(model_key: str, expected_fingerprint: str) -> tuple[np.ndarray, list[str], dict[str, Any]]:
    path = index_path(model_key)
    if not path.is_file():
        raise FileNotFoundError(
            f"Dense index not found for '{model_key}'. Build it first with: "
            f"python -m rag_phase2.scripts.build_index --model {model_key}"
        )
    with np.load(path, allow_pickle=False) as data:
        vectors = np.asarray(data["embeddings"], dtype=np.float32)
        ids = [str(item) for item in data["chunk_ids"].tolist()]
        fingerprint = str(data["corpus_fingerprint"].item())
        stored_key = str(data["model_key"].item())
        model_name = str(data["model_name"].item())
        dimension = int(data["dimension"].item())
    if stored_key != model_key:
        raise ValueError(f"Dense index key mismatch in {path.name}.")
    if fingerprint != expected_fingerprint:
        raise ValueError(
            f"Dense index '{path.name}' was built from a different Phase 1 corpus. "
            f"Rebuild it: python -m rag_phase2.scripts.build_index --model {model_key}"
        )
    if vectors.ndim != 2 or vectors.shape != (len(ids), dimension):
        raise ValueError(f"Dense index shape/metadata mismatch in {path.name}.")
    return vectors, ids, {"model_key": stored_key, "model_name": model_name, "dimension": dimension}


def create_embedding_model(model_key: str):
    from fastembed import TextEmbedding
    spec = get_model_spec(model_key)
    return TextEmbedding(model_name=spec["model_name"], threads=2, cuda=False)


def embed_query(query: str, embedding_model) -> np.ndarray:
    # query_embed applies model-specific query formatting when the model requires it.
    vector = np.asarray(list(embedding_model.query_embed(query))[0], dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        raise RuntimeError("Embedding model returned a zero vector for the query.")
    return vector / norm
