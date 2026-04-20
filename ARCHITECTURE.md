# Architecture

## The problem

Running ops for a distributed team means you spend your day answering questions. Where is this task? Why did we decide that? What's the latest on this writer? What happened to that PR?

The information you need is always split across four or five places: a task tracker, a chat tool, source control, shared docs, maybe email. Finding it is slow. Holding it in your head across weeks is impossible. And asking an AI to help is only useful if the AI can reach those systems and remember what it found last time.

This system was my answer to that.

## The three layers

```mermaid
flowchart TB
    Client[MCP-compatible AI client]

    subgraph Orchestration [" Orchestration "]
        direction LR
        P0[Step 0: RAG hypothesis]
        P1[Steps 1-4: parallel agents]
        P2[Step 5: cross-validate]
        P3[Step 6: draft]
        P4[Step 7: humanize]
        P0 --> P1 --> P2 --> P3 --> P4
    end

    subgraph Data [" Data "]
        direction LR
        Custom[2 custom MCPs<br/>semantic + KG RAG]
        Third[6 third-party MCPs<br/>Airtable, Slack, GH,<br/>Sheets, Drive, Gmail]
    end

    subgraph Persistence [" Persistence "]
        direction LR
        Chroma[(ChromaDB<br/>vectors)]
        SQL[(SQLite<br/>sessions + hashes)]
        KG[(Knowledge graph)]
    end

    Client --> Orchestration
    Orchestration <--> Data
    Orchestration -.writes findings.-> Persistence
    Persistence -.reads prior context.-> Orchestration

    style Orchestration fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style Data fill:#23863622,stroke:#3fb950,color:#e1e4e8
    style Persistence fill:#8b949e22,stroke:#8b949e,color:#e1e4e8
```

**Data layer.** Eight MCP servers. Two I built (semantic RAG and knowledge-graph RAG). Six are third-party integrations that expose the tools the team already uses: Airtable, Slack, GitHub, Google Sheets, Google Drive, Gmail.

**Orchestration layer.** A pipeline that runs for every operator question. Semantic RAG first to form a hypothesis. Four live agents in parallel to collect current state. Cross-validation to surface conflicts. Draft, then humanize.

**Persistence layer.** Every agent finding gets written back to the RAG stores. The next session starts with full context on what was learned last time.

## Why two RAG layers

```mermaid
flowchart LR
    Q[Operator question]
    Q --> L1[Layer 1<br/>semantic-rag]
    L1 -->|fast answer| R1[Done]
    L1 -->|needs reasoning| L2[Layer 2<br/>knowledge-graph-rag]
    L2 --> R2[Deep answer]

    style L1 fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style L2 fill:#23863622,stroke:#3fb950,color:#e1e4e8
```

A single retrieval strategy doesn't cover the full range of what you ask in ops work. Flat semantic search is fast but shallow. Knowledge graphs are powerful but slow and expensive.

Running both, with the fast layer first and the graph as an escalation path, gets you the best of each.

| | semantic-rag | knowledge-graph-rag |
|---|---|---|
| Latency | 2-3 ms per query | seconds (LLM in the loop) |
| Best at | Prior decisions, session recall, agent output lookups | Multi-hop reasoning, cross-document synthesis, entity queries |
| Storage | ChromaDB vectors, SQLite metadata | Graph of entities and relationships |
| Example | "What did we decide about X last week?" | "Which writers worked on tasks blocked by the same tooling issue?" |
| Inputs | Markdown, text, JSONL | Anything; optional PDF/PPTX/DOCX via RAG-Anything |
| Query modes | Single semantic search | 6 modes: local, global, hybrid, naive, mix, bypass |

Full trade-offs in [docs/SYSTEM-DESIGN.md](docs/SYSTEM-DESIGN.md).

## Storage model

```mermaid
flowchart LR
    subgraph ChromaDB [" ChromaDB (vectors) "]
        direction TB
        C1[knowledge]
        C2[interactions]
        C3[agent_outputs]
        C4[chat_history]
    end

    subgraph SQLite [" SQLite (state) "]
        direction TB
        S1[sessions]
        S2[file_checksums]
    end

    Ingest[ingest_document] --> ChromaDB
    Ingest -.SHA256.-> S2
    Search[semantic_search] --> ChromaDB
    Session[save/get session context] --> S1

    style ChromaDB fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style SQLite fill:#8b949e22,stroke:#8b949e,color:#e1e4e8
```

Semantic RAG uses two stores because neither one alone is enough:

- **ChromaDB** holds vectors across four collections (`knowledge`, `interactions`, `agent_outputs`, `chat_history`). Filterable by collection for targeted queries.
- **SQLite** holds state that needs transactions: session handoff, file hashes for change detection, open items, pending actions. WAL mode, context-manager access for safe concurrent reads.

Every ingest computes SHA256 of the source file before adding to ChromaDB. The hash only gets written to SQLite after a successful add, so partial failures are self-healing on the next `refresh_index`.

## The 4-agent pipeline

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant Client as AI client
    participant RAG as semantic-rag
    participant Know as Knowledge
    participant Slack
    participant Records
    participant Diag as Diagnostic
    participant CV as Cross-validate

    User->>Client: question
    Client->>RAG: Step 0: semantic_search (form hypothesis)
    RAG-->>Client: prior context + decisions

    par Parallel data collection
        Client->>Know: search memory files
        Client->>Slack: search channels, DMs
        Client->>Records: pull live tracker state
        Client->>Diag: pull PR / CI state
    end

    Know-->>Client: documented patterns
    Slack-->>Client: recent announcements
    Records-->>Client: current record state
    Diag-->>Client: source control state

    Client->>CV: Step 5: look for conflicts
    CV-->>Client: flagged mismatches

    Client->>Client: Step 6: draft in operator voice
    Client->>Client: Step 7: humanize (strip AI tells)
    Client-->>User: response

    Client->>RAG: persist findings for next session
```

Three rules make this work:

**Step 0 is non-negotiable.** Every question hits semantic RAG first, even the ones that look simple. It's how the system catches prior decisions instead of re-deriving them.

**Steps 1-4 run in parallel.** All four agent tool calls go out in a single response turn. Sequential execution would be 4x the latency and changes the feel of the interaction.

**Step 5 is where conflicts live.** "Tracker says in progress, source control says merged." "Chat says blocked, records says active." Those mismatches are usually the whole story.

Full decision tree and error handling in [docs/AGENT-PIPELINE.md](docs/AGENT-PIPELINE.md).

## Session persistence

Most AI assistants forget everything when the session ends. For ops work that spans days (investigations, slow escalations, multi-stakeholder issues), that's a real problem.

This system persists two things:

**Agent outputs.** Every tool finding gets written to the `agent_outputs` collection with a content-hash ID. Re-running the same agent with the same query updates the existing entry instead of duplicating. Same question next week, you get the prior answer plus anything new.

**Session context.** A row per session in SQLite: summary, open items, pending actions, last topic. New session starts with `get_session_context()` to restore the last handoff. Staleness gets flagged for sessions older than 48 hours so nothing treats week-old state as current.

The difference is noticeable. "What did we decide about that stuck PR last week" goes from a 20-minute investigation to a 2-second lookup.

Deep dive in [docs/SESSION-PERSISTENCE.md](docs/SESSION-PERSISTENCE.md).

## Pluggable LLM backends

The knowledge-graph server uses an LLM for entity and relationship extraction. It's pluggable via env var:

```
LIGHTRAG_LLM_BACKEND=github    # GitHub Models: free, structured output, default
LIGHTRAG_LLM_BACKEND=groq      # Fast inference, no structured output
LIGHTRAG_LLM_BACKEND=gemini    # Google Gemini
LIGHTRAG_LLM_BACKEND=openai    # OpenAI
LIGHTRAG_LLM_BACKEND=ollama    # Local models
```

Embeddings are always local (`sentence-transformers/all-MiniLM-L6-v2`, 384-dim). That keeps costs near zero on the vector side while giving you flexibility on the reasoning side.

## Portable by design

Nothing about this is tied to a specific tool or stack. Swap Airtable for Linear, Slack for Teams, GitHub for GitLab, and the architecture still holds. The pipeline doesn't care what's on the other end of each MCP server, only that there is one.

Same patterns apply to incident response, customer success, compliance review, and most other ops-heavy roles.
