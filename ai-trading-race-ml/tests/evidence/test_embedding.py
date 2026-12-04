"""Embedding providers: selection, build resolution, fastembed cache and verification."""

from __future__ import annotations


import numpy as np
import pytest

from research_engine.knowledge.graph_store import InMemoryGraphStore
from research_engine.retrieval import embedding as emb
from research_engine.retrieval.embedding import (
    EmbeddingUnavailable,
    FastEmbedProvider,
    HashEmbeddingProvider,
    default_provider,
    make_provider,
    provider_for_build,
)
from research_engine.retrieval.index import IndexNotReady, build_index, load_index


def test_hash_is_the_default_and_resolves_from_its_build_id(monkeypatch):
    monkeypatch.delenv("FI_RESEARCH_EMBEDDING", raising=False)
    assert isinstance(default_provider(), HashEmbeddingProvider)
    assert isinstance(provider_for_build("local-hash", "hash-embed-v1"), HashEmbeddingProvider)
    query = make_provider("hash").embed_query("federal funds rate")
    assert np.array_equal(query, make_provider("hash").embed(["federal funds rate"])[0])


def test_unknown_provider_is_explicit():
    with pytest.raises(EmbeddingUnavailable):
        make_provider("word2vec")
    with pytest.raises(EmbeddingUnavailable):
        provider_for_build("mystery", "m")


class _StubFastEmbed(FastEmbedProvider):
    """FastEmbedProvider with the ONNX model replaced by a counting deterministic encoder."""

    def __init__(self, tmp_path, drift: bool = False):  # noqa: D107 - bypass model loading
        self.model_name = "stub/bge-small"
        self.dimensions = 8
        self.batch_size = 4
        self.model = "stub/bge-small@onnx-sha256:0000+q127"
        self._query_prefix = "q: "
        self.vector_cache = tmp_path / "vectors"
        self.encoded: list[str] = []
        self.drift = drift

    def _encode(self, texts):
        self.encoded.extend(texts)
        rows = [[(len(t) * (i + 1)) % 7 - 3 for i in range(self.dimensions)] for t in texts]
        out = np.array(rows, dtype=np.int64).reshape(len(texts), self.dimensions)
        return out + 1 if self.drift else out


def test_fastembed_cache_reuses_vectors_and_equals_recomputation(tmp_path):
    provider = _StubFastEmbed(tmp_path)
    texts = ["alpha", "beta beta", "gamma gamma gamma"]
    first = provider.embed(texts)
    assert provider.encoded == texts
    provider.encoded.clear()
    again = provider.embed(texts)
    assert provider.encoded == [] and np.array_equal(first, again)
    assert np.array_equal(first, provider._encode(texts))
    assert provider.verify(texts)
    # Queries carry the retrieval instruction and are never cached.
    provider.encoded.clear()
    provider.embed_query("rate path")
    provider.embed_query("rate path")
    assert provider.encoded == ["q: rate path", "q: rate path"]


def test_fastembed_verify_detects_a_stale_cache(tmp_path):
    texts = ["alpha", "beta beta"]
    _StubFastEmbed(tmp_path).embed(texts)  # fills the cache
    assert not _StubFastEmbed(tmp_path, drift=True).verify(texts)


def test_build_with_a_stale_cache_never_becomes_ready(home, clock, tmp_path):
    graph = InMemoryGraphStore()
    good = _StubFastEmbed(tmp_path)
    build = build_index(home.store, graph, provider=good, clock=clock, build_salt=9101)
    assert build.status.value == "READY", build.error
    assert build.embedding_provider == "fastembed"
    loaded = load_index(home.store, build.build_id, graph=graph, provider=good)
    assert loaded.matrix.shape == (build.member_chunk_count, 8)

    stale = _StubFastEmbed(tmp_path, drift=True)
    failed = build_index(
        home.store, InMemoryGraphStore(), provider=stale, clock=clock, build_salt=9102
    )
    assert failed.status.value == "FAILED"
    assert "fresh encoding" in (failed.error or "")


def test_load_reports_an_unavailable_provider_as_not_ready(home, clock, tmp_path, monkeypatch):
    graph = InMemoryGraphStore()
    build = build_index(
        home.store, graph, provider=_StubFastEmbed(tmp_path), clock=clock, build_salt=9103
    )

    def unavailable(*_args, **_kw):
        raise EmbeddingUnavailable("fastembed model unavailable")

    monkeypatch.setattr("research_engine.retrieval.index.provider_for_build", unavailable)
    with pytest.raises(IndexNotReady, match="unavailable"):
        load_index(home.store, build.build_id, graph=graph)


@pytest.mark.integration
def test_real_bge_small_is_semantic_and_reproducible(tmp_path):
    """Needs the fastembed package and Hugging Face access (or a warm FASTEMBED_CACHE_PATH)."""
    pytest.importorskip("fastembed")
    try:
        provider = FastEmbedProvider(vector_cache=str(tmp_path / "vectors"))
    except EmbeddingUnavailable as exc:
        pytest.skip(str(exc))
    assert provider.dimensions == 384 and "@onnx-sha256:" in provider.model
    passages = [
        "The Committee decided to raise the target range for the federal funds rate.",
        "Payroll employment growth remained solid and the unemployment rate stayed low.",
    ]
    matrix = provider.embed(passages)
    assert matrix.dtype == np.int64 and np.abs(matrix).max() <= emb.QUANT_SCALE
    query = provider.embed_query("Did the central bank lift borrowing costs?")
    scores = emb.cosine_scores(matrix, query)
    assert scores[0] > scores[1]
    assert provider.verify(passages)
    assert np.array_equal(provider._encode(passages), matrix)
