---
noteId: "b2d83d30f50a11f1b60f5b5f6d65cf1e"
tags: []

---

# Why Phase 3 defaults to BM25

Based on the Phase 2 run supplied on 11 December 2026 (25 seed queries; source-level labels):

| Retriever | Source Hit@2 | Source MRR@2 | Source nDCG@2 | Source coverage@2 | Mean latency |
|---|---:|---:|---:|---:|---:|
| BM25 | 1.000 | 0.960 | 0.9705 | 0.7867 | 0.32 ms |
| BGE dense | 0.960 | 0.940 | 0.9298 | 0.7267 | 16.41 ms |
| BGE hybrid | 0.960 | 0.940 | 0.9298 | 0.7267 | 17.28 ms |
| Multilingual MiniLM hybrid | 0.920 | 0.920 | 0.9045 | 0.6867 | 16.02 ms |

BM25 is the conservative default for this small English corpus. This is not a universal claim that BM25 is better than embeddings. The benchmark labels sources, not exact answer-bearing chunks, and needs human relevance review before retriever selection is final. Urdu quality has not been evaluated.
