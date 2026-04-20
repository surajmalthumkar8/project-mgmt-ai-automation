# Operations Runbook Pattern

## Problem

Ops tooling has lots of magic strings: field IDs, record IDs, select option IDs, channel IDs, endpoint URLs. They differ between tables, between environments, between versions of a platform. Remembering them or re-deriving them each time causes:

- Errors (wrong field ID → bad write → lost data)
- Slowness (look up schema, find the right ID, copy-paste into a call)
- Inconsistency across operators (everyone has their own cheat sheet)

## Pattern

A **single-file runbook** combining:

1. **Constants section** — every ID, token name, endpoint, channel
2. **Filter gotchas** — surprising behaviors of the underlying API
3. **N-step search rule** — exhaustive lookup pattern before declaring "not found"
4. **Named operations (OP-N)** — each with a trigger, step-by-step sequence, code template, and expected output

## Example skeleton

```markdown
# Operations Toolkit

## Constants

### Base & Table IDs
TASK_TABLE   = tbl...
EXPERT_TABLE = tbl...

### Field IDs (Task)
task_id       = fld...
task_status   = fld...
assignee      = fld...

### Select option IDs
In Progress = sel...
Complete    = sel...

## Filter gotchas
1. `contains` fails on linked record fields → use `hasAnyOf` instead
2. Empty string does NOT match `isEmpty` on some field types → test explicitly
...

## The 3-Search Rule
Before declaring a record not found, search by:
1. Exact task ID
2. Branch name or source identifier
3. Linked record path via the join field

---

## OP-1: Look up a person by email

**Trigger:** You have an email, need the record ID

**Step 1 — Search expert table:**
```
records.search(expert_table, filter={email: "user@example.com"})
```

**Step 2 — If not found, search by email keyword:**
```
records.search(expert_table, filter={email: {contains: "user"}})
```

**Output:** Record ID, position, active status

## OP-2: Assign a task (3-step sequence)
...

## OP-3: Sync a task from tracker to source control
...
```

## Why it works

**Single source of truth.** Every operation is documented once. No drift.

**Copy-pasteable.** The operations are directly executable MCP calls or CLI commands. Zero translation between docs and execution.

**Error-resistant.** Hard to hallucinate a field ID that's written down right in front of you.

**Shareable.** New operators come up to speed in hours, not weeks.

**Diffable.** When the platform changes a field ID, you update one file and everyone's operations stay correct.

## What each operation contains

1. **Name** — stable identifier like `OP-5` so it can be referenced ("run OP-5 for this writer")
2. **Trigger** — when should someone run this?
3. **Prerequisites** — what must be true before running?
4. **Steps** — numbered, idempotent where possible
5. **Code templates** — exact MCP calls or commands, with placeholders for the per-invocation values
6. **Expected output** — what does success look like?
7. **Error recovery** — what if Step 2 fails?

## The 3-Search Rule

Before an operation declares "not found", it tries at least three search strategies:

1. Exact match on the obvious key (task ID, PR number, etc.)
2. Partial match on a related field (branch name, source name)
3. Traversal through a linked record

This catches the common case where the thing you're looking for exists but not where you first looked.

## How this connects to the 4-agent pipeline

The runbook operations are the primitive actions the agents use. Step 3 (Records Agent) in the pipeline often runs `OP-1` (look up expert) followed by `OP-N` (query their active tasks). Step 4 (Diagnostic) might run a different runbook entry for the source control platform. The runbook is the actions library; the pipeline is the coordinator.

## Portability

The pattern is platform-agnostic. Replace Airtable-specific examples with Jira, Salesforce, Monday, PagerDuty — the structure stays the same. What changes is the constants section and the specific API syntax in each operation.
