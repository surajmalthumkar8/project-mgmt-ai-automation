# Architecture

## System overview

The project solves a single problem: **give an AI operator complete, validated context across every tool a distributed team uses, with memory that persists across sessions.**

It does that with three layers:

1. **Data layer** — eight MCP servers (2 custom, 6 third-party) exposing structured tools over task trackers, chat, source control, docs, email, and a custom knowledge base.
2. **Orchestration layer** — a mandatory 4-agent pipeline that parallelizes data collection, cross-validates, and synthesizes.
3. **Persistence layer** — semantic RAG + knowledge graph RAG remember every finding so the next session starts with full context.

```
┌───────────────────────────────────────────────────────────────────────────┐
│                          MCP-COMPATIBLE AI CLIENT                         │
│              (Claude Desktop, Claude Code, or any MCP host)              │
└────────────────────────────────────┬──────────────────────────────────────┘
                                     │
                ┌────────────────────┼────────────────────┐
                │                    │                    │
                ▼                    ▼                    ▼
      ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐
      │  Semantic RAG   │  │ Knowledge Graph │  │ 6 x third-party │
      │  (custom)       │  │    RAG (custom) │  │   MCP servers   │
      │                 │  │                 │  │                 │
      │  7 tools        │  │  8 tools        │  │  Airtable,Slack │
      │  ChromaDB+SQLite│  │  LightRAG       │  │  GH, GSheets,   │
      │                 │  │                 │  │  GDrive, Gmail  │
      └────────┬────────┘  └────────┬────────┘  └────────┬────────┘
               │                    │                    │
               └────────────────────┼────────────────────┘
                                    │
                                    ▼
                  ┌─────────────────────────────────┐
                  │  4-Agent Pipeline (enforced)    │
                  │                                 │
                  │  0. RAG hypothesis              │
                  │  1. Knowledge agent (memory)    │
                  │  2. Slack agent (live comms)    │
                  │  3. Airtable agent (records)    │
                  │  4. Diagnostic agent (GitHub)   │
                  │  5. Cross-validate              │
                  │  6. Draft in operator voice     │
                  │  7. Humanize (strip AI tells)   │
                  └────────────────┬────────────────┘
                                   │
                                   ▼
                   ┌──────────────────────────────┐
                   │  Persist back to RAG layers  │
                   │  (available to next session) │
                   └──────────────────────────────┘
```

## Why two RAG layers

The two servers are complementary, not redundant.

| Capability | Semantic RAG | Knowledge Graph RAG |
|---|---|---|
| **Speed** | ~2-3ms per query | Slower (LLM in the loop) |
| **Best for** | Quick lookups, session history, agent output recall | Multi-hop reasoning, cross-document synthesis |
| **Storage** | ChromaDB (vectors) + SQLite (sessions) | Graph of entities and relationships |
| **Queries** | "What did we decide about X?" "Show me last session's agent findings." | "Which people worked on tasks that were blocked by tooling issues?" |
| **Inputs** | Markdown, text, JSONL | Anything the LLM can extract entities from; optional PDF/PPTX/DOCX via RAG-Anything |
| **Modes** | Single-query semantic search | 6 query modes: `local`, `global`, `hybrid`, `naive`, `mix` (default), `bypass` |

**Rule of thumb:**
- Always hit the semantic RAG first (cheap, fast).
- Escalate to the knowledge graph for deep reasoning queries or when multi-document synthesis is needed.

See [docs/SYSTEM-DESIGN.md](docs/SYSTEM-DESIGN.md) for detailed trade-offs.

## Storage model

The semantic RAG server uses a **dual-database pattern**:

- **ChromaDB** holds the vectors. Four collections: `knowledge`, `interactions`, `agent_outputs`, `chat_history`.
- **SQLite** holds state that needs ACID guarantees: file hashes (for change detection), sessions, open items, pending actions.

Why both: ChromaDB alone doesn't give you reliable "has this file changed since last index" detection, and SQLite alone gives you no vector search. The SQLite access goes through a thread-safe context manager with WAL mode for concurrent reads.

Every ingest also computes SHA256 of the source file *before* adding to ChromaDB. The hash is only written to SQLite after a successful add, so partial failures can be detected and retried on the next `refresh_index`.

## The 4-agent pipeline

The pipeline is enforced at the prompt level in the AI client. See [docs/AGENT-PIPELINE.md](docs/AGENT-PIPELINE.md) for the full decision tree, but the rules are:

1. **Step 0 (RAG search) is mandatory** before anything else — even for questions that seem simple. This catches prior context and prevents re-deriving what we already know.
2. **Steps 1-4 run in parallel**, not sequentially. The AI client issues all tool calls in one response turn.
3. **Step 5 (cross-validation)** is where conflicts surface (e.g., Airtable says "in progress" but GitHub says "merged").
4. **Step 6 (draft)** uses the operator's voice, not the AI's default.
5. **Step 7 (humanize)** strips AI patterns (em dashes, synonym cycling, filler phrases, rule-of-three, etc.) via a dedicated skill.

## Session persistence

Every agent output is persisted to the semantic RAG's `agent_outputs` collection via `ingest_agent_output(agent_name, query, result, ...)`. The ingest is **upsert-based**: re-running the same query updates the existing entry instead of duplicating. Keyed on a hash of `(agent_name, expert_name, query)`.

At session start, the client calls `get_session_context()` to restore the previous session's summary, open items, and pending actions. At session end, `save_session_context()` writes the new state. Staleness is tracked (sessions >48h old trigger a warning).

This means the system remembers decisions, open problems, and cross-references across days or weeks of ops work. It's the difference between "what did we decide about that stuck PR last week" being answerable in 2 seconds versus 20 minutes.

## Pluggable LLM backends

The knowledge graph RAG server decouples the LLM (used for entity extraction and graph queries) from the embedder (used for vector similarity). The LLM is pluggable via env var:

- `github` → GitHub Models (free, supports structured output, recommended default)
- `groq` → Groq (fast inference, no structured output — insert only)
- `gemini` → Google Gemini
- `openai` → OpenAI
- `ollama` → Local models

Embeddings are always the local `all-MiniLM-L6-v2` (fast, free, no API needed). This keeps cost low while giving flexibility on the reasoning side.

## Why this is portable

Nothing in this architecture is tied to a specific company, tool, or stack. The patterns work for:

- **Incident response** — Slack/GitHub/PagerDuty instead of Slack/GitHub/Airtable
- **Customer success** — CRM/Zendesk/Intercom instead of Airtable/Slack/GitHub
- **Compliance review** — docs/audit-trail/ticketing instead of memory/Slack/tracker
- **Technical project management** — GitHub/Linear/Slack

Swap MCP servers, keep the 4-agent pipeline, keep the two-layer RAG, keep the runbook pattern.
