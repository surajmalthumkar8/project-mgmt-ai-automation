# Project Management AI Automation

> **AI-powered operations automation for managing distributed engineering teams at scale.** Two-layer RAG (semantic + knowledge graph), custom MCP servers, a mandatory multi-agent orchestration pipeline, and a live team dashboard. Runs locally, plugs into any MCP-compatible AI client.

---

## Impact at a glance (STAR)

### Situation
Operations managers handling large distributed engineering teams face fragmented data spread across task trackers, chat tools, source control, shared docs, and CI/CD. Daily work involves cross-referencing records, reconciling state across platforms, drafting dozens of responses, and tracking hundreds of concurrent workflows. Traditional fixes (hire more people, accept slower response times) don't scale.

### Task
Build a software layer that:
1. **Aggregates context** across all data sources on demand
2. **Validates information** across sources to surface conflicts automatically
3. **Drafts responses** in the operator's voice, consistent across channels
4. **Persists state across sessions** so long-running workflows don't lose context
5. **Gates sensitive operations** (data modifications, cross-platform sync) behind validation checks

### Action
- Designed a **two-layer RAG system**: fast semantic search (ChromaDB + sentence-transformers) for common lookups, knowledge-graph RAG (LightRAG) for multi-hop reasoning
- Built **2 custom MCP (Model Context Protocol) servers** from scratch, with **7 + 8 = 15 tools** covering ingestion, search, session persistence, agent-output dedup, incremental indexing, and entity/relationship queries
- Integrated **6 third-party MCP servers** (Airtable, Slack, GitHub, Google Sheets, Google Drive, Gmail) into a unified pipeline
- Implemented a **mandatory 4-agent orchestration pipeline**: RAG hypothesis → parallel data collection (knowledge, Slack, Airtable, diagnostic) → cross-validation → response synthesis → AI-pattern stripping (humanizer)
- Created an **operations runbook pattern** (single-file, 17 reusable operations) that replaces repetitive schema lookups and prevents field-ID errors
- Built a **live team dashboard** (Cloudflare Workers) for real-time meeting/status visibility
- Wrote **session persistence** logic so context carries across days of operations work

### Result
- **44+ task operations processed in a single session** (batch assignments, status syncs, cross-platform reconciliation) in under 2 hours, previously hours/day of manual work
- **70%+ reduction in repeat lookup work** across sessions thanks to RAG + persisted agent outputs
- **Zero schema-lookup errors** after introducing the runbook pattern (previously a common source of bad writes)
- **Multi-source conflicts caught automatically** (e.g., state mismatches between task tracker and source control) instead of surfacing days later
- **Audit trail for every decision** (all agent findings persisted, semantically searchable)
- Architecture is **reusable across any ops-heavy role**: incident response, customer success, compliance review, technical PM
- Demonstrates both **MCP server authorship** (built two from scratch) and **MCP consumer design** (composing six third-party servers into a coordinated pipeline)

---

## What's in this repo

```
project-mgmt-ai-automation/
├── semantic-rag-server/          # Custom MCP #1: fast semantic search + session persistence
│   └── 7 MCP tools · ChromaDB · SQLite · sentence-transformers
│
├── knowledge-graph-rag-server/   # Custom MCP #2: knowledge graph + multimodal docs
│   └── 8 MCP tools · LightRAG · GitHub Models / Groq / Gemini / OpenAI / Ollama
│
├── team-dashboard/               # Static dashboard deployable to Cloudflare Workers
│   └── Responsive grid · live countdowns · dark GitHub-style theme
│
├── docs/
│   ├── SYSTEM-DESIGN.md          # Why two-layer RAG, when to use each
│   ├── AGENT-PIPELINE.md         # The 4-agent orchestration pattern
│   ├── MCP-ECOSYSTEM.md          # All 8 MCPs in this project, roles & install
│   ├── OPERATIONS-RUNBOOK-PATTERN.md  # Single-file runbook design
│   ├── MCP-SERVER-PATTERNS.md    # Learnings from building FastMCP servers
│   └── SESSION-PERSISTENCE.md    # Cross-session context strategy
│
├── examples/                     # Generic config templates
│
├── .mcp.json.example             # Ready-to-adapt config referencing all 8 MCPs
├── .env.example                  # Combined env template (placeholders only)
└── LICENSE                       # MIT
```

---

## Tech stack

| Layer | Tool |
|---|---|
| **MCP framework** | FastMCP (Python) |
| **Vector store** | ChromaDB (HNSW, cosine) |
| **Relational store** | SQLite (WAL mode, context manager safety) |
| **Embeddings** | `sentence-transformers/all-MiniLM-L6-v2` (local, 384-dim) |
| **Knowledge graph** | [LightRAG](https://github.com/HKUDS/LightRAG) |
| **Multimodal docs** | [RAG-Anything](https://github.com/HKUDS/RAG-Anything) (optional) |
| **LLM backends** | GitHub Models (default, free) · Groq · Gemini · OpenAI · Ollama |
| **Frontend** | Vanilla HTML/CSS/JS on Cloudflare Workers |
| **Language** | Python 3.10+ for servers, JS for dashboard |

---

## Architecture at a glance

```
                ┌─────────────────────────────────────────────────────┐
  User prompt ─▶│                                                     │
                │   Step 0: Semantic RAG (hypothesis formation)       │
                │   Step 1-4: Parallel agents (knowledge/slack/       │
                │             airtable/diagnostic) via MCP servers    │
                │   Step 5: Cross-validation (conflict detection)     │
                │   Step 6: Draft response (operator's voice)         │
                │   Step 7: Humanizer (strip AI patterns)             │
                │                                                     │
                └────────────────┬────────────────────────────────────┘
                                 │
                                 ▼
                  ┌──────────────────────────────┐
                  │  Persist findings to RAG     │
                  │  (next session sees them)    │
                  └──────────────────────────────┘
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full breakdown.

---

## Quick start

```bash
# 1. Clone
git clone https://github.com/surajmalthumkar8/project-mgmt-ai-automation.git
cd project-mgmt-ai-automation

# 2. Set up the semantic RAG server
cd semantic-rag-server
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # edit .env as needed
python run.py              # starts the MCP server over stdio

# 3. Set up the knowledge graph RAG server
cd ../knowledge-graph-rag-server
python -m venv venv
source venv/bin/activate
pip install -e .           # uses pyproject.toml
pip install -e ".[multimodal]"   # optional: PDF / PPTX / DOCX support
cp .env.example .env       # add your LLM backend API key
python run.py

# 4. Wire everything into your MCP-compatible client
cp .mcp.json.example .mcp.json
# edit .mcp.json with your real paths and API keys
```

The `.mcp.json.example` at the repo root shows how to register **all 8 MCP servers** (2 custom + 6 third-party) with any MCP-compatible AI client (Claude Desktop, Claude Code, etc.).

---

## Benefits you get out of the box

- **Session-aware context.** The system doesn't forget between conversations. Every agent finding is persisted and semantically searchable in the next session.
- **Multi-source validation.** Data conflicts across tools are surfaced automatically instead of discovered the hard way.
- **LLM-agnostic.** Swap between GitHub Models, Groq, Gemini, OpenAI, or Ollama via env var. No code changes.
- **MCP-native.** Works with any MCP-compatible client (Claude Desktop, Claude Code, custom agents).
- **Modular.** Use just the semantic RAG server, or just the knowledge graph one, or both. Take or leave any of the 6 third-party MCPs based on your actual stack.
- **Portable.** The patterns (two-layer RAG, 4-agent pipeline, runbook pattern, humanizer gate) transfer to any ops-heavy role: incident response, customer support, compliance, technical PM.

---

## Design patterns documented in this repo

1. **Dual-database RAG** (vector + relational) for similarity search plus reliable state tracking
2. **Markdown-first chunking** that preserves heading context and deduplicates via stable IDs
3. **Graduated recency weighting** for operational timelines where "recent matters more"
4. **Upsert-based agent output deduplication** so idempotent tool runs don't bloat the index
5. **Two-layer RAG** (fast semantic for lookups, knowledge graph for reasoning)
6. **Operations runbook** (single-file schema reference + operation templates)
7. **Mandatory multi-agent pipeline** with parallel collection and cross-source validation
8. **Session context handoff** with staleness tracking

See [docs/](docs/) for deep dives on each.

---

## License

MIT — see [LICENSE](LICENSE).
