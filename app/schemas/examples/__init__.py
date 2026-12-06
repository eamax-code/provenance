"""DX-4 phase 4: the OpenAPI example of each documented 200, one JSON file per route
({"path": ..., "example": ...}).

Every example is a real response from the data (scripts/gen_openapi_examples.py), shortened:
a list keeps its first item and a long text its first 240 characters. Nothing is written by
hand. tests/integration/test_openapi_examples.py validates each against its route's model.
Routes whose data is a user's own (watchlists, chat sessions) have no example.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

DIR = Path(__file__).parent
MAX_TEXT = 240


@cache
def load() -> dict[str, object]:
    out = {}
    for f in sorted(DIR.glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        out[doc["path"]] = doc["example"]
    return out


def shorten(value):
    """A list keeps its first item; a text longer than MAX_TEXT keeps its start."""
    if isinstance(value, list):
        return [shorten(value[0])] if value else []
    if isinstance(value, dict):
        return {k: shorten(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    return value
