"""body_notes.py — what you saw on a body that the journal never records, such
as crystalline structures or needle clusters.

Written by hand and meant to be shared: a resource export can include them
(system_export.py). Notes for yourself belong on the system (notes.py) or the
deposit (deposit_store.py), which are never exported.

Stored in the library's userdata/, by system then full body name. A damaged file raises
instead of reading as empty, so saving can never replace it with nothing.
"""
from __future__ import annotations

import json
import os
import time

from config import CFG

STORE = CFG.userdata_dir / "body_notes.json"
MAX_LENGTH = 300


def _load() -> dict:
    try:
        text = STORE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a set of notes")
    return data


def for_system(system: str) -> dict[str, str]:
    """{full body name: note}"""
    return {body: n["text"] for body, n in _load().get(system, {}).items()}


def save(system: str, body: str, text: str) -> dict[str, str]:
    """Set one body's note; empty text removes it. Returns the system's notes."""
    text = " ".join(text.split())
    if len(text) > MAX_LENGTH:
        raise ValueError(f"keep it under {MAX_LENGTH} characters")
    data = _load()
    notes = data.setdefault(system, {})
    if text:
        notes[body] = {"text": text, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    else:
        notes.pop(body, None)
    if not notes:
        del data[system]
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STORE)
    return for_system(system)
