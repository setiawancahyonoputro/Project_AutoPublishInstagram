"""Vercel Python Serverless Function entrypoint."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.web_app import StudioHandler


class handler(StudioHandler):
    """Vercel @vercel/python natively invokes BaseHTTPRequestHandler subclasses named `handler`."""
