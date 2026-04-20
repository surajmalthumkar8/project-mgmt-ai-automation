# Session Persistence

## The problem

AI assistants forget. Every session starts with the context window cleared. For long-running ops work — investigations that span days, multi-stakeholder escalations, slow-moving incidents — this is a real problem. Re-gathering context every session wastes time and loses nuance.

## The approach

Two primitives:

1. **`save_session_context`** — at end of session, write `(summary, open_items, pending_actions, last_topic)` to SQLite.
2. **`get_session_context`** — at start of next session, restore it.

Plus:

3. **`ingest_agent_output`** — every agent run writes its output to ChromaDB, keyed by `(agent_name, expert_name, query)`. These become semantically searchable in later sessions.

## What gets saved

### Session context (SQLite, one row per session)

```
session_id      INTEGER PRIMARY KEY
timestamp       TEXT (ISO 8601 UTC)
summary         TEXT (what was done this session)
open_items      TEXT (JSON array of unresolved things)
pending_actions TEXT (JSON array of things for next session)
last_topic      TEXT (the thing being discussed when session ended)
```

### Agent outputs (ChromaDB, many per session)

Each ingest stores:
- `content` — the actual finding
- `agent_name` — knowledge, slack, records, diagnostic, etc.
- `query` — the triggering question
- `expert_name`, `task_name` — optional context anchors
- `session_id` — which session it came from
- `timestamp` — when it was saved

## What gets loaded

At session start:

1. `get_session_context()` → returns the most recent session's summary, open items, pending actions
2. If the session is >48 hours old, flag it as stale (context might have changed)

During the session:

1. Every user question triggers a `semantic_search` on prior `agent_outputs`
2. The model now sees "last time you asked about this, here's what we found" before running live agents

## Upsert-based dedup

Agent outputs use a **content hash** as the doc ID:

```python
doc_id = hashlib.sha256(
    f"{agent_name}::{expert_name}::{query[:500]}".encode()
).hexdigest()[:16]
```

Re-running the same agent for the same person with the same query **updates** the existing entry. No duplicates.

This is important because agents get re-run all the time (user retries, parallel lookups, cache misses). Without dedup, the index bloats with near-duplicates.

## Staleness handling

Sessions have a freshness TTL. If the last session was >48 hours ago:

- `get_session_context` returns `is_stale: True`
- The client prompt warns the model: "context may be outdated, verify before acting"
- The model checks Airtable / Slack / source control before trusting cached state

This prevents the "I thought X was still Y" category of error.

## Cleanup

`cleanup_old_outputs(max_age_days=30)` prunes agent outputs older than 30 days. Session context rows don't get pruned — they're small and historically useful.

## Why this changes the interaction

Without persistence:
- Every session starts at zero
- Operators re-explain context constantly
- Long investigations fragment

With persistence:
- Operators resume where they left off
- The model proactively recalls related prior work
- Multi-day investigations feel like one continuous thread

## Implementation detail: thread safety

Sessions table uses the same SQLite connection pattern as the file hash table — a context manager with WAL mode for concurrent reads. Session writes are single-writer (one per session end) so no contention issues.

Agent output writes go through ChromaDB, which handles concurrent writes. Each write is an upsert, so even if two agents ingest simultaneously with the same key, the result is deterministic.

## Portability

The pattern works for any LLM application that:
- Has a long-lived interaction (multi-session workflow)
- Accumulates structured findings over time
- Benefits from "what did we figure out last time"

Beyond ops: customer support threads, research projects, incident investigations, coding agents that span multiple refactors.
