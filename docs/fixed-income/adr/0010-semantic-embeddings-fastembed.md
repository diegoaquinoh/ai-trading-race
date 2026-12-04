# ADR 0010 — Semantic embeddings with fastembed (`BAAI/bge-small-en-v1.5`)

- **Status:** Accepted
- **Date:** 2026-12-04
- **Amends:** the embedding part of [ADR 0005](0005-local-embedding-in-memory-graph.md)

## Context

`hash-embed-v1` (ADR 0005) is a hashed bag of unigrams and bigrams. It matches terms, not meaning, so
paraphrased and multi-document questions underperform. A real embedding model must still keep what
ADR 0005 protects: retrieval that runs without credentials, index builds that a reload reproduces
bit for bit, and no future corpus statistics.

## Decision

- Add a `fastembed` provider: `BAAI/bge-small-en-v1.5` (384 dims, MIT licence) run locally on ONNX
  Runtime through `fastembed==0.9.1`. No API key and no per-call cost. The weights (~67 MB) are
  downloaded once from Hugging Face into `FASTEMBED_CACHE_PATH`.
- **Exactness:** inference runs on one thread with a fixed batch size. The L2-normalised vectors
  are quantised to integers (`round(v * 127)`), so cosine scores keep using exact integer dot
  products and the matrix hash recorded in the manifest is reproducible.
- **Pinning:** the recorded model id includes the SHA-256 of the ONNX weights and the quantisation
  (`BAAI/bge-small-en-v1.5@onnx-sha256:<16 hex>+q127`). A different weights file is a different model,
  so it never loads an older build.
- **Queries** get the BGE retrieval instruction (`Represent this sentence for searching relevant
  passages: `). Passages do not.
- **Cost control:** a full-length chunk takes ~0.7 s on CPU. Vectors are cached on disk per
  (model id, text SHA-256) under `FI_RESEARCH_EMBED_CACHE` (default
  `~/.cache/fi-research/embeddings`). The cache is derived data. To keep the build's
  reproducibility check meaningful, a build also re-encodes a sample (first and last 4 chunks)
  without the cache, and fails if the result differs from the cached vectors.
- **Selection:** `hash` stays the default for tests, CI and the recorded demo. New builds use
  `fastembed` when chosen through `fi-research index build --embedding fastembed`,
  `FI_RESEARCH_EMBEDDING=fastembed` or `ML_SERVICE_EVIDENCE_EMBEDDING=fastembed`. Loading a build
  always resolves the provider recorded in its manifest.

## Consequences

- Benchmark (`evidence-benchmark-v1`, all 60 questions, 2026-12-04, results in
  `benchmarks/evidence/results/v1-all-fastembed-2026-12-04.json`): hybrid recall@5 rose from
  0.558 to 0.648 and graph recall@5 from 0.603 to 0.657. Multi-document hybrid recall@k rose from
  0.465 to 0.592. Hybrid recall@k on relationship/temporal questions **fell**, from 0.667 to 0.583.
  Temporal violations stayed at 0 and citation validity at 1.0. The contamination note of the
  benchmark report still applies.
- bge-small reads at most 512 word pieces, and chunks run up to 1,000 lexical tokens, so the tail
  of long chunks is not embedded. BM25 still scores the full text.
- The pre-trained model saw text published after historical cutoffs. This is a mild form of
  look-ahead that time-filtering the corpus cannot remove. Record the provider when comparing
  trials.
- Building the 298-chunk corpus the first time takes ~4–5 minutes on one CPU thread. Later builds
  and reloads read the cache (validation takes ~2 s).
- The `fastembed` dependency adds ONNX Runtime and `tokenizers` to the image. The model must be
  downloadable from Hugging Face or pre-seeded in `FASTEMBED_CACHE_PATH`.
