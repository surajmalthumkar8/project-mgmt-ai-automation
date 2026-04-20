"""
Storage layer: ChromaDB for vectors, SQLite for session context.
Hardened: connection safety, error handling, data integrity checks.
"""

import copy
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta

import chromadb

from .chunker import Chunk, chunk_file

logger = logging.getLogger("semantic-rag.store")

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB limit for indexing


def _file_hash(path: str) -> str:
    """SHA256 hash of file contents for change detection."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Cannot hash: {path} not found")
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(8192), b''):
            h.update(block)
    return h.hexdigest()


class RAGStore:
    def __init__(self, chroma_dir: str, db_path: str):
        self.chroma_dir = chroma_dir
        self.db_path = db_path

        os.makedirs(chroma_dir, exist_ok=True)

        # Verify write access
        test_file = os.path.join(chroma_dir, ".write_test")
        try:
            with open(test_file, 'w') as f:
                f.write("ok")
            os.remove(test_file)
        except OSError as e:
            raise PermissionError(f"Cannot write to chroma_dir {chroma_dir}: {e}")

        # Initialize ChromaDB
        self.client = chromadb.PersistentClient(path=chroma_dir)

        # Create collections
        self.knowledge = self.client.get_or_create_collection(
            name="knowledge",
            metadata={"hnsw:space": "cosine"}
        )
        self.interactions = self.client.get_or_create_collection(
            name="interactions",
            metadata={"hnsw:space": "cosine"}
        )
        self.agent_outputs = self.client.get_or_create_collection(
            name="agent_outputs",
            metadata={"hnsw:space": "cosine"}
        )
        self.chat_history = self.client.get_or_create_collection(
            name="chat_history",
            metadata={"hnsw:space": "cosine"}
        )

        # Initialize SQLite for sessions and file checksums
        self._init_sqlite()

        # Query result cache: {cache_key: (timestamp, results)}
        self._search_cache: dict[str, tuple[float, list[dict]]] = {}
        self._cache_ttl = 300  # 5 minutes
        self._cache_lock = threading.Lock()

    @contextmanager
    def _db_conn(self):
        """Context manager for safe SQLite connections. Always closes, even on error."""
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")  # Better concurrency
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_sqlite(self):
        with self._db_conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT,
                    ended_at TEXT,
                    summary TEXT,
                    open_items TEXT,
                    pending_actions TEXT,
                    last_topic TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS file_checksums (
                    path TEXT PRIMARY KEY,
                    checksum TEXT,
                    last_indexed TEXT,
                    chunk_count INTEGER
                )
            """)

    def _get_collection_for_type(self, source_type: str):
        """Map source_type to the appropriate collection."""
        mapping = {
            "markdown": self.knowledge,
            "text": self.knowledge,
            "interaction": self.interactions,
            "chat_history": self.chat_history,
            "agent_output": self.agent_outputs,
        }
        return mapping.get(source_type, self.knowledge)

    def needs_reindex(self, file_path: str) -> bool:
        """Check if a file has changed since last indexing."""
        try:
            current_hash = _file_hash(file_path)
        except FileNotFoundError:
            logger.warning("File not found for reindex check: %s", file_path)
            return False

        with self._db_conn() as conn:
            row = conn.execute(
                "SELECT checksum FROM file_checksums WHERE path = ?",
                (file_path,)
            ).fetchone()

        if row is None:
            return True
        return row[0] != current_hash

    def index_file(self, file_path: str) -> int:
        """Index a file: chunk it and add to the appropriate collection."""
        # Validate file exists and isn't too large
        if not os.path.isfile(file_path):
            logger.error("Cannot index: file not found: %s", file_path)
            return 0

        file_size = os.path.getsize(file_path)
        if file_size > MAX_FILE_SIZE:
            logger.error("File too large (%d bytes, max %d): %s", file_size, MAX_FILE_SIZE, file_path)
            return 0

        # Compute hash ONCE before reading (avoids race condition)
        try:
            file_hash = _file_hash(file_path)
        except FileNotFoundError:
            return 0

        chunks = chunk_file(file_path)
        if not chunks:
            return 0

        # Determine collection from first chunk's source_type
        source_type = chunks[0].metadata.get("source_type", "markdown")
        collection = self._get_collection_for_type(source_type)

        # Remove old chunks for this file
        try:
            existing = collection.get(where={"source_path": file_path})
            if existing and existing.get('ids'):
                collection.delete(ids=existing['ids'])
        except Exception as e:
            logger.warning("Failed to remove old chunks for %s: %s", file_path, e)

        # Deduplicate chunk IDs (handles duplicate headings in markdown)
        seen_ids = {}
        for chunk in chunks:
            if chunk.id in seen_ids:
                seen_ids[chunk.id] += 1
                chunk.id = f"{chunk.id}::{seen_ids[chunk.id]}"
            else:
                seen_ids[chunk.id] = 0

        # Add new chunks in batches
        ids = [c.id for c in chunks]
        documents = [c.content for c in chunks]
        metadatas = [c.metadata for c in chunks]

        batch_size = 100
        for i in range(0, len(ids), batch_size):
            batch_ids = ids[i:i+batch_size]
            batch_docs = documents[i:i+batch_size]
            batch_meta = metadatas[i:i+batch_size]
            try:
                collection.add(
                    ids=batch_ids,
                    documents=batch_docs,
                    metadatas=batch_meta,
                )
            except Exception as e:
                logger.error("ChromaDB add failed for %s batch %d: %s", file_path, i, e)
                return 0  # Don't update checksum if add failed

        # Update checksum (using the hash computed BEFORE reading, for consistency)
        with self._db_conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO file_checksums (path, checksum, last_indexed, chunk_count)
                   VALUES (?, ?, ?, ?)""",
                (file_path, file_hash, datetime.now(timezone.utc).isoformat(), len(chunks))
            )

        return len(chunks)

    def index_file_if_changed(self, file_path: str) -> tuple[bool, int]:
        """Index a file only if it has changed. Returns (was_reindexed, chunk_count)."""
        if not self.needs_reindex(file_path):
            return False, 0
        count = self.index_file(file_path)
        return True, count

    def _make_agent_output_id(self, agent_name: str, expert_name: str, query: str) -> str:
        """Generate a deterministic ID for agent outputs to enable upsert deduplication.
        Same agent + expert + query keywords = same ID, so newer results replace older ones."""
        safe_expert = (expert_name or "").strip() or "general"
        safe_query = (query or "")[:500]  # Use 500 chars for better uniqueness
        key = f"{agent_name}::{safe_expert}::{safe_query}"
        query_hash = hashlib.sha256(key.encode()).hexdigest()[:12]
        return f"agent::{agent_name}::{safe_expert}::{query_hash}"

    def add_agent_output(self, agent_name: str, query: str, result: str,
                         expert_name: str = "", task_name: str = "",
                         session_id: str = "") -> str:
        """Store an agent output using upsert for deduplication.
        Same agent+expert+query combination updates the existing entry instead of creating duplicates."""
        doc_id = self._make_agent_output_id(agent_name, expert_name, query)
        try:
            self.agent_outputs.upsert(
                ids=[doc_id],
                documents=[f"Agent: {agent_name}\nQuery: {query}\n\nResult:\n{result}"],
                metadatas=[{
                    "agent_name": agent_name,
                    "query": query,
                    "expert_name": expert_name or "",
                    "task_name": task_name or "",
                    "session_id": session_id or "",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "source_type": "agent_output",
                }]
            )
        except Exception as e:
            logger.error("Failed to upsert agent output: %s", e)
            raise
        # Invalidate search cache on new data (thread-safe)
        with self._cache_lock:
            self._search_cache.clear()
        return doc_id

    def _apply_recency_weight(self, results: list[dict]) -> list[dict]:
        """Apply graduated time-decay weighting: smooth boost for recent, smooth penalty for old."""
        now = datetime.now(timezone.utc)
        for r in results:
            ts_str = r.get("metadata", {}).get("timestamp") or r.get("metadata", {}).get("last_indexed", "")
            if not ts_str:
                continue
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                age_days = (now - ts).days
                if age_days <= 3:
                    r["distance"] *= 0.80  # Strong boost: very recent
                elif age_days <= 7:
                    r["distance"] *= 0.85  # Boost: this week
                elif age_days <= 14:
                    r["distance"] *= 0.92  # Slight boost: last 2 weeks
                elif age_days <= 30:
                    r["distance"] *= 1.0   # Neutral: last month
                elif age_days <= 60:
                    r["distance"] *= 1.10  # Slight penalty: 1-2 months
                else:
                    r["distance"] *= 1.20  # Penalty: older than 2 months
            except (ValueError, TypeError):
                pass
        return results

    def _cache_key(self, query: str, top_k: int, source_type, agent_name, expert_name, collection_name) -> str:
        """Generate a cache key from search parameters."""
        return hashlib.md5(f"{query}::{top_k}::{source_type}::{agent_name}::{expert_name}::{collection_name}".encode()).hexdigest()

    def search(self, query: str, top_k: int = 5,
               source_type: str = None, agent_name: str = None,
               expert_name: str = None, collection_name: str = None) -> list[dict]:
        """Semantic search across collections with caching and recency re-ranking."""
        results = []

        # Validate top_k
        top_k = max(1, min(top_k, 20))

        # Check cache (thread-safe, return deep copy so callers can't mutate cache)
        cache_key = self._cache_key(query, top_k, source_type, agent_name, expert_name, collection_name)
        with self._cache_lock:
            cached = self._search_cache.get(cache_key)
            if cached:
                cache_time, cache_results = cached
                if time.time() - cache_time < self._cache_ttl:
                    return copy.deepcopy(cache_results)

        # Determine which collections to search
        if collection_name:
            coll = getattr(self, collection_name, None)
            if coll is None:
                logger.warning("Unknown collection: %s", collection_name)
                return []
            collections = [coll]
        elif source_type:
            collections = [self._get_collection_for_type(source_type)]
        else:
            collections = [self.knowledge, self.interactions, self.agent_outputs, self.chat_history]

        for collection in collections:
            # Skip empty collections to avoid ChromaDB errors
            try:
                if collection.count() == 0:
                    continue
            except Exception:
                continue

            where_filter = {}
            if agent_name:
                where_filter["agent_name"] = agent_name
            if expert_name:
                where_filter["expert_name"] = expert_name
            if source_type:
                where_filter["source_type"] = source_type

            try:
                n = min(top_k, collection.count())
                if n < 1:
                    continue
                query_result = collection.query(
                    query_texts=[query],
                    n_results=n,
                    where=where_filter if where_filter else None,
                )
            except Exception as e:
                logger.warning("Search failed on %s: %s", collection.name, e)
                continue

            if not query_result or not query_result.get('documents'):
                continue

            docs = query_result['documents'][0] if query_result['documents'] else []
            metas = query_result.get('metadatas', [[]])[0] if query_result.get('metadatas') else []
            dists = query_result.get('distances', [[]])[0] if query_result.get('distances') else []

            for i, doc in enumerate(docs):
                meta = metas[i] if i < len(metas) else {}
                dist = dists[i] if i < len(dists) else 0
                results.append({
                    "content": doc,
                    "metadata": meta,
                    "distance": dist,
                    "collection": collection.name,
                })

        # Sort by distance first, then apply recency weighting
        results.sort(key=lambda x: x['distance'])
        results = results[:top_k]

        # Apply recency weighting (on a copy to avoid mutating cached originals)
        results = copy.deepcopy(results)
        results = self._apply_recency_weight(results)
        results.sort(key=lambda x: x['distance'])

        # Cache the final results (thread-safe). Store one copy, return another.
        with self._cache_lock:
            self._search_cache[cache_key] = (time.time(), copy.deepcopy(results))
        return results

    def list_documents(self, source_type: str = None) -> list[dict]:
        """List all indexed documents with metadata."""
        with self._db_conn() as conn:
            if source_type:
                rows = conn.execute(
                    "SELECT path, checksum, last_indexed, chunk_count FROM file_checksums WHERE path LIKE ?",
                    (f"%{source_type}%",)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT path, checksum, last_indexed, chunk_count FROM file_checksums"
                ).fetchall()

        return [
            {
                "path": row[0],
                "checksum": row[1],
                "last_indexed": row[2],
                "chunk_count": row[3],
            }
            for row in rows
        ]

    def save_session(self, summary: str, open_items: list[str],
                     pending_actions: list[str], last_topic: str) -> int:
        """Save session context to SQLite."""
        # Validate inputs are JSON-serializable
        if not isinstance(open_items, list):
            open_items = []
        if not isinstance(pending_actions, list):
            pending_actions = []

        with self._db_conn() as conn:
            cursor = conn.execute(
                """INSERT INTO sessions (started_at, ended_at, summary, open_items, pending_actions, last_topic)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    datetime.now(timezone.utc).isoformat(),
                    datetime.now(timezone.utc).isoformat(),
                    summary or "",
                    json.dumps(open_items),
                    json.dumps(pending_actions),
                    last_topic or "",
                )
            )
            return cursor.lastrowid

    def get_latest_session(self, session_id: int = None) -> dict | None:
        """Get the latest (or specific) session context."""
        with self._db_conn() as conn:
            if session_id:
                row = conn.execute(
                    "SELECT * FROM sessions WHERE id = ?", (session_id,)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM sessions ORDER BY id DESC LIMIT 1"
                ).fetchone()

        if not row:
            return None

        # Safe JSON deserialization with fallback
        try:
            open_items = json.loads(row[4]) if row[4] else []
        except (json.JSONDecodeError, TypeError):
            open_items = []

        try:
            pending_actions = json.loads(row[5]) if row[5] else []
        except (json.JSONDecodeError, TypeError):
            pending_actions = []

        return {
            "id": row[0],
            "started_at": row[1],
            "ended_at": row[2],
            "summary": row[3],
            "open_items": open_items,
            "pending_actions": pending_actions,
            "last_topic": row[6],
        }

    def get_collection_stats(self) -> dict:
        """Get counts for all collections."""
        stats = {}
        for name in ["knowledge", "interactions", "agent_outputs", "chat_history"]:
            try:
                stats[name] = getattr(self, name).count()
            except Exception:
                stats[name] = -1
        return stats

    def get_expert_history(self, expert_name: str, top_k: int = 10) -> dict:
        """Compile all RAG data for a single expert across all collections.
        Returns: interactions, agent outputs, and knowledge chunks mentioning the expert."""
        profile = {
            "expert_name": expert_name,
            "interactions": [],
            "agent_outputs": [],
            "knowledge_refs": [],
            "total_results": 0,
        }

        # Search interactions collection for this expert
        try:
            if self.interactions.count() > 0:
                res = self.interactions.query(
                    query_texts=[expert_name],
                    n_results=min(top_k, self.interactions.count()),
                    where={"expert_name": expert_name} if expert_name else None,
                )
                if res and res.get("documents"):
                    for i, doc in enumerate(res["documents"][0]):
                        meta = res["metadatas"][0][i] if res.get("metadatas") else {}
                        dist = res["distances"][0][i] if res.get("distances") else 1.0
                        if dist < 0.7:  # Only relevant results
                            profile["interactions"].append({"content": doc, "metadata": meta, "distance": dist})
        except Exception as e:
            logger.warning("Expert history interactions search failed: %s", e)

        # Search agent_outputs for this expert
        try:
            if self.agent_outputs.count() > 0:
                res = self.agent_outputs.query(
                    query_texts=[expert_name],
                    n_results=min(top_k, self.agent_outputs.count()),
                    where={"expert_name": expert_name} if expert_name else None,
                )
                if res and res.get("documents"):
                    for i, doc in enumerate(res["documents"][0]):
                        meta = res["metadatas"][0][i] if res.get("metadatas") else {}
                        dist = res["distances"][0][i] if res.get("distances") else 1.0
                        if dist < 0.7:
                            profile["agent_outputs"].append({"content": doc[:500], "metadata": meta, "distance": dist})
        except Exception as e:
            logger.warning("Expert history agent_outputs search failed: %s", e)

        # Search knowledge for mentions
        try:
            if self.knowledge.count() > 0:
                res = self.knowledge.query(
                    query_texts=[expert_name],
                    n_results=min(5, self.knowledge.count()),
                )
                if res and res.get("documents"):
                    for i, doc in enumerate(res["documents"][0]):
                        meta = res["metadatas"][0][i] if res.get("metadatas") else {}
                        dist = res["distances"][0][i] if res.get("distances") else 1.0
                        if dist < 0.5:  # Tighter threshold for knowledge
                            profile["knowledge_refs"].append({"content": doc[:300], "metadata": meta, "distance": dist})
        except Exception as e:
            logger.warning("Expert history knowledge search failed: %s", e)

        profile["total_results"] = len(profile["interactions"]) + len(profile["agent_outputs"]) + len(profile["knowledge_refs"])
        return profile

    def cleanup_old_outputs(self, max_age_days: int = 30) -> dict:
        """Remove agent outputs older than max_age_days. Returns count of removed items."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        cutoff_str = cutoff.isoformat()

        try:
            all_items = self.agent_outputs.get()
            if not all_items or not all_items.get("ids"):
                return {"removed": 0, "remaining": 0}

            ids_to_remove = []
            for i, meta in enumerate(all_items.get("metadatas", [])):
                ts_str = meta.get("timestamp", "")
                if not ts_str:
                    ids_to_remove.append(all_items["ids"][i])
                    continue
                try:
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if ts < cutoff:
                        ids_to_remove.append(all_items["ids"][i])
                except (ValueError, TypeError):
                    pass

            if ids_to_remove:
                self.agent_outputs.delete(ids=ids_to_remove)

            remaining = self.agent_outputs.count()
            return {"removed": len(ids_to_remove), "remaining": remaining}
        except Exception as e:
            logger.error("Cleanup failed: %s", e)
            return {"removed": 0, "error": str(e)}

    def get_latest_session_with_staleness(self, session_id: int = None) -> dict | None:
        """Get session context with staleness warning if older than 48 hours."""
        session = self.get_latest_session(session_id)
        if not session:
            return None

        # Check staleness
        try:
            ended = datetime.fromisoformat(session["ended_at"].replace("Z", "+00:00"))
            age = datetime.now(timezone.utc) - ended
            session["age_hours"] = round(age.total_seconds() / 3600, 1)
            session["is_stale"] = age > timedelta(hours=48)
            if session["is_stale"]:
                session["staleness_warning"] = (
                    f"Session is {session['age_hours']:.0f} hours old. "
                    "Data may be outdated. Verify key facts before relying on this context."
                )
        except (ValueError, TypeError, KeyError):
            session["age_hours"] = None
            session["is_stale"] = None

        return session

    # Domain synonym map for query expansion
    DOMAIN_SYNONYMS = {
        "stuck": ["stagnant", "blocked", "idle", "not moving", "in progress"],
        "merged": ["approved", "completed", "done", "finished"],
        "broken": ["not working", "failing", "error", "bug", "issue"],
        "dashboard": ["airtable", "AT", "interface", "view"],
        "empty": ["no tasks", "unavailable", "zero", "nothing"],
        "claim": ["pick up", "take", "grab", "assign"],
        "review": ["RFR", "ready for review", "reviewer", "feedback"],
        "baselining": ["phase 2", "P2", "baseline"],
        "creation": ["phase 1", "P1", "writing"],
        "pay": ["payout", "payment", "compensation", "bonus", "salary"],
        "sync": ["desync", "mismatch", "out of sync", "not updated"],
        "revision": ["revising", "rework", "changes requested", "sent back"],
    }

    def expand_query(self, query: str) -> list[str]:
        """Expand a query using domain-specific synonyms. Returns the original + up to 2 variants."""
        variants = [query]
        query_lower = query.lower()

        for term, synonyms in self.DOMAIN_SYNONYMS.items():
            if term in query_lower:
                # Pick the first synonym not already in the query
                for syn in synonyms:
                    if syn.lower() not in query_lower:
                        variant = re.sub(re.escape(term), syn, query_lower, count=1, flags=re.IGNORECASE)
                        variants.append(variant)
                        break
            if len(variants) >= 3:
                break

        return variants[:3]
