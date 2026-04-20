# System Design: Two-Layer RAG

## Why two layers instead of one

Most RAG implementations pick one retrieval strategy: either flat semantic search or a knowledge graph. Each has weaknesses:

- **Flat semantic search** is fast but shallow. "Which people worked on tasks blocked by the same tooling issue?" requires joining across records; a vector search returns chunks, not joins.
- **Knowledge graph RAG** is powerful but slow and expensive. Running an LLM-based entity extractor for every lookup is overkill when you just want "what did we decide yesterday?"

The answer is to run both, hitting the fast layer first and escalating to the graph only when reasoning demands it.

```mermaid
flowchart LR
    Q[Query]
    Q --> L1[Layer 1<br/>semantic RAG<br/>ChromaDB + SQLite]
    L1 -->|fast path<br/>~2-5 ms| A1[Answer]
    L1 -.needs multi-hop<br/>or synthesis.-> L2[Layer 2<br/>knowledge graph RAG<br/>LightRAG]
    L2 --> A2[Deep answer]

    style L1 fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style L2 fill:#23863622,stroke:#3fb950,color:#e1e4e8
```

## Layer 1: Semantic RAG

**Tool:** ChromaDB + SQLite + `sentence-transformers`
**Latency:** 2-5 ms per query
**Use when:** Looking up prior decisions, recalling session context, retrieving agent findings, filtering by recency

### Key features

1. **Four collections** (`knowledge`, `interactions`, `agent_outputs`, `chat_history`), queryable individually or together
2. **Markdown-first chunking**, splits by `##` headings, preserves heading as metadata, deduplicates across files via stable IDs
3. **Graduated recency weighting**, results within 3 days get a 0.80× distance boost, 2+ months old get a 1.20× penalty
4. **Query expansion**, optional synonym-based query variants merged for better recall (e.g., "writer stuck" also searches "author blocked", "expert delayed")
5. **Session persistence**, `save_session_context` and `get_session_context` enable cross-session handoff
6. **Thread-safe search cache**, 5-minute TTL, invalidated on new ingestion
7. **Upsert-based agent output dedup**, same agent + same expert + same query → update, not duplicate

## Layer 2: Knowledge Graph RAG

**Tool:** LightRAG (entity/relationship extraction) + HuggingFace embeddings
**Latency:** seconds (LLM call per query)
**Use when:** Multi-hop reasoning, cross-document synthesis, entity-centric queries, multimodal documents

### Key features

1. **6 query modes**, `local` (entity-focused), `global` (relationship-focused), `hybrid`, `naive`, `mix` (default), `bypass`
2. **Split LLM / embedding backends**, cheap embeddings (local), flexible LLMs (plug in whichever works)
3. **Multimodal support**, optional RAG-Anything dep adds PDF/PPTX/DOCX
4. **Entity reification**, "Expert X worked on Task Y" becomes a graph edge, queryable separately from the raw text

## When to use which

| Query | Layer | Why |
|---|---|---|
| "What's the latest update on our release freeze?" | 1 | Recent memory lookup, fast |
| "Who is responsible for X?" | 2 | Entity-centric, graph traversal |
| "Show me last session's findings about person X" | 1 | Agent output recall, fast |
| "Summarize tooling issues across all meeting notes" | 2 | Cross-document synthesis |
| "Which writers have tasks blocked by tooling issues that were escalated to Max?" | 2 | Multi-hop graph query |
| "What was the last topic we discussed?" | 1 | Session context, fast |

## Design trade-offs

**We intentionally accept:**

- Two data stores instead of one (slightly more complex ops): for robustness (SQLite ACID guarantees) + similarity search (ChromaDB)
- An LLM in the loop for deep queries: for reasoning depth the vectors alone can't give you
- Pluggable backends: for flexibility around cost / privacy / local inference

**We intentionally reject:**

- Fancy reranking on Layer 1 (would slow down the fast path)
- Loading every document into the graph (expensive; use Layer 1 for breadth, Layer 2 for depth on the important docs)
- A single "smart" layer that does both: in practice this means one thing does both poorly
