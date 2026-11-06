"""Civic Sentinel - evidence-linked civic sentiment and issue intelligence for Rajkot Municipal Corporation (PS000158).

Built on the ARGUS stack running on this DGX Spark:
  * decisions   pplx-decider v1.2 (27B "full" / 4.5B "flash") behind the ARGUS model host on :30003 - a generative
                discriminator that answers typed questions (choice / yes-no / score) with calibrated probabilities.
                Every label the platform shows (relevance, category, intent, sentiment, severity, language) is one of
                those answers, so every confidence is a real probability, not a softmax over a free-text guess.
  * generation  Gemma 4 12B (SGLang, :30001, xgrammar JSON schemas) for the free-text work: location-mention
                extraction, English gist, key phrases, grounded department summaries and report prose.
  * embeddings  pplx-embed-v1 (1024-d dense) from the same model host: near-duplicate collapse and semantic search.
  * storage     PostgreSQL 16 + pgvector + pg_trgm (the ARGUS sandbox database container), database `civic`.
"""
__version__ = "0.1.0"
