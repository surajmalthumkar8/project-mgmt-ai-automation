# Example Agent Configuration

Each agent in the 4-agent pipeline is just a prompt + a set of MCP tools it's allowed to use. Here's a generic template.

## Template

```yaml
name: slack
role: Live communication context
when_to_run: Any question about a person, issue, or recent change
tools:
  - slack.slack_read_channel
  - slack.slack_search_public
  - slack.slack_read_thread
inputs:
  - channel_ids: [primary channels to scan]
  - search_terms: [person name, task name, error keyword]
outputs:
  - Relevant recent messages
  - Any announcements that override older docs
  - Escalations related to the query
escalation:
  - If channel returns rate-limit, retry once then flag unavailable
  - Never claim "no news" on a rate-limited response
```

## Example: Knowledge agent

```yaml
name: knowledge
role: Source-of-truth from memory files + docs
when_to_run: Every question (always Step 1)
tools:
  - semantic-rag.semantic_search
  - filesystem.read_file (for deep reads when RAG hits a specific file)
inputs:
  - query: the user's question reformulated as a search query
  - expert_name: optional anchor
outputs:
  - Relevant memory file chunks
  - Documented patterns / prior decisions
  - Pre-drafted responses for known questions
escalation:
  - If RAG returns no results, fall back to listing indexed files
  - Never hallucinate content that's not in the RAG results
```

## Example: Records agent

```yaml
name: records
role: Live state from the team's task tracker
when_to_run: Any question involving a person's tasks, status, metrics
tools:
  - airtable.list_records_for_table
  - airtable.search_records
inputs:
  - filter_formula: constrained by pod / status / expert
  - field_ids: only the fields we need
outputs:
  - Expert's live record (status, active tasks, days inactive)
  - Task's live record (status, timestamps, linked expert, PR)
escalation:
  - If filter returns 0 unexpectedly, log "query may have failed"
  - If auth fails, try alternate auth path (e.g., MCP vs CLI) once
```

## Example: Diagnostic agent

```yaml
name: diagnostic
role: Source control state (PR, CI, merge)
when_to_run: Any question involving a task, PR, or error
tools:
  - github.get_pull_request
  - github.list_workflow_runs
  - github.get_issue_comments
inputs:
  - repo: derived from task record or explicit in query
  - pr_number: from AT linked field or branch name parsing
outputs:
  - PR state (open, merged, closed, draft)
  - CI check results, failure logs
  - Review state, pending blockers
escalation:
  - If gh API rate-limited, batch retry with exponential backoff
  - Never assume merge state from stale data; always hit the API
```

## Coordination

All agents in the pipeline run in parallel after Step 0 (RAG hypothesis). The coordinator (the AI client running the pipeline) issues all four tool calls in a single response turn and aggregates the results.

See [../docs/AGENT-PIPELINE.md](../docs/AGENT-PIPELINE.md) for the full pipeline design.
