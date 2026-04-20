# Building MCP Servers: Practical Patterns

Lessons from building two production MCP servers. Examples use FastMCP (Python), but the patterns apply to the TypeScript SDK too.

## Structure

```
my-mcp-server/
├── run.py                     # Entry point: python run.py
├── requirements.txt           # or pyproject.toml
├── .env.example
└── src/
    ├── __init__.py
    ├── server.py              # Tool definitions + MCP glue
    ├── store.py               # Storage layer (DB, filesystem, API)
    └── helpers.py             # Anything else
```

Keep tool definitions in `server.py` thin; push the actual logic into `store.py` or dedicated modules. This makes tools easy to test without spinning up MCP.

## Tool design

### Name tools by verb + noun

`semantic_search`, `ingest_document`, `save_session_context`. Not `search`, `ingest`, `save`. The LLM picks tools partly by name; specificity helps.

### Single purpose per tool

Don't combine "search and insert". Make two tools. The LLM chains them.

### Rich docstrings

The MCP client passes the docstring to the model as the tool description. Write it for the model, not the developer:

```python
@mcp.tool()
async def semantic_search(
    query: str,
    top_k: int = 5,
    source_type: str = "",
    collection_name: str = "",
    expand: bool = False
) -> str:
    """Search the RAG index semantically.

    Searches across all indexed content — memory files, docs, interactions,
    agent outputs, and chat history — using semantic similarity.

    Args:
        query: Natural language search query
        top_k: Number of results to return (default 5, max 20)
        source_type: Filter by source type (markdown, interaction, chat_history, agent_output)
        collection_name: Search specific collection (knowledge, interactions, agent_outputs, chat_history)
        expand: Enable query expansion using domain synonyms (default False)
    """
```

### Return structured strings, not raw objects

MCP tools return strings. Serialize to JSON for structured output; it's easier for the LLM to parse consistently than object repr.

## Storage

### Separate concerns

Use ChromaDB for vectors, SQLite for metadata. Trying to do both in one store always ends badly.

### ACID matters for state

Session handoff, file change detection, open items — these need transactions. SQLite with WAL mode gives you that without running a server.

### Lazy init

Don't open your DB connection in module scope. Open it in a context manager each time. MCP servers are long-running and you want clean resource handling.

```python
@contextmanager
def get_conn(db_path: str):
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
    finally:
        conn.close()
```

## Idempotency

Tools often get called multiple times with the same args (user retries, parallel agents hit the same cache miss). Design for it:

- **Upsert, not insert.** Hash the canonical key of the output and use it as the doc ID.
- **Check before write.** If the file hash hasn't changed, skip re-indexing.
- **Return the same thing on re-run.** "Already indexed, 42 chunks" is fine; "ERROR: already exists" is not.

## Error handling

- Never throw raw exceptions to the client. Catch them, log them, return a structured error string.
- Include enough context for the model to know what happened: `"Failed to index foo.md: file not found"` beats `"Error"`.
- For transient errors (rate limits, network), return a "retry" hint. The model will try again or escalate.

## Performance

### Batch operations

ChromaDB accepts batch adds. 100 chunks at a time is a good default. Single adds are slow.

### Cache what you can

Search results have a 5-min TTL in the semantic RAG server. Saves repeated work across agents in the same session.

### Profile before optimizing

Embedding generation is usually the hot path, not the vector DB. `sentence-transformers` on CPU is ~50-100ms per chunk; on GPU it's ~5ms.

## Testing

- **Unit test storage.** Mock nothing; use an in-memory or temp-directory DB.
- **Integration test the MCP surface.** Start the server, send MCP calls, verify responses.
- **Evaluation tests.** For RAG servers, have a fixed set of query → expected chunk mappings and check retrieval quality after changes.

## Logging

Use Python's `logging` with a named logger (`logging.getLogger("semantic-rag.store")`). Log at INFO for ingestion events, DEBUG for queries, WARNING for recovered errors, ERROR for unrecoverable ones. MCP clients don't show logs by default, but operators running the server directly can tail them.

## Deployment

MCP servers run as stdio subprocesses of the AI client. Config:

```json
{
  "mcpServers": {
    "my-server": {
      "type": "stdio",
      "command": "/path/to/venv/bin/python",
      "args": ["/path/to/run.py"],
      "env": { ... }
    }
  }
}
```

Paths must be absolute. Env vars are passed through. Restart the client to pick up changes (MCP servers don't hot-reload).

## Common mistakes

1. **Storing secrets in the server code.** Never. Pass via env vars.
2. **Leaking internal types in tool schemas.** Use primitives: str, int, bool, list. MCP serialization is JSON.
3. **Long-running tool calls.** MCP clients have timeouts (usually 60s). If your tool takes longer, batch it or return a job ID + poll.
4. **Tools with overlapping purposes.** "search_memory" and "find_in_memory" will confuse the model. Have one.
5. **Breaking changes without versioning.** Tool args and return types are part of the API. Add new tools; don't mutate old ones.
