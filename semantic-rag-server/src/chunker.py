"""
Chunking module for different file types.
Splits documents into semantically meaningful chunks for embedding.
"""

import json
import os
import re
from dataclasses import dataclass, field


@dataclass
class Chunk:
    id: str
    content: str
    metadata: dict = field(default_factory=dict)


class MarkdownChunker:
    """Splits markdown by ## headings, keeping heading as metadata."""

    @staticmethod
    def _unique_id(filename: str, heading: str, counts: dict) -> str:
        """Generate unique chunk ID, handling duplicate headings."""
        key = f"{filename}::{heading}"
        if key in counts:
            counts[key] += 1
            return f"{key}::{counts[key]}"
        counts[key] = 0
        return key

    def chunk(self, text: str, source_path: str) -> list[Chunk]:
        chunks = []
        filename = os.path.basename(source_path)
        heading_counts = {}  # Track duplicate headings

        # Split by ## headings
        sections = re.split(r'^(#{1,3}\s+.+)$', text, flags=re.MULTILINE)

        current_heading = "Introduction"
        current_content = ""

        for i, section in enumerate(sections):
            heading_match = re.match(r'^#{1,3}\s+(.+)$', section.strip())
            if heading_match:
                # Save previous section if it has content
                if current_content.strip():
                    chunk_id = self._unique_id(filename, current_heading, heading_counts)
                    chunks.append(Chunk(
                        id=chunk_id,
                        content=f"# {current_heading}\n\n{current_content.strip()}",
                        metadata={
                            "source_path": source_path,
                            "source_type": "markdown",
                            "section_heading": current_heading,
                            "filename": filename,
                        }
                    ))
                current_heading = heading_match.group(1).strip()
                current_content = ""
            else:
                current_content += section

        # Don't forget the last section
        if current_content.strip():
            chunk_id = self._unique_id(filename, current_heading, heading_counts)
            chunks.append(Chunk(
                id=chunk_id,
                content=f"# {current_heading}\n\n{current_content.strip()}",
                metadata={
                    "source_path": source_path,
                    "source_type": "markdown",
                    "section_heading": current_heading,
                    "filename": filename,
                }
            ))

        # If no headings found, treat entire file as one chunk
        if not chunks and text.strip():
            chunks.append(Chunk(
                id=f"{filename}::full",
                content=text.strip(),
                metadata={
                    "source_path": source_path,
                    "source_type": "markdown",
                    "section_heading": "full",
                    "filename": filename,
                }
            ))

        # Split oversized chunks (>2000 chars) into sub-chunks
        final_chunks = []
        for chunk in chunks:
            if len(chunk.content) > 2000:
                sub_chunks = self._split_large_chunk(chunk)
                final_chunks.extend(sub_chunks)
            else:
                final_chunks.append(chunk)

        return final_chunks

    def _split_large_chunk(self, chunk: Chunk, max_chars: int = 2000) -> list[Chunk]:
        """Split a large chunk into smaller pieces by paragraphs."""
        paragraphs = chunk.content.split("\n\n")
        sub_chunks = []
        current = ""
        part = 1

        for para in paragraphs:
            if len(current) + len(para) > max_chars and current:
                sub_chunks.append(Chunk(
                    id=f"{chunk.id}::part{part}",
                    content=current.strip(),
                    metadata={**chunk.metadata, "part": part}
                ))
                current = para + "\n\n"
                part += 1
            else:
                current += para + "\n\n"

        if current.strip():
            sub_chunks.append(Chunk(
                id=f"{chunk.id}::part{part}",
                content=current.strip(),
                metadata={**chunk.metadata, "part": part}
            ))

        return sub_chunks


class InteractionChunker:
    """Splits interactions-log.md by numbered entries (### N.)."""

    def chunk(self, text: str, source_path: str) -> list[Chunk]:
        chunks = []
        # Match entries like "### 88." or "### 105."
        entries = re.split(r'^(###\s+\d+\.)', text, flags=re.MULTILINE)

        current_num = None
        current_content = ""

        for entry in entries:
            num_match = re.match(r'^###\s+(\d+)\.', entry.strip())
            if num_match:
                if current_num is not None and current_content.strip():
                    chunks.append(self._make_chunk(current_num, current_content, source_path))
                current_num = num_match.group(1)
                current_content = ""
            else:
                current_content += entry

        if current_num is not None and current_content.strip():
            chunks.append(self._make_chunk(current_num, current_content, source_path))

        return chunks

    def _make_chunk(self, num: str, content: str, source_path: str) -> Chunk:
        # Try to extract expert name and date from content
        expert_name = ""
        date = ""
        topic = ""

        # Common patterns: "Expert Name — Topic" or "**Expert Name**"
        name_match = re.search(r'\*\*([^*]+)\*\*', content)
        if name_match:
            expert_name = name_match.group(1).strip()

        date_match = re.search(
            r'((?:January|February|March|April|May|June|July|August|September|October|November|December'
            r'|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+)',
            content
        )
        if date_match:
            date = date_match.group(1)

        # First line often has the topic
        first_line = content.strip().split('\n')[0] if content.strip() else ""
        topic = first_line[:100]

        return Chunk(
            id=f"interaction::{num}",
            content=f"### {num}. {content.strip()}",
            metadata={
                "source_path": source_path,
                "source_type": "interaction",
                "interaction_number": num,
                "expert_name": expert_name,
                "date": date,
                "topic": topic,
            }
        )


class JSONLChunker:
    """Parses JSONL chat history files, extracts message content."""

    def chunk(self, text: str, source_path: str) -> list[Chunk]:
        chunks = []
        filename = os.path.basename(source_path)
        session_id = filename.replace('.jsonl', '')

        messages = []
        for line in text.split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                messages.append(obj)
            except json.JSONDecodeError:
                continue

        # Group messages into conversation turns (user + assistant pairs)
        # and create chunks of ~1500 chars
        current_content = ""
        chunk_num = 1

        for msg in messages:
            # Support both formats:
            # 1. Standard: {"role": "user", "content": "..."}
            # 2. Claude Code: {"type": "user", "message": {"content": "..."}}
            role = msg.get('role', '') or msg.get('type', '')
            content = msg.get('content', '')

            # Claude Code format: content is inside message.content
            if not content and isinstance(msg.get('message'), dict):
                content = msg['message'].get('content', '')

            # Handle content that's a list of blocks
            if isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'text':
                        text_parts.append(block.get('text', ''))
                    elif isinstance(block, str):
                        text_parts.append(block)
                content = '\n'.join(text_parts)

            if not content or not isinstance(content, str):
                continue

            # Skip tool calls/results/snapshots, keep user and assistant text
            if role not in ('user', 'assistant'):
                continue

            # Safe truncation: don't break mid-character
            truncated = content[:500]
            if len(content) > 500:
                # Find last space within limit to avoid mid-word/char break
                last_space = truncated.rfind(' ', 0, 500)
                if last_space > 400:
                    truncated = truncated[:last_space]
            entry = f"[{role}]: {truncated}\n\n"

            if len(current_content) + len(entry) > 1500 and current_content:
                chunks.append(Chunk(
                    id=f"{session_id}::chunk{chunk_num}",
                    content=current_content.strip(),
                    metadata={
                        "source_path": source_path,
                        "source_type": "chat_history",
                        "session_id": session_id,
                        "chunk_number": str(chunk_num),
                        "filename": filename,
                    }
                ))
                current_content = entry
                chunk_num += 1
            else:
                current_content += entry

        if current_content.strip():
            chunks.append(Chunk(
                id=f"{session_id}::chunk{chunk_num}",
                content=current_content.strip(),
                metadata={
                    "source_path": source_path,
                    "source_type": "chat_history",
                    "session_id": session_id,
                    "chunk_number": str(chunk_num),
                    "filename": filename,
                }
            ))

        return chunks


class PlainTextChunker:
    """Splits plain text by paragraphs, max ~1500 chars per chunk."""

    def chunk(self, text: str, source_path: str) -> list[Chunk]:
        chunks = []
        filename = os.path.basename(source_path)
        paragraphs = text.split('\n\n')

        current = ""
        chunk_num = 1

        for para in paragraphs:
            if len(current) + len(para) > 1500 and current:
                chunks.append(Chunk(
                    id=f"{filename}::chunk{chunk_num}",
                    content=current.strip(),
                    metadata={
                        "source_path": source_path,
                        "source_type": "text",
                        "filename": filename,
                        "chunk_number": str(chunk_num),
                    }
                ))
                current = para + "\n\n"
                chunk_num += 1
            else:
                current += para + "\n\n"

        if current.strip():
            chunks.append(Chunk(
                id=f"{filename}::chunk{chunk_num}",
                content=current.strip(),
                metadata={
                    "source_path": source_path,
                    "source_type": "text",
                    "filename": filename,
                    "chunk_number": str(chunk_num),
                }
            ))

        return chunks


def get_chunker(file_path: str):
    """Return the appropriate chunker based on file type and name."""
    basename = os.path.basename(file_path).lower()

    if basename == 'interactions-log.md':
        return InteractionChunker()
    elif file_path.endswith('.md'):
        return MarkdownChunker()
    elif file_path.endswith('.jsonl'):
        return JSONLChunker()
    else:
        return PlainTextChunker()


def chunk_file(file_path: str) -> list[Chunk]:
    """Read and chunk a file using the appropriate chunker."""
    if not os.path.isfile(file_path):
        return []

    # Skip files over 50MB
    if os.path.getsize(file_path) > 50 * 1024 * 1024:
        return []

    # Detect binary files by checking first 8KB for null bytes
    try:
        with open(file_path, 'rb') as f:
            sample = f.read(8192)
        if b'\x00' in sample:
            return []  # Binary file, skip
    except OSError:
        return []

    try:
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return []

    if not text.strip():
        return []

    chunker = get_chunker(file_path)
    return chunker.chunk(text, file_path)
