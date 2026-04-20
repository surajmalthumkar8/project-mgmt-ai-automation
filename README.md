# Project Management AI Automation

An operations-assistant stack I built while managing a distributed team of ~50 engineers. Two custom MCP servers, six third-party MCP integrations wired together into a pipeline that gathers context, cross-checks it, drafts responses, and remembers everything across sessions.

If you run ops for a team that's spread across a task tracker, chat, source control, and shared docs, this is the shape of thing you end up wanting.

---

## What's in here

```
.
├── semantic-rag-server/          Custom MCP server: fast semantic search + session memory
├── knowledge-graph-rag-server/   Custom MCP server: graph-based RAG for multi-hop queries
├── team-dashboard/               Static dashboard (Cloudflare Workers), live countdowns
├── docs/                         System design, agent pipeline, MCP patterns
├── examples/                     Generic agent config + operations runbook templates
├── .mcp.json.example             Config for wiring all 8 MCPs into an AI client
└── .env.example                  Placeholder env vars
```

## The shape of the system

```mermaid
flowchart TB
    User([Operator])
    Client[MCP-compatible AI client<br/>Claude Desktop / Claude Code]
    User -->|asks a question| Client

    subgraph Custom [" Custom MCP servers "]
        direction LR
        RAG1[semantic-rag<br/>ChromaDB + SQLite<br/>7 tools]
        RAG2[knowledge-graph-rag<br/>LightRAG<br/>8 tools]
    end

    subgraph ThirdParty [" Third-party MCP servers "]
        direction LR
        AT[Airtable]
        SL[Slack]
        GH[GitHub]
        GS[Sheets]
        GD[Drive]
        GM[Gmail]
    end

    Client --> Custom
    Client --> ThirdParty

    style Custom fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style ThirdParty fill:#23863622,stroke:#3fb950,color:#e1e4e8
```

The client runs an opinionated pipeline across all of these. The two custom servers handle memory and deep reasoning; the six third-party servers bring live data from the tools the team already uses.

## The pipeline

Every operator question flows through the same sequence:

```mermaid
flowchart LR
    Q[Question] --> S0[Step 0<br/>Semantic RAG<br/>form hypothesis]
    S0 --> Parallel{Run in parallel}
    Parallel --> A1[Knowledge<br/>memory]
    Parallel --> A2[Slack<br/>live comms]
    Parallel --> A3[Records<br/>task tracker]
    Parallel --> A4[Diagnostic<br/>source control]
    A1 --> V[Cross-validate<br/>surface conflicts]
    A2 --> V
    A3 --> V
    A4 --> V
    V --> D[Draft response]
    D --> H[Humanize pass<br/>strip AI tells]
    H --> R[Reply]
    H -.persist findings.-> Store[(Agent outputs<br/>RAG store)]
    Store -.next session.-> S0

    style S0 fill:#1f6feb22,stroke:#58a6ff
    style V fill:#f0883e22,stroke:#f0883e
    style H fill:#3fb95022,stroke:#3fb950
    style Store fill:#8b949e22,stroke:#8b949e
```

Three things make it work:

1. **Step 0 runs first, always.** Every question hits the RAG store before any live agent runs. This catches prior decisions and stops the AI from re-deriving what we already know.
2. **Steps 1-4 run in parallel.** The AI client issues all four tool calls in a single turn. Sequential execution would cost 4x the latency.
3. **Agent outputs get persisted back.** Whatever the live agents found becomes searchable in the next session. Context carries.

Full decision tree and error handling in [docs/AGENT-PIPELINE.md](docs/AGENT-PIPELINE.md).

## The two RAG layers, and when to use which

```mermaid
flowchart LR
    subgraph L1 [" Layer 1: semantic-rag "]
        direction TB
        L1A[ChromaDB<br/>vectors]
        L1B[SQLite<br/>sessions + hashes]
        L1A --- L1B
    end
    subgraph L2 [" Layer 2: knowledge-graph-rag "]
        direction TB
        L2A[LightRAG<br/>entities + edges]
        L2B[Pluggable LLM<br/>GitHub/Groq/Gemini]
        L2A --- L2B
    end
    Q[Query] --> L1
    L1 -->|fast path<br/>~2-3ms| R1[Retrieval]
    L1 -.escalate if needed.-> L2
    L2 --> R2[Deep reasoning]

    style L1 fill:#1f6feb22,stroke:#58a6ff
    style L2 fill:#23863622,stroke:#3fb950
```

| | Layer 1 (semantic) | Layer 2 (knowledge graph) |
|---|---|---|
| **Speed** | 2-3 ms | seconds (LLM in the loop) |
| **Use for** | Prior decisions, session history, agent output recall | Multi-hop reasoning, cross-document synthesis |
| **Storage** | ChromaDB vectors, SQLite state | Entity/relationship graph |
| **Example** | "What did we decide about X?" | "Which people worked on tasks blocked by the same tooling issue?" |

Full comparison in [docs/SYSTEM-DESIGN.md](docs/SYSTEM-DESIGN.md).

## Tech stack

| | |
|---|---|
| **MCP framework** | FastMCP (Python) |
| **Vector store** | ChromaDB (HNSW, cosine) |
| **Relational store** | SQLite (WAL mode) |
| **Embeddings** | `sentence-transformers/all-MiniLM-L6-v2` (local, 384-dim) |
| **Knowledge graph** | [LightRAG](https://github.com/HKUDS/LightRAG) |
| **Multimodal docs** | [RAG-Anything](https://github.com/HKUDS/RAG-Anything) (optional) |
| **LLM backends** | GitHub Models, Groq, Gemini, OpenAI, Ollama (pluggable) |
| **Frontend** | Vanilla HTML/CSS/JS, Cloudflare Workers |

## Quick start

```bash
git clone https://github.com/surajmalthumkar8/project-mgmt-ai-automation.git
cd project-mgmt-ai-automation

# Semantic RAG server
cd semantic-rag-server
python -m venv venv && source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python run.py

# Knowledge graph RAG server (new terminal)
cd ../knowledge-graph-rag-server
python -m venv venv && source venv/bin/activate
pip install -e .                                       # or: pip install -e ".[multimodal]"
cp .env.example .env                                   # add your LLM API key
python run.py

# Wire into your MCP client
cp .mcp.json.example .mcp.json
# edit paths and keys, restart client
```

## What I'd point a hiring manager at

- `semantic-rag-server/src/store.py`: the storage layer. Dual DB (ChromaDB + SQLite), thread-safe access, WAL mode, graduated recency weighting, upsert-based dedup with content-hash IDs.
- `semantic-rag-server/src/chunker.py`: markdown-first chunking that preserves heading context and deduplicates across files.
- `knowledge-graph-rag-server/src/server.py`: pluggable LLM backend, six query modes over the graph, optional multimodal ingestion.
- `.mcp.json.example`: how eight MCP servers wire into one pipeline.
- `docs/AGENT-PIPELINE.md`: the pipeline discipline (why Step 0 matters, why steps 1-4 run parallel, how conflicts surface).
- `docs/OPERATIONS-RUNBOOK-PATTERN.md`: a pattern I kept coming back to: a single file containing every field ID, every reusable operation, every filter gotcha, so nothing gets re-derived under pressure.

## Why this exists

You can't scale ops by adding people. You can't scale it by adding dashboards either. What actually moves the needle is giving the operator a system that remembers everything, pulls live state on demand, and catches conflicts before the human has to.

This repo is the version of that system I built. The patterns are more portable than the code itself, swap Airtable for Linear, Slack for Teams, GitHub for GitLab, and the architecture holds.

## License

MIT, see [LICENSE](LICENSE).
