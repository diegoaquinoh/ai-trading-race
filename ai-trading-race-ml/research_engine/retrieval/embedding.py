"""Embedding providers (spec 11.3, 12.3).

``hash-embed-v1`` is the pinned deterministic local baseline: signed feature
hashing (BLAKE2b, 1,024 buckets) of the *set* of ``lex-norm-v1`` unigrams and
adjacent bigrams. Vectors are integers, so dot products are exact and rankings
are bit-for-bit reproducible on any machine.

Honest label: this is a **lexical-semantic baseline, not a neural embedding
model**. It captures term and phrase overlap (including bigrams), not synonymy
or paraphrase.

``fastembed`` is the semantic provider: ``BAAI/bge-small-en-v1.5`` (384 dims) run
locally through ONNX Runtime. Its float vectors are L2-normalised, then quantised
to integers (``round(v * 127)``) on a single thread with a fixed batch size, so
dot products stay exact and a rebuild reproduces the recorded matrix hash. The
recorded model id carries the SHA-256 of the ONNX weights, so a changed model
file is a different model and never loads an older build. Passages longer than
the model's 512 word-piece window are truncated (BM25 still sees the full text).

CPU inference costs ~0.7 s per full-length chunk, so quantised vectors are cached
on disk per (model id, text SHA-256) under ``$FI_RESEARCH_EMBED_CACHE`` (default
``~/.cache/fi-research/embeddings``). Cached values equal a recomputation; the
build's reproducibility check calls ``verify`` to re-encode a sample uncached.

The provider id, model and dimensions are recorded in every ``IndexBuild``; a
change creates a new build. ``provider_for_build`` resolves the provider a build
needs, and ``FI_RESEARCH_EMBEDDING`` (``hash`` | ``fastembed``) selects the one
used for new builds when none is passed.
"""

from __future__ import annotations

import hashlib
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Protocol

import numpy as np

from research_engine.evidence.textnorm import lexical_terms


class EmbeddingProvider(Protocol):
    provider_id: str
    model: str
    dimensions: int
    exact_integer: bool

    def embed(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class EmbeddingUnavailable(RuntimeError):
    """The requested embedding provider cannot be constructed (package or model missing)."""


class HashEmbeddingProvider:
    provider_id = "local-hash"
    model = "hash-embed-v1"
    exact_integer = True

    def __init__(self, dimensions: int = 1024):
        self.dimensions = dimensions

    def _features(self, text: str) -> set[str]:
        terms = lexical_terms(text)
        feats = set(terms)
        feats.update(f"{a} {b}" for a, b in zip(terms, terms[1:]))
        return feats

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dimensions), dtype=np.int64)
        for row, text in enumerate(texts):
            for feature in sorted(self._features(text)):
                digest = hashlib.blake2b(
                    feature.encode("utf-8"), digest_size=8, person=b"hashemb1"
                ).digest()
                value = int.from_bytes(digest, "big")
                index = value % self.dimensions
                out[row, index] += 1 if (value >> 40) & 1 else -1
        return out

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


FASTEMBED_DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
QUANT_SCALE = 127
# BGE v1.5 retrieval instruction: prepended to queries only, never to passages.
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class FastEmbedProvider:
    """Local neural embeddings (fastembed / ONNX Runtime), quantised for exact scoring."""

    provider_id = "fastembed"
    exact_integer = True

    def __init__(
        self,
        model_name: str = FASTEMBED_DEFAULT_MODEL,
        *,
        cache_dir: Optional[str] = None,
        batch_size: int = 32,
        vector_cache: Optional[str] = None,
    ):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise EmbeddingUnavailable(
                "embedding provider 'fastembed' needs the fastembed package (pip install fastembed)"
            ) from exc
        cache_dir = cache_dir or os.environ.get("FASTEMBED_CACHE_PATH")
        try:
            # threads=1: ONNX Runtime reductions are then order-stable across runs.
            self._model = TextEmbedding(model_name, cache_dir=cache_dir, threads=1)
        except Exception as exc:
            raise EmbeddingUnavailable(f"fastembed model {model_name} unavailable: {exc}") from exc
        inner: Any = self._model.model  # ONNX backend: exposes model_description, _model_dir
        description = inner.model_description
        weights = Path(inner._model_dir) / description.model_file
        self.model_name = model_name
        self.dimensions = int(description.dim)
        self.batch_size = batch_size
        self.weights_sha256 = _sha256_file(weights)
        self.model = f"{model_name}@onnx-sha256:{self.weights_sha256[:16]}+q{QUANT_SCALE}"
        self._query_prefix = BGE_QUERY_INSTRUCTION if "bge-" in model_name.lower() else ""
        self._lock = threading.Lock()
        root = vector_cache or os.environ.get("FI_RESEARCH_EMBED_CACHE")
        base = Path(root) if root else Path.home() / ".cache" / "fi-research" / "embeddings"
        slug = hashlib.sha256(self.model.encode("utf-8")).hexdigest()[:16]
        self.vector_cache = base / slug

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return self.vector_cache / key[:2] / f"{key}.npy"

    def _cached(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dimensions), dtype=np.int64)
        missing: list[int] = []
        for row, text in enumerate(texts):
            path = self._cache_path(text)
            try:
                vector = np.load(path, allow_pickle=False)
            except (OSError, ValueError):
                missing.append(row)
                continue
            if vector.shape != (self.dimensions,) or vector.dtype != np.int64:
                missing.append(row)
                continue
            out[row] = vector
        if missing:
            fresh = self._encode([texts[i] for i in missing])
            for i, vector in zip(missing, fresh):
                out[i] = vector
                path = self._cache_path(texts[i])
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
                    with tmp.open("wb") as handle:
                        np.save(handle, vector, allow_pickle=False)
                    os.replace(tmp, path)
                except OSError:
                    pass  # the cache is an optimisation; a read-only disk only costs time
        return out

    def verify(self, texts: list[str], sample: int = 4) -> bool:
        """Re-encode the first and last ``sample`` texts uncached; True if equal to the cache."""
        picks = sorted(
            set(range(min(sample, len(texts))))
            | set(range(max(0, len(texts) - sample), len(texts)))
        )
        if not picks:
            return True
        chosen = [texts[i] for i in picks]
        return bool(np.array_equal(self._encode(chosen), self._cached(chosen)))

    def _encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.int64)
        with self._lock:
            vectors = np.array(
                list(self._model.embed(texts, batch_size=self.batch_size)), dtype=np.float64
            )
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors = np.divide(vectors, norms, out=np.zeros_like(vectors), where=norms > 0)
        return np.rint(vectors * QUANT_SCALE).astype(np.int64)

    def embed(self, texts: list[str]) -> np.ndarray:
        return self._cached(list(texts))

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode([self._query_prefix + text])[0]


EMBEDDING_CHOICES = ("hash", "fastembed")


@lru_cache(maxsize=None)
def make_provider(name: str = "hash", model: Optional[str] = None) -> EmbeddingProvider:
    """Provider by short name; instances are cached (model loading is expensive)."""
    if name in ("hash", HashEmbeddingProvider.provider_id):
        return HashEmbeddingProvider()
    if name == "fastembed":
        return FastEmbedProvider(model or FASTEMBED_DEFAULT_MODEL)
    raise EmbeddingUnavailable(f"unknown embedding provider {name!r} (choose {EMBEDDING_CHOICES})")


def default_provider() -> EmbeddingProvider:
    """Provider for new builds: ``$FI_RESEARCH_EMBEDDING`` (default ``hash``)."""
    return make_provider(os.environ.get("FI_RESEARCH_EMBEDDING", "hash") or "hash")


def provider_for_build(provider_id: str, model: str) -> EmbeddingProvider:
    """The provider an existing build was made with (``model`` as recorded)."""
    if provider_id == FastEmbedProvider.provider_id:
        return make_provider("fastembed", model.split("@", 1)[0])
    return make_provider(provider_id)


def cosine_scores(matrix: np.ndarray, query: np.ndarray) -> np.ndarray:
    """Exact cosine similarity of each row with ``query`` (zero vectors score 0)."""
    if matrix.dtype.kind == "i" and query.dtype.kind == "i":
        dots = (matrix @ query).astype(np.float64)
        norms = np.sqrt((matrix * matrix).sum(axis=1).astype(np.float64))
        qnorm = float(np.sqrt(float(int((query * query).sum()))))
    else:
        dots = matrix.astype(np.float64) @ query.astype(np.float64)
        norms = np.sqrt((matrix.astype(np.float64) ** 2).sum(axis=1))
        qnorm = float(np.sqrt((query.astype(np.float64) ** 2).sum()))
    denom = norms * qnorm
    with np.errstate(divide="ignore", invalid="ignore"):
        scores = np.where(denom > 0, dots / np.where(denom > 0, denom, 1.0), 0.0)
    return scores
