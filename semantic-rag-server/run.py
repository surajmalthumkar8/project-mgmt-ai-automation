"""
Entry point for the Semantic RAG MCP server.
Can be run directly: python run.py
"""
import sys
import os

# Add src to path so imports work
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.server import main

if __name__ == "__main__":
    main()
