"""
LightRAG + RAG-Anything MCP Server
Layer 2 RAG: Knowledge graph-based retrieval with multimodal document support.
Runs alongside the existing ChromaDB MCP server (Layer 1).
"""

import json
import os
import sys
import asyncio
import glob
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# Configuration from environment
DATA_DIR = os.environ.get(
    "LIGHTRAG_DATA_DIR",
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
WORKING_DIR = os.environ.get(
    "LIGHTRAG_WORKING_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lightrag_data")
)

# LLM config: GitHub Models GPT-4o-mini (free, supports structured output for queries)
LLM_BACKEND = os.environ.get("LIGHTRAG_LLM_BACKEND", "github")  # github, groq, gemini, openai, ollama
LLM_MODEL = os.environ.get("LIGHTRAG_LLM_MODEL", "gpt-4o-mini")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
LLM_BASE_URL = os.environ.get("LIGHTRAG_LLM_BASE_URL", None)
MAX_TOKENS = int(os.environ.get("LIGHTRAG_MAX_TOKENS", "32000"))

# Create working directory
os.makedirs(WORKING_DIR, exist_ok=True)

# Initialize LightRAG (lazy, on first use)
_rag_instance = None
_rag_anything_instance = None


_rag_initialized = False


async def _get_rag():
    """Lazy-initialize LightRAG instance with split backends.
    LLM (entity extraction): Groq (fast, free) or Gemini or OpenAI
    Embeddings: Gemini (free) or OpenAI
    """
    global _rag_instance, _rag_initialized
    if _rag_instance is not None and _rag_initialized:
        return _rag_instance

    from lightrag import LightRAG, QueryParam

    # --- Select LLM backend ---
    if LLM_BACKEND == "github":
        # GitHub Models: free GPT-4o-mini with structured output support
        from lightrag.llm.openai import openai_complete_if_cache

        async def github_llm_func(prompt, system_prompt=None, history_messages=[], **kwargs):
            return await openai_complete_if_cache(
                LLM_MODEL, prompt, system_prompt=system_prompt,
                history_messages=history_messages,
                api_key=GITHUB_TOKEN,
                base_url="https://models.inference.ai.azure.com",
                **kwargs,
            )

        llm_func = github_llm_func
        llm_kwargs = {}
    elif LLM_BACKEND == "groq":
        # Groq: fast but no structured output (insert only, not query)
        from lightrag.llm.openai import openai_complete_if_cache

        async def groq_llm_func(prompt, system_prompt=None, history_messages=[], **kwargs):
            return await openai_complete_if_cache(
                LLM_MODEL, prompt, system_prompt=system_prompt,
                history_messages=history_messages,
                api_key=GROQ_API_KEY,
                base_url="https://api.groq.com/openai/v1",
                **kwargs,
            )

        llm_func = groq_llm_func
        llm_kwargs = {}
    elif LLM_BACKEND == "gemini":
        from lightrag.llm.gemini import gemini_complete_if_cache
        os.environ["GOOGLE_API_KEY"] = GEMINI_API_KEY
        llm_func = gemini_complete_if_cache
        llm_kwargs = {}
    elif LLM_BACKEND == "ollama":
        from lightrag.llm.ollama import ollama_model_complete
        llm_func = ollama_model_complete
        llm_kwargs = {}
    else:
        from lightrag.llm.openai import openai_complete_if_cache
        llm_func = openai_complete_if_cache
        llm_kwargs = {}
        if LLM_BASE_URL:
            llm_kwargs = {"base_url": LLM_BASE_URL}

    # --- Embedding: local HuggingFace model (no API needed, fast, free) ---
    from lightrag.llm.hf import hf_embed
    from lightrag.utils import EmbeddingFunc
    from transformers import AutoTokenizer, AutoModel
    from functools import partial

    embed_model_name = "sentence-transformers/all-MiniLM-L6-v2"
    embed_tokenizer = AutoTokenizer.from_pretrained(embed_model_name)
    embed_model = AutoModel.from_pretrained(embed_model_name)

    embed_func = EmbeddingFunc(
        embedding_dim=384,  # all-MiniLM-L6-v2 outputs 384 dims
        max_token_size=512,
        func=partial(hf_embed.func if hasattr(hf_embed, 'func') else hf_embed,
                     tokenizer=embed_tokenizer, embed_model=embed_model),
    )

    kwargs = {
        "working_dir": WORKING_DIR,
        "llm_model_func": llm_func,
        "llm_model_name": LLM_MODEL,
        "llm_model_max_async": 4,
        "max_total_tokens": MAX_TOKENS,
        "embedding_func": embed_func,
        "embedding_batch_num": 10,
        "embedding_func_max_async": 4,
    }
    if llm_kwargs:
        kwargs["llm_model_kwargs"] = llm_kwargs

    _rag_instance = LightRAG(**kwargs)
    await _rag_instance.initialize_storages()
    _rag_initialized = True
    return _rag_instance


def _get_raganything():
    """Lazy-initialize RAG-Anything instance (for multimodal docs)."""
    global _rag_anything_instance
    if _rag_anything_instance is not None:
        return _rag_anything_instance

    try:
        from raganything import RAGAnything

        _rag_anything_instance = RAGAnything(
            working_dir=WORKING_DIR,
            llm_model_name=LLM_MODEL,
            llm_model_max_async=4,
            max_total_tokens=MAX_TOKENS,
        )
        return _rag_anything_instance
    except ImportError:
        return None


# Create MCP server
mcp = FastMCP(
    "knowledge-graph-rag",
    instructions=(
        "Knowledge graph-based RAG with multimodal document support. "
        "Use this for deep knowledge queries, multi-hop reasoning, "
        "and searching across PDFs, presentations, and complex documents. "
        "Pairs well with the semantic-rag server, which handles fast lookups, "
        "session context, and interaction history; this server handles deep knowledge."
    )
)


@mcp.tool()
async def kg_insert_text(content: str, title: str = "") -> str:
    """Insert text content into the knowledge graph.

    The text will be chunked, entities and relationships will be extracted
    by the LLM, and everything is stored in the knowledge graph + vector DB.

    Args:
        content: The text content to ingest
        title: Optional title/label for the content
    """
    rag = await _get_rag()
    try:
        await rag.ainsert(content)
        return json.dumps({"status": "ok", "message": f"Ingested text: {title or 'untitled'}"})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})


@mcp.tool()
async def kg_insert_file(path: str) -> str:
    """Insert a file into the knowledge graph.

    For text/markdown files, uses LightRAG directly.
    For PDFs, PPTX, DOCX, images - uses RAG-Anything's multimodal pipeline
    if available, otherwise falls back to text extraction.

    Args:
        path: Absolute path to the file to ingest
    """
    if not os.path.isfile(path):
        return json.dumps({"status": "error", "error": f"File not found: {path}"})

    ext = Path(path).suffix.lower()
    multimodal_exts = {'.pdf', '.pptx', '.ppt', '.docx', '.doc', '.xlsx', '.xls',
                       '.png', '.jpg', '.jpeg', '.bmp', '.tiff', '.gif', '.webp'}

    try:
        if ext in multimodal_exts:
            # Try RAG-Anything for multimodal files
            ra = _get_raganything()
            if ra is not None:
                await ra.ainsert(path)
                return json.dumps({"status": "ok", "method": "raganything", "path": path})
            else:
                # Fallback: extract text and use LightRAG
                return json.dumps({
                    "status": "error",
                    "error": "RAG-Anything not available. Install raganything package for multimodal support.",
                    "path": path
                })
        else:
            # Text files: read and insert via LightRAG
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()

            if not content.strip():
                return json.dumps({"status": "skipped", "reason": "empty file", "path": path})

            rag = await _get_rag()
            await rag.ainsert(content)
            return json.dumps({"status": "ok", "method": "lightrag", "path": path})

    except Exception as e:
        return json.dumps({"status": "error", "error": str(e), "path": path})


@mcp.tool()
async def kg_query(query: str, mode: str = "mix", top_k: int = 10,
                   max_tokens: int = 4096) -> str:
    """Query the knowledge graph using semantic + graph-based retrieval.

    Supports 6 query modes:
    - local: Entity-focused, follows graph connections. Good for specific questions.
    - global: Relationship-focused, thematic overview. Good for broad questions.
    - hybrid: Combines local + global.
    - naive: Pure vector search (like traditional RAG).
    - mix: KG + vector combined. Most comprehensive. (DEFAULT)
    - bypass: Passes query directly to LLM without retrieval.

    Args:
        query: Natural language question
        mode: Query mode (local, global, hybrid, naive, mix, bypass)
        top_k: Number of results to retrieve
        max_tokens: Max response tokens
    """
    from lightrag import QueryParam

    valid_modes = {"local", "global", "hybrid", "naive", "mix", "bypass"}
    if mode not in valid_modes:
        mode = "mix"

    rag = await _get_rag()
    try:
        param = QueryParam(mode=mode, top_k=top_k, max_total_tokens=max_tokens)
        result = await rag.aquery(query, param=param)
        return json.dumps({"status": "ok", "mode": mode, "result": result})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})


@mcp.tool()
async def kg_batch_insert(directory: str = "", extensions: str = ".md,.txt") -> str:
    """Batch insert all matching files from a directory into the knowledge graph.

    Args:
        directory: Directory path to scan (default: project docs)
        extensions: Comma-separated file extensions to include (default: .md,.txt)
    """
    if not directory:
        directory = os.path.join(DATA_DIR, "memory")

    if not os.path.isdir(directory):
        return json.dumps({"status": "error", "error": f"Directory not found: {directory}"})

    ext_list = [e.strip() for e in extensions.split(',')]
    files = []
    for ext in ext_list:
        pattern = os.path.join(directory, '**', f'*{ext}')
        files.extend(glob.glob(pattern, recursive=True))

    rag = await _get_rag()
    results = {"inserted": 0, "skipped": 0, "errors": [], "files": []}

    for f in files:
        try:
            with open(f, 'r', encoding='utf-8', errors='replace') as fh:
                content = fh.read()

            if not content.strip():
                results["skipped"] += 1
                continue

            await rag.ainsert(content)
            results["inserted"] += 1
            results["files"].append(f)
        except Exception as e:
            results["errors"].append({"path": f, "error": str(e)})

    results["status"] = "ok"
    results["total_scanned"] = len(files)
    return json.dumps(results)


@mcp.tool()
async def kg_health() -> str:
    """Check LightRAG server health and status.

    Returns working directory, configuration, and whether
    LightRAG and RAG-Anything are available.
    """
    health = {
        "status": "ok",
        "working_dir": WORKING_DIR,
        "data_dir": DATA_DIR,
        "llm_model": LLM_MODEL,
        "embedding_model": "all-MiniLM-L6-v2 (local)",
        "lightrag_available": False,
        "raganything_available": False,
    }

    try:
        import lightrag
        health["lightrag_available"] = True
        health["lightrag_version"] = getattr(lightrag, "__version__", "unknown")
    except ImportError:
        pass

    try:
        import raganything
        health["raganything_available"] = True
        health["raganything_version"] = getattr(raganything, "__version__", "unknown")
    except ImportError:
        pass

    # Check API keys
    health["llm_backend"] = LLM_BACKEND
    health["embedding"] = "local (all-MiniLM-L6-v2)"
    if LLM_BACKEND == "github":
        health["github_token_set"] = bool(GITHUB_TOKEN) and len(GITHUB_TOKEN) > 10
    elif LLM_BACKEND == "groq":
        health["groq_key_set"] = bool(GROQ_API_KEY) and len(GROQ_API_KEY) > 10
    keys_ok = (
        (LLM_BACKEND == "github" and health.get("github_token_set", False)) or
        (LLM_BACKEND == "groq" and health.get("groq_key_set", False)) or
        LLM_BACKEND in ("gemini", "ollama", "openai")
    )
    if not keys_ok:
        health["warning"] = "API key not configured for " + LLM_BACKEND + ". Check lightrag-server/.env"

    # Check if KG data exists
    kg_files = glob.glob(os.path.join(WORKING_DIR, "**"), recursive=True)
    health["data_files"] = len([f for f in kg_files if os.path.isfile(f)])
    health["has_existing_data"] = health["data_files"] > 0

    return json.dumps(health)


@mcp.tool()
async def kg_get_entities(query: str = "", top_k: int = 20) -> str:
    """Get entities from the knowledge graph, optionally filtered by query.

    Useful for exploring what the knowledge graph knows about a topic.

    Args:
        query: Optional search query to filter entities
        top_k: Max number of entities to return
    """
    rag = await _get_rag()
    try:
        if hasattr(rag, 'chunk_entity_relation_graph') and rag.chunk_entity_relation_graph:
            graph = rag.chunk_entity_relation_graph
            if query:
                # Search for entities matching query
                matches = []
                query_lower = query.lower()
                for node in graph._graph.nodes():
                    if query_lower in str(node).lower():
                        node_data = graph._graph.nodes[node]
                        matches.append({
                            "entity": str(node),
                            "type": node_data.get("entity_type", "unknown"),
                            "description": str(node_data.get("description", ""))[:500],
                        })
                        if len(matches) >= top_k:
                            break
                return json.dumps({"status": "ok", "entities": matches, "count": len(matches)})
            else:
                # Return top entities by degree
                nodes = list(graph._graph.nodes())[:top_k]
                entities = []
                for node in nodes:
                    node_data = graph._graph.nodes[node]
                    entities.append({
                        "entity": str(node),
                        "type": node_data.get("entity_type", "unknown"),
                    })
                return json.dumps({"status": "ok", "entities": entities, "count": len(entities)})
        else:
            return json.dumps({"status": "ok", "entities": [], "count": 0, "note": "KG not yet populated. Insert documents first."})
    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)})


@mcp.tool()
async def kg_batch_insert_all(include_multimodal: bool = False) -> str:
    """Batch insert ALL project documents into the knowledge graph.

    Scans memory/, docs/source/, docs/meetings/, docs/slack/, docs/loom/
    for text files. Optionally includes PDFs and PPTX via RAG-Anything.

    Args:
        include_multimodal: If true, also process PDFs, PPTX, DOCX files
    """
    text_dirs = [
        os.path.join(DATA_DIR, "memory"),
        os.path.join(DATA_DIR, "docs", "source"),
        os.path.join(DATA_DIR, "docs", "meetings"),
        os.path.join(DATA_DIR, "docs", "slack"),
        os.path.join(DATA_DIR, "docs", "loom"),
    ]

    text_exts = ['*.md', '*.txt']
    multimodal_exts = ['*.pdf', '*.pptx', '*.docx']

    files = []
    for d in text_dirs:
        if os.path.isdir(d):
            for ext in text_exts:
                files.extend(glob.glob(os.path.join(d, '**', ext), recursive=True))

    if include_multimodal:
        for d in [DATA_DIR, os.path.join(DATA_DIR, "docs")]:
            if os.path.isdir(d):
                for ext in multimodal_exts:
                    files.extend(glob.glob(os.path.join(d, '**', ext), recursive=True))

    rag = await _get_rag()
    results = {"inserted": 0, "skipped": 0, "errors": [], "total_scanned": len(files)}

    for f in files:
        try:
            ext = Path(f).suffix.lower()
            if ext in {'.pdf', '.pptx', '.docx'} and include_multimodal:
                ra = _get_raganything()
                if ra:
                    await ra.ainsert(f)
                    results["inserted"] += 1
                else:
                    results["skipped"] += 1
            else:
                with open(f, 'r', encoding='utf-8', errors='replace') as fh:
                    content = fh.read()
                if not content.strip():
                    results["skipped"] += 1
                    continue
                await rag.ainsert(content)
                results["inserted"] += 1
        except Exception as e:
            results["errors"].append({"path": f, "error": str(e)})

    results["status"] = "ok"
    return json.dumps(results)


@mcp.tool()
async def kg_stats() -> str:
    """Get detailed statistics about the knowledge graph.

    Returns node count, edge count, entity types, and top entities by connections.
    """
    rag = await _get_rag()
    stats = {"status": "ok", "nodes": 0, "edges": 0, "entity_types": {}, "top_connected": []}

    try:
        if hasattr(rag, 'chunk_entity_relation_graph') and rag.chunk_entity_relation_graph:
            graph = rag.chunk_entity_relation_graph
            g = graph._graph
            stats["nodes"] = g.number_of_nodes()
            stats["edges"] = g.number_of_edges()

            # Count entity types
            for node in g.nodes():
                etype = g.nodes[node].get("entity_type", "unknown")
                stats["entity_types"][etype] = stats["entity_types"].get(etype, 0) + 1

            # Top 10 most connected entities
            if stats["nodes"] > 0:
                degrees = sorted(g.degree(), key=lambda x: x[1], reverse=True)[:10]
                stats["top_connected"] = [
                    {"entity": str(n), "connections": d} for n, d in degrees
                ]
    except Exception as e:
        stats["error"] = str(e)

    # Check working directory size
    total_size = 0
    for dirpath, dirnames, filenames in os.walk(WORKING_DIR):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            total_size += os.path.getsize(fp)
    stats["working_dir_size_mb"] = round(total_size / (1024 * 1024), 2)

    return json.dumps(stats)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
