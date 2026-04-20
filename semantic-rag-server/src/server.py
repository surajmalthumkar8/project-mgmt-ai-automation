"""
Semantic RAG MCP Server: semantic search over project knowledge base,
interactions, agent outputs, and chat history. Supports cross-session context
persistence via ChromaDB (vectors) and SQLite (session state).
"""

import glob
import hashlib
import json
import os
import sys

from mcp.server.fastmcp import FastMCP

from .store import RAGStore

# Configuration from environment
DATA_DIR = os.environ.get("RAG_DATA_DIR", os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CHROMA_DIR = os.environ.get("CHROMA_PERSIST_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chroma_data"))
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sessions.db")

# Known source directories to index
MEMORY_DIR = os.path.join(DATA_DIR, "memory")
DOCS_SOURCE_DIR = os.path.join(DATA_DIR, "docs", "source")
DOCS_MEETINGS_DIR = os.path.join(DATA_DIR, "docs", "meetings")
DOCS_SLACK_DIR = os.path.join(DATA_DIR, "docs", "slack")
DOCS_LOOM_DIR = os.path.join(DATA_DIR, "docs", "loom")
CHAT_HISTORY_DIR = os.path.join(DATA_DIR, "chat-history")

# Initialize store
store = RAGStore(chroma_dir=CHROMA_DIR, db_path=DB_PATH)

# Create MCP server
mcp = FastMCP("semantic-rag", instructions="Semantic search over project knowledge base, interactions, agent outputs, and chat history. Supports cross-session context persistence.")


def _collect_files(paths: list[str] = None) -> list[str]:
    """Collect all indexable files from known directories."""
    files = []

    if paths:
        for p in paths:
            if os.path.isfile(p):
                files.append(p)
            elif os.path.isdir(p):
                for ext in ('*.md', '*.txt', '*.jsonl'):
                    files.extend(glob.glob(os.path.join(p, '**', ext), recursive=True))
        return files

    # Default: all known directories
    for directory in [MEMORY_DIR, DOCS_SOURCE_DIR, DOCS_MEETINGS_DIR, DOCS_SLACK_DIR, DOCS_LOOM_DIR]:
        if os.path.isdir(directory):
            for ext in ('*.md', '*.txt'):
                files.extend(glob.glob(os.path.join(directory, '**', ext), recursive=True))

    # Chat history (JSONL)
    if os.path.isdir(CHAT_HISTORY_DIR):
        files.extend(glob.glob(os.path.join(CHAT_HISTORY_DIR, '*.jsonl'), recursive=False))
        # Include subagents
        subagents_dir = os.path.join(CHAT_HISTORY_DIR, 'subagents')
        if os.path.isdir(subagents_dir):
            files.extend(glob.glob(os.path.join(subagents_dir, '*.jsonl'), recursive=False))

    # Index docs-level files (guides, etc.) that aren't in subdirectories
    docs_dir = os.path.join(DATA_DIR, "docs")
    if os.path.isdir(docs_dir):
        for ext in ('*.md', '*.txt'):
            for f in glob.glob(os.path.join(docs_dir, ext)):
                if f not in files:
                    files.append(f)

    # Index root-level text files (epm_hub_messages.txt, etc.)
    for ext in ('*.md', '*.txt'):
        for f in glob.glob(os.path.join(DATA_DIR, ext)):
            basename = os.path.basename(f).lower()
            # Skip CLAUDE.md and PROJECT-INDEX.md (loaded separately by Claude)
            if basename not in ('claude.md', 'project-index.md'):
                if f not in files:
                    files.append(f)

    return files


@mcp.tool()
def ingest_document(path: str = "", content: str = "", title: str = "", source_type: str = "markdown") -> str:
    """Ingest a document into the RAG index.

    Provide either a file path OR inline content with a title.
    For files: reads, chunks, and indexes the file.
    For inline content: stores directly with the given title and source_type.

    Args:
        path: Absolute path to a file to ingest
        content: Inline text content to ingest (use with title)
        title: Title for inline content
        source_type: Type of content (markdown, interaction, chat_history, text)
    """
    if path:
        if not os.path.isfile(path):
            return json.dumps({"error": f"File not found: {path}"})
        count = store.index_file(path)
        return json.dumps({"status": "ok", "path": path, "chunks_indexed": count})
    elif content and title:
        from .chunker import Chunk
        collection = store._get_collection_for_type(source_type)
        chunk_id = f"inline::{title}"
        collection.add(
            ids=[chunk_id],
            documents=[content],
            metadatas=[{
                "source_path": f"inline::{title}",
                "source_type": source_type,
                "section_heading": title,
                "filename": title,
            }]
        )
        return json.dumps({"status": "ok", "title": title, "chunks_indexed": 1})
    else:
        return json.dumps({"error": "Provide either 'path' or both 'content' and 'title'"})


@mcp.tool()
def ingest_agent_output(agent_name: str, query: str, result: str,
                        expert_name: str = "", task_name: str = "",
                        session_id: str = "") -> str:
    """Store an agent's output for cross-session persistence.

    Call this after each agent run (Knowledge, Slack, Airtable, Diagnostic)
    to persist the output so it can be searched in future sessions.

    Args:
        agent_name: Name of the agent (knowledge, slack, airtable, diagnostic)
        query: The query or context that triggered the agent
        result: The agent's output/findings
        expert_name: Name of the expert involved (if applicable)
        task_name: Name of the task involved (if applicable)
        session_id: Current session identifier
    """
    doc_id = store.add_agent_output(
        agent_name=agent_name,
        query=query,
        result=result,
        expert_name=expert_name,
        task_name=task_name,
        session_id=session_id,
    )
    return json.dumps({"status": "ok", "id": doc_id})


@mcp.tool()
def semantic_search(query: str, top_k: int = 5,
                    source_type: str = "", agent_name: str = "",
                    expert_name: str = "", collection_name: str = "",
                    expand: bool = False) -> str:
    """Search the RAG index semantically.

    Searches across all indexed content — memory files, docs, interactions,
    agent outputs, and chat history — using semantic similarity.

    Args:
        query: Natural language search query
        top_k: Number of results to return (default 5, max 20)
        source_type: Filter by source type (markdown, interaction, chat_history, agent_output)
        agent_name: Filter by agent name (knowledge, slack, airtable, diagnostic)
        expert_name: Filter by expert name
        collection_name: Search specific collection (knowledge, interactions, agent_outputs, chat_history)
        expand: Enable query expansion using domain synonyms (default False)
    """
    top_k = min(max(top_k, 1), 20)

    if expand:
        # Query expansion: run multiple variant queries and merge results
        variants = store.expand_query(query)
        all_results = []
        seen_contents = set()
        for variant in variants:
            results = store.search(
                query=variant,
                top_k=top_k,
                source_type=source_type or None,
                agent_name=agent_name or None,
                expert_name=expert_name or None,
                collection_name=collection_name or None,
            )
            for r in results:
                content_hash = hashlib.sha256(r["content"].encode()).hexdigest()
                if content_hash not in seen_contents:
                    seen_contents.add(content_hash)
                    all_results.append(r)
        # Re-sort merged results and trim
        all_results.sort(key=lambda x: x["distance"])
        results = all_results[:top_k]
    else:
        results = store.search(
            query=query,
            top_k=top_k,
            source_type=source_type or None,
            agent_name=agent_name or None,
            expert_name=expert_name or None,
            collection_name=collection_name or None,
        )

    return json.dumps({"results": results, "count": len(results)})


@mcp.tool()
def compile_expert_profile(expert_name: str) -> str:
    """Compile all RAG data for a single expert across all collections.

    Aggregates prior interactions, agent outputs, and knowledge references
    for the named expert. Use this before handling an expert question to
    get full historical context in one call.

    Args:
        expert_name: Name of the person (e.g., "Alex Rivera", "Jordan Lee")
    """
    profile = store.get_expert_history(expert_name)
    return json.dumps({"status": "ok", "profile": profile})


@mcp.tool()
def list_documents(source_type: str = "") -> str:
    """List all indexed documents with their metadata and chunk counts.

    Args:
        source_type: Optional filter (e.g., 'md' to find markdown files)
    """
    docs = store.list_documents(source_type=source_type or None)
    stats = store.get_collection_stats()

    return json.dumps({
        "documents": docs,
        "total_files": len(docs),
        "collection_stats": stats,
    })


@mcp.tool()
def refresh_index(paths: str = "") -> str:
    """Re-index files, only processing those that have changed since last indexing.

    With no arguments, indexes all known source directories:
    - memory/*.md
    - docs/source/*, docs/meetings/*
    - chat-history/*.jsonl

    Args:
        paths: Comma-separated list of specific file/directory paths to index (optional)
    """
    path_list = [p.strip() for p in paths.split(',') if p.strip()] if paths else None
    files = _collect_files(path_list)

    indexed = 0
    skipped = 0
    errors = []
    details = []

    for f in files:
        try:
            was_reindexed, count = store.index_file_if_changed(f)
            if was_reindexed:
                indexed += 1
                details.append({"path": f, "chunks": count})
            else:
                skipped += 1
        except Exception as e:
            errors.append({"path": f, "error": str(e)})

    stats = store.get_collection_stats()

    return json.dumps({
        "status": "ok",
        "files_indexed": indexed,
        "files_skipped_unchanged": skipped,
        "errors": errors,
        "details": details,
        "collection_stats": stats,
        "total_files_scanned": len(files),
    })


@mcp.tool()
def get_session_context(session_id: int = 0) -> str:
    """Get the last session's context for handoff to the current session.

    Returns: summary, open items, pending actions, and last topic from the
    most recent (or specified) session. Includes staleness warning if session
    is older than 48 hours.

    Args:
        session_id: Specific session ID to retrieve (0 = latest)
    """
    session = store.get_latest_session_with_staleness(session_id if session_id > 0 else None)

    if not session:
        return json.dumps({"status": "no_sessions_found", "message": "No previous session context stored."})

    return json.dumps({"status": "ok", "session": session})


@mcp.tool()
def save_session_context(summary: str, open_items: str = "[]",
                         pending_actions: str = "[]", last_topic: str = "") -> str:
    """Save current session context for handoff to the next session.

    Call this at the end of each session to persist what was worked on.

    Args:
        summary: Brief summary of what was done in this session
        open_items: JSON array of open/unresolved items (as string)
        pending_actions: JSON array of actions pending for next session (as string)
        last_topic: The last topic being discussed
    """
    try:
        items = json.loads(open_items) if open_items else []
        actions = json.loads(pending_actions) if pending_actions else []
    except json.JSONDecodeError:
        items = [open_items] if open_items else []
        actions = [pending_actions] if pending_actions else []

    session_id = store.save_session(
        summary=summary,
        open_items=items,
        pending_actions=actions,
        last_topic=last_topic,
    )

    return json.dumps({"status": "ok", "session_id": session_id})


@mcp.tool()
def health_check() -> str:
    """Check RAG server health: ChromaDB responsive, SQLite writable, collection counts.

    Use this at session start to verify the RAG system is operational before
    running the full agent pipeline.
    """
    health = {"status": "ok", "checks": {}}

    # Check ChromaDB collections
    try:
        stats = store.get_collection_stats()
        health["checks"]["chromadb"] = {"status": "ok", "collections": stats}
    except Exception as e:
        health["checks"]["chromadb"] = {"status": "error", "error": str(e)}
        health["status"] = "degraded"

    # Check SQLite
    try:
        session = store.get_latest_session()
        health["checks"]["sqlite"] = {
            "status": "ok",
            "last_session_id": session["id"] if session else None,
        }
    except Exception as e:
        health["checks"]["sqlite"] = {"status": "error", "error": str(e)}
        health["status"] = "degraded"

    # Check indexed file count
    try:
        docs = store.list_documents()
        health["checks"]["indexed_files"] = {"status": "ok", "count": len(docs)}
    except Exception as e:
        health["checks"]["indexed_files"] = {"status": "error", "error": str(e)}

    return json.dumps(health)


@mcp.tool()
def cleanup_old_outputs(max_age_days: int = 30) -> str:
    """Remove agent outputs older than the specified number of days.

    Use this periodically (weekly) to prevent the agent_outputs collection
    from growing unboundedly and diluting search quality.

    Args:
        max_age_days: Remove outputs older than this many days (default 30)
    """
    result = store.cleanup_old_outputs(max_age_days=max_age_days)
    return json.dumps({"status": "ok", **result})


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
