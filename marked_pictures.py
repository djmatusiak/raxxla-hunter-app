"""marked_pictures.py — ring and planet screenshots with your marks on them.

The journal counts a ring's hotspots and a planet's signals but never says where
they are, so you mark them on a screenshot. Made to be shared in a resource
export (system_export.py).

The picture and the marks are kept apart (`<id>.jpg` and index.json, in
userdata/marked_pictures/), so marks stay editable and the screenshot itself can
be deleted. Marks are fractions of the picture's width and height. A damaged
index raises instead of reading as empty, so saving can't replace it.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from config import CFG

DIR = CFG.userdata_dir / "marked_pictures"
KINDS = ("hotspot", "location", "biology", "geology", "other")
MAX_BYTES, MAX_MARKS, MAX_LABEL, MAX_TITLE = 10 * 1024 * 1024, 100, 40, 80


def _load() -> dict:
    try:
        text = (DIR / "index.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise RuntimeError("the list of pictures is damaged")
    return data


def _replace(path: Path, content: bytes) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def _write(data: dict) -> None:
    _replace(DIR / "index.json", json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def _text(v, limit: int, what: str) -> str:
    v = " ".join(v.split()) if isinstance(v, str) else ""
    if len(v) > limit:
        raise ValueError(f"keep the {what} under {limit} characters")
    return v


def _details(sent: dict) -> dict:
    marks = sent.get("marks")
    if not isinstance(marks, list) or len(marks) > MAX_MARKS:
        raise ValueError(f"a picture takes up to {MAX_MARKS} marks")
    out = []
    for m in marks:
        at = [m.get("x"), m.get("y")] if isinstance(m, dict) else []
        if not at or not all(type(v) in (int, float) and 0 <= v <= 1 for v in at) or m.get("kind") not in KINDS:
            raise ValueError("a mark has to be on the picture and of a known kind")
        out.append({"x": round(at[0], 5), "y": round(at[1], 5), "kind": m["kind"],
                    "label": _text(m.get("label"), MAX_LABEL, "label")})
    return {"body": sent["body"], "title": _text(sent.get("title"), MAX_TITLE, "title"), "marks": out}


def for_system(system: str) -> list[dict]:
    """Oldest first, without any whose picture file has gone."""
    rows = [{"id": k, **v} for k, v in _load().items() if v["system"] == system and (DIR / f"{k}.jpg").is_file()]
    return sorted(rows, key=lambda p: (p["created_at"], p["id"]))


def image(system: str, id_: str) -> bytes | None:
    return (DIR / f"{id_}.jpg").read_bytes() if any(p["id"] == id_ for p in for_system(system)) else None


def add(system: str, sent: dict, jpeg: bytes, width: int, height: int) -> str:
    if not jpeg.startswith(b"\xff\xd8\xff") or len(jpeg) > MAX_BYTES:
        raise ValueError("need a JPEG picture of 10 MB at most")
    if not all(type(v) is int and 0 < v <= 10000 for v in (width, height)):
        raise ValueError("need the picture's size")
    data, id_ = _load(), uuid.uuid4().hex
    entry = {"system": system, "width": width, "height": height,
             "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **_details(sent)}
    _replace(DIR / f"{id_}.jpg", jpeg)      # first, so the list never names a missing picture
    _write({**data, id_: entry})
    return id_


def update(system: str, id_: str, sent: dict) -> bool:
    data = _load()
    if data.get(id_, {}).get("system") != system:
        return False
    data[id_].update(_details(sent))
    _write(data)
    return True


def remove(system: str, id_: str) -> bool:
    data = _load()
    if data.get(id_, {}).get("system") != system:
        return False
    del data[id_]
    _write(data)
    (DIR / f"{id_}.jpg").unlink(missing_ok=True)
    return True
