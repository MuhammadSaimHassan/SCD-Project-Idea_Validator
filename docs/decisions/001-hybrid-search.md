# ADR-001: Use Hybrid Search with Reranking for the Knowledge Base

- **Title:** Use hybrid search with reranking for the knowledge base
- **Status:** Accepted
- **Context:** Vector search alone can miss exact product names and lower rank precision on exact identifiers, while keyword search alone misses paraphrased problem queries across our 1,649-card corpus (3,540 chunks).
- **Options:**
  1. Vector search only (dense n-gram + token cosine similarity)
  2. Keyword search only (Okapi BM25)
  3. Hybrid search (Vector + BM25 via RRF) with exact-match & token-coverage reranking
- **Decision:** Hybrid search (Vector + BM25 via RRF) with reranking.
- **Why:** Re-evaluated on 2026-12-06 across 22 hand-written queries (`eval/retrieval/queries.json`) on the restored 1,649-card snapshot (`data/snapshot/cards.jsonl`). Vector-only achieved `Recall@5 = 1.0000` and `MRR@5 = 0.9545`; BM25 keyword achieved `Recall@5 = 1.0000` and `MRR@5 = 1.0000`; hybrid+rerank achieved **`Recall@5 = 1.0000` and `MRR@5 = 1.0000`**. The measured results, including per-mode latency, are stored in `eval/results/retrieval_full_snapshot.json`.
- **Cost:** Requires maintaining both the dense vector index and BM25 inverted index in M6. The full-snapshot evaluation measured 316.58 ms average hybrid latency across 3,540 chunks in Python; this is a local measurement, not a load-test result.
- **AI use:** Retrieval module and evaluation script drafted with AI; query set (`queries.json`), benchmark run, and ADR numbers verified by us.
