"""Put a release together: the last step of build_app.py.

dist/release-<version>/ gets the installer, the update, what's new, and hunter-version.json,
which names the other two with their size and SHA-256. raxxla.app hands Hunter that file from
the newest published release, so publishing one on GitHub is what offers it to everyone.
Nothing here publishes anything.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import updates  # noqa: E402
from version import NEEDS_SHELL, VERSION  # noqa: E402

RELEASES = "https://github.com/djmatusiak/raxxla-hunter-app/releases/download"
FOOTER = """
**Have Hunter already?** It offers this by itself. **New here?** Download **{setup}** and open it. The other two files are for Hunter's own updates.

The installer isn't signed yet, so Windows may warn you or refuse to open it. If it refuses, please don't switch off any protection for it. [Code signing policy](https://github.com/djmatusiak/raxxla-hunter-app#code-signing-policy) · [Privacy](https://github.com/djmatusiak/raxxla-hunter-app/blob/main/PRIVACY.md)
"""


def notes(version: str, text: str) -> list[str]:
    """The bullets under this version's heading in CHANGES.md."""
    part = re.search(rf"^## {re.escape(version)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    found = re.findall(r"^- (.+)$", part[1], re.M) if part else []
    if not found:
        raise SystemExit(f"CHANGES.md says nothing about {version}. Add what's new first.")
    for n in found:
        if len(n.strip()) > updates.MAX_NOTE:
            raise SystemExit(f"Too long for the update card ({len(n.strip())} of {updates.MAX_NOTE} characters): {n[:60]}...")
    return [n.strip() for n in found]


def main() -> int:
    dist = ROOT / "dist"
    new = notes(VERSION, (ROOT / "CHANGES.md").read_text(encoding="utf-8"))
    setup, code = dist / f"RaxxlaHunter-Setup-{VERSION}.exe", dist / f"raxxla-hunter-{VERSION}.zip"
    out = dist / f"release-{VERSION}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()

    def add(built: Path) -> dict:
        body = built.read_bytes()
        (out / built.name).write_bytes(body)
        return {"url": f"{RELEASES}/v{VERSION}/{built.name}", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}

    text = json.dumps({"version": VERSION, "notes": new, **add(setup), "code": {"shell": NEEDS_SHELL, **add(code)}},
                      indent=2, ensure_ascii=False) + "\n"
    updates.read(text.encode())      # what every Hunter will do with it
    (out / "hunter-version.json").write_bytes(text.encode())
    (dist / "notes.md").write_bytes(("".join(f"- {n}\n" for n in new) + FOOTER.format(setup=setup.name)).encode())
    print(f"Release: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
