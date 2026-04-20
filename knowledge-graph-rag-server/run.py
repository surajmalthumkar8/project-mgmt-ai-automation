"""Entry point for the LightRAG MCP server."""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Load .env from server directory
server_dir = Path(__file__).parent
load_dotenv(server_dir / ".env")

# Add src to path
sys.path.insert(0, str(server_dir))

from src.server import main

if __name__ == "__main__":
    main()
