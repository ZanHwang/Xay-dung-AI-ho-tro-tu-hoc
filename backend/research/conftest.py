"""Lets the tests import rag_eval / forgetting / common from backend/research."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
