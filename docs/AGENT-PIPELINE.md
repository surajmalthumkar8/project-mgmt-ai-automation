# 4-Agent Orchestration Pipeline

The pipeline is the heart of the automation. It forces the AI to gather verified context from multiple sources before drafting any response.

## The sequence

```mermaid
flowchart TB
    Q[Operator question]
    Q --> S0[Step 0: semantic RAG<br/>form hypothesis from prior context]
    S0 --> Fan{ }
    Fan --> S1[Step 1: Knowledge<br/>memory files, docs]
    Fan --> S2[Step 2: Slack<br/>channels, DMs, announcements]
    Fan --> S3[Step 3: Records<br/>task tracker live state]
    Fan --> S4[Step 4: Diagnostic<br/>source control, CI]
    S1 --> S5[Step 5: cross-validate<br/>surface conflicts]
    S2 --> S5
    S3 --> S5
    S4 --> S5
    S5 --> S6[Step 6: draft<br/>in operator voice]
    S6 --> S7[Step 7: humanize<br/>strip AI tells]
    S7 --> Out[Reply to operator]
    S7 -.persist findings.-> Next[(next session's<br/>Step 0 RAG)]

    style S0 fill:#1f6feb22,stroke:#58a6ff,color:#e1e4e8
    style S5 fill:#f0883e22,stroke:#f0883e,color:#e1e4e8
    style S7 fill:#3fb95022,stroke:#3fb950,color:#e1e4e8
    style Fan fill:none,stroke:none
    style Next fill:#8b949e22,stroke:#8b949e,color:#e1e4e8
```

Steps 1-4 run in parallel. Everything else is sequential.

## Why it's mandatory

Skipping Step 0 means answering from the model's memory instead of verified context. That's how you get confident-sounding wrong answers.

Skipping any of Steps 1-4 means responding without the live state of the relevant system. For a question about a task, the answer lives in the tracker, the chat, and the source control, not any one of them alone.

Skipping Step 5 means missing conflicts (e.g., "tracker says in progress but source control says merged"). Those conflicts are often the whole story.

## Parallelism

Steps 1-4 **must** run in parallel. The AI client issues all four tool calls in a single response turn. Sequential execution wastes time (N × single-call latency instead of single-call latency) and changes the feel of the interaction.

The only sequential dependency is Step 0 → Steps 1-4, because the RAG hypothesis informs what the agents look for.

## Per-agent roles

### Knowledge agent (memory files)
Search local memory files and documented patterns. Returns the "hypothesis" layer: what do we already know about this?

### Slack agent (live communication)
Search relevant channels for the expert's name, task name, or error pattern. Check for recent announcements that override older docs. This is how newer decisions beat stale memory.

### Records agent (Airtable or equivalent)
Pull the expert's live record and any referenced task. This is the source of truth for records, status, assignments, timestamps.

### Diagnostic agent (GitHub or equivalent)
Pull PR state, CI results, merge status, author. Catches desyncs between the tracker and source control (a common failure mode).

## Cross-validation (Step 5)

Takes the parallel agent outputs plus the Step 0 RAG results and looks for conflicts:

- Does the tracker's status match what source control shows?
- Does the assigned expert match the PR author?
- Does Slack have a recent announcement that overrides the docs?
- Does a prior session's agent output contradict what we just found?

Conflicts don't halt the pipeline, they get surfaced in the draft so the operator can see them.

## Drafting (Step 6)

The response is written in the operator's voice, not the AI's default. This means:

- Short sentences
- No filler ("I understand your concern", "don't hesitate to reach out")
- Specific findings, not vague acknowledgments
- An explicit next step when something is unresolved

## Humanizer (Step 7)

A dedicated pass strips common AI patterns:

- Em dashes, double hyphens (`—`, `--`)
- Synonym cycling (using 3 different synonyms for the same concept in one paragraph)
- False ranges ("around X to Y" when X and Y aren't on a scale)
- Rule of three (forcing lists into groups of three)
- Inflated significance ("a pivotal moment", "a testament to")
- AI vocabulary ("delve", "tapestry", "underscore", "showcase")

This stage is the difference between a response that sounds like ChatGPT and one that sounds like a human.

## Persistence

Every agent output is ingested back into the semantic RAG (`ingest_agent_output`) so the next session sees it. This is how the system "remembers" context across days.

## Pipeline depth (conditional)

Not every question needs the full pipeline:

- **Full pipeline** (RAG + all 4 agents): any question involving a person, task, status, error, or metric. This is the default.
- **Lightweight pipeline** (RAG + Knowledge + Slack only): pure policy / process questions with zero expert name, zero task context, zero status question.

When in doubt, run full. Step 0 RAG is always mandatory regardless.

## Error handling

Agents can fail (MCP rate limit, auth timeout, network error). The pipeline handles this:

- One retry per agent per question
- If an agent fails after retry, flag the response as "degraded confidence"
- If 2+ agents fail, recommend manual verification
- Never present stale RAG data as current without labeling it

## Why this pattern is portable

Replace "Slack" with "Zendesk", "Airtable" with "Jira", "GitHub" with "GitLab", the pipeline is unchanged. The only requirement: each data source exposes an MCP server or equivalent callable interface.
