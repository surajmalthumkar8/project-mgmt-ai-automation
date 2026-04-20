# MCP Ecosystem

This project orchestrates **8 MCP servers**. Two are custom and published in this repo; six are third-party integrations referenced via config.

## Custom MCP servers (code in this repo)

### 1. `semantic-rag` (7 tools)

Fast semantic search, session context, agent output persistence.

| Tool | Purpose |
|---|---|
| `semantic_search` | Multi-collection semantic search with query expansion and recency weighting |
| `ingest_document` | Index a file or inline text into ChromaDB |
| `ingest_agent_output` | Persist agent findings across sessions (upsert-based dedup) |
| `list_documents` | List all indexed docs with chunk counts |
| `refresh_index` | Incremental re-index (hash-based change detection) |
| `get_session_context` | Restore the previous session's handoff |
| `save_session_context` | Save current summary, open items, pending actions |
| `health_check` | Verify ChromaDB + SQLite are responsive |
| `cleanup_old_outputs` | Prune stale agent outputs |
| `compile_expert_profile` | Aggregate all interactions for one person across collections |

### 2. `knowledge-graph-rag` (8 tools)

Knowledge graph + multimodal docs via LightRAG.

| Tool | Purpose |
|---|---|
| `kg_query` | Graph-based search with 6 modes (`local`, `global`, `hybrid`, `naive`, `mix`, `bypass`) |
| `kg_insert_text` | Extract entities and relationships from raw text |
| `kg_insert_file` | Ingest a file (text or multimodal via RAG-Anything) |
| `kg_batch_insert` | Bulk insert from a directory |
| `kg_batch_insert_all` | Insert all supported documents in a project |
| `kg_health` | Server health, API key status, data availability |
| `kg_stats` | Node count, edge count, entity types, top entities |
| `kg_get_entities` | Explore the graph by searching entities |

## Third-party MCP servers (configured, not published here)

### Airtable
- **Package:** `@felores/airtable-mcp-server` or Claude Desktop Airtable connector
- **Role:** Read/write records, schema access, structured filtering
- **Pipeline role:** Records Agent (Step 3)

### Slack
- **Package:** `@modelcontextprotocol/server-slack` or Claude Desktop Slack connector
- **Role:** Read channels/DMs, search messages, user profiles, send messages (optional)
- **Pipeline role:** Slack Agent (Step 2)

### GitHub
- **Package:** `@modelcontextprotocol/server-github` + `gh` CLI
- **Role:** PR state, diff, CI check results, review comments
- **Pipeline role:** Diagnostic Agent (Step 4)

### Google Sheets
- **Package:** `mcp-google-sheets`
- **Role:** Shared spreadsheets for tracking, escalation lists
- **Pipeline role:** Supplementary records

### Google Drive
- **Package:** `@piotr-agier/google-drive-mcp`
- **Role:** Search and read shared Docs/Sheets/Slides
- **Pipeline role:** Policy retrieval

### Gmail
- **Package:** `@gongrzhe/server-gmail-autoauth-mcp` or Claude Desktop Gmail connector
- **Role:** Search threads, read drafts, label management
- **Pipeline role:** Email context

## Installation

See `.mcp.json.example` at the repo root for a complete config. The relevant pattern:

```json
{
  "mcpServers": {
    "semantic-rag": { ... local Python process ... },
    "knowledge-graph-rag": { ... local Python process ... },
    "airtable": { ... npx package ... },
    "slack": { ... npx package ... },
    ...
  }
}
```

## Why integrate both custom and third-party

Third-party MCPs give you immediate access to tools the team already uses. Custom servers give you the pieces no off-the-shelf server provides — in this case:

- Session persistence (no third-party does this well)
- Agent output dedup and recall (ops-specific pattern)
- Knowledge graph tailored to your document set
- Project-specific chunking and recency weighting

The combination is more than the sum of its parts: the third-party MCPs bring live data, the custom servers bring memory and reasoning over that data.

## Credentials

**None of the MCP servers listed here store credentials in this repo.** The `.mcp.json.example` shows placeholders only (`YOUR_TOKEN_HERE`). Real credentials go in a local `.mcp.json` which is gitignored.
