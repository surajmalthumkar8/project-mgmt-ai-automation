# Knowledge Graph RAG MCP Server

Knowledge graph-based retrieval with multimodal document support. Built on [LightRAG](https://github.com/HKUDS/LightRAG) and optionally [RAG-Anything](https://github.com/HKUDS/RAG-Anything) for PDF/PPTX/DOCX.

## What it does

- **Entity and relationship extraction** from documents using an LLM
- **Multi-hop graph queries** — "Which people worked on tasks blocked by tooling issues escalated to leadership?"
- **6 query modes** — pick the retrieval strategy per question
- **Multimodal ingestion** (optional) — PDF, PPTX, DOCX via RAG-Anything
- **Pluggable LLM backends** — GitHub Models (free), Groq, Gemini, OpenAI, Ollama

## Tool surface

| Tool | What it does |
|---|---|
| `kg_query` | Graph-based search. Modes: `local`, `global`, `hybrid`, `naive`, `mix` (default), `bypass` |
| `kg_insert_text` | Extract entities/relationships from raw text and insert into graph |
| `kg_insert_file` | Ingest a file (text or multimodal) |
| `kg_batch_insert` | Bulk insert from a directory |
| `kg_batch_insert_all` | Insert all supported documents in a project |
| `kg_health` | Server status, API key validation, data availability |
| `kg_stats` | Node count, edge count, entity types, top entities |
| `kg_get_entities` | Browse entities in the graph by search |

## Setup

```bash
python -m venv venv
source venv/bin/activate           # Windows: venv\Scripts\activate
pip install -e .                   # install from pyproject.toml
pip install -e ".[multimodal]"     # optional: PDF / PPTX / DOCX

cp .env.example .env               # add your LLM backend API key
python run.py                      # starts MCP server over stdio
```

## Configuration

Set one of the LLM backends in `.env`:

```bash
LIGHTRAG_LLM_BACKEND=github        # free, supports structured output
LIGHTRAG_LLM_MODEL=gpt-4o-mini
GITHUB_TOKEN=YOUR_GITHUB_PAT_WITH_MODELS_ACCESS
```

Or:
```bash
LIGHTRAG_LLM_BACKEND=groq
GROQ_API_KEY=YOUR_GROQ_API_KEY
```

See `.env.example` for all options.

### Why split backends

The LLM (entity extraction, graph queries) and the embedder (vector similarity) are separate. This server uses:

- **LLM**: your choice (GitHub / Groq / Gemini / OpenAI / Ollama)
- **Embedder**: local HuggingFace `sentence-transformers/all-MiniLM-L6-v2` (384-dim, no API needed)

Splitting them keeps costs low (embeddings are free, local) while giving flexibility on the reasoning side.

## MCP client config

```json
{
  "mcpServers": {
    "knowledge-graph-rag": {
      "type": "stdio",
      "command": "/absolute/path/to/knowledge-graph-rag-server/venv/bin/python",
      "args": ["/absolute/path/to/knowledge-graph-rag-server/run.py"],
      "env": {
        "LIGHTRAG_LLM_BACKEND": "github",
        "LIGHTRAG_LLM_MODEL": "gpt-4o-mini",
        "GITHUB_TOKEN": "YOUR_GITHUB_PAT_FOR_MODELS_API",
        "LIGHTRAG_DATA_DIR": "./lightrag_data"
      }
    }
  }
}
```

## Query modes

| Mode | Strategy | Use for |
|---|---|---|
| `local` | Entity-focused, follows graph edges | "Everything about person X" |
| `global` | Relationship-focused, thematic | "Main themes across all docs" |
| `hybrid` | Local + global combined | Balanced entity + context |
| `naive` | Pure vector search | Fallback for quick lookups |
| `mix` (default) | KG + vector combined | Most comprehensive |
| `bypass` | Direct LLM, no retrieval | Reasoning-only questions |

## Storage layout

```
knowledge-graph-rag-server/
├── lightrag_data/            # Knowledge graph storage (gitignored)
├── run.py                    # Entry point
├── pyproject.toml            # Package definition
├── .env.example
└── src/
    └── server.py             # MCP tool definitions
```

## Dependencies

- `lightrag-hku>=1.2.0` — knowledge graph RAG
- `mcp[cli]>=1.0.0` — Model Context Protocol framework
- `raganything>=1.0.0` (optional) — multimodal document support

## Key design choices

- **Split LLM / embedding backends** — LLM is expensive, embeddings are cheap and local
- **Pluggable LLM** via env var, no code change required
- **Six query modes** — different retrieval strategies for different question types
- **Graceful degradation** — if multimodal isn't installed, text-only ingestion still works

See [../docs/SYSTEM-DESIGN.md](../docs/SYSTEM-DESIGN.md) and [../docs/MCP-SERVER-PATTERNS.md](../docs/MCP-SERVER-PATTERNS.md) for deeper discussion.
