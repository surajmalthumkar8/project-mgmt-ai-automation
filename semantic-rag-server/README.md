# Semantic RAG MCP Server

Fast semantic search over markdown, text, and JSONL documents, with session context persistence and agent output dedup. Built on ChromaDB (vectors) + SQLite (state).

## What it does

- **Semantic search** across four collections (`knowledge`, `interactions`, `agent_outputs`, `chat_history`) with recency weighting and optional query expansion
- **Session context handoff** — save and restore per-session summary, open items, and pending actions
- **Agent output persistence** — upsert-based storage keyed on `(agent_name, expert_name, query)` so idempotent re-runs don't bloat the index
- **Incremental indexing** — SHA256 hash-based change detection so only modified files get re-indexed
- **Four collections by content type** for targeted retrieval

## Tool surface

| Tool | What it does |
|---|---|
| `semantic_search` | Search all or one collection; supports recency weighting, query expansion, filters |
| `ingest_document` | Index a file (auto-chunk by markdown headings) or inline text |
| `ingest_agent_output` | Persist a tool/agent finding with upsert-based dedup |
| `list_documents` | Show indexed files with chunk counts |
| `refresh_index` | Re-index only changed files |
| `get_session_context` | Load last session's handoff |
| `save_session_context` | Save current summary / open items / pending actions |
| `compile_expert_profile` | Aggregate all interactions for one person across collections |
| `health_check` | Verify ChromaDB + SQLite are responsive |
| `cleanup_old_outputs` | Prune agent outputs older than N days |

## Setup

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # optional; defaults work
python run.py                     # starts MCP server over stdio
```

## Configuration

Two env vars, both optional:

- `RAG_DATA_DIR` — root dir containing indexable content. Defaults to the project root.
- `CHROMA_PERSIST_DIR` — where ChromaDB writes vectors. Defaults to `./chroma_data`.

## MCP client config

```json
{
  "mcpServers": {
    "semantic-rag": {
      "type": "stdio",
      "command": "/absolute/path/to/semantic-rag-server/venv/bin/python",
      "args": ["/absolute/path/to/semantic-rag-server/run.py"],
      "env": {
        "RAG_DATA_DIR": "./data",
        "CHROMA_PERSIST_DIR": "./chroma_data"
      }
    }
  }
}
```

Paths must be absolute.

## Storage layout

```
semantic-rag-server/
├── chroma_data/              # ChromaDB persistent dir (gitignored)
├── sessions.db               # SQLite: session context + file hashes (gitignored)
├── run.py                    # Entry point
├── requirements.txt
├── .env.example
└── src/
    ├── server.py             # MCP tool definitions (FastMCP)
    ├── store.py              # ChromaDB + SQLite storage layer
    └── chunker.py            # Markdown-first chunking
```

## Dependencies

- `mcp>=1.0.0` — Model Context Protocol framework
- `chromadb>=0.4.0` — vector store
- `sentence-transformers>=2.2.0` — embeddings (local, 384-dim `all-MiniLM-L6-v2`)
- `pydantic>=2.0.0` — validation

## Key design choices

- **Dual-DB pattern**: ChromaDB for vectors, SQLite for everything that needs ACID (sessions, hashes)
- **Markdown-first chunking**: split by `##` headings, preserve heading in metadata
- **Graduated recency weighting**: 3d/7d/14d/30d/60d time-decay
- **Upsert-based dedup**: content-hash IDs prevent duplicate agent outputs
- **Thread-safe search cache**: 5-min TTL, invalidated on new ingestion

See [../docs/SYSTEM-DESIGN.md](../docs/SYSTEM-DESIGN.md) and [../docs/MCP-SERVER-PATTERNS.md](../docs/MCP-SERVER-PATTERNS.md) for deeper discussion.
