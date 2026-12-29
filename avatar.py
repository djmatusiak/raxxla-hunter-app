"""avatar.py — the commander's picture: one image file in the library folder.

It's named avatar.png whatever is in it. The picture it replaces is kept beside it as
avatar-previous.png, so one put there by hand isn't lost to a stray click.
"""
from __future__ import annotations

import os

from config import CFG

MAX_BYTES = 2_000_000


STORE = CFG.library_dir / "avatar.png"


def kind(raw: bytes) -> str | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def load() -> tuple[bytes, str] | None:
    try:
        raw = STORE.read_bytes()
    except OSError:
        return None
    return raw, kind(raw) or "image/png"


def save(raw: bytes) -> None:
    if not raw or len(raw) > MAX_BYTES or kind(raw) is None:
        raise ValueError("That is not a picture Hunter can use. Pick a PNG, JPG or WebP.")
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_name("avatar.tmp")
    tmp.write_bytes(raw)
    remove()
    os.replace(tmp, STORE)


def remove() -> None:
    if STORE.exists():
        os.replace(STORE, STORE.with_name("avatar-previous.png"))
