"""Build the Windows app and its installer.

    python -m venv build/venv
    build/venv/Scripts/python -m pip install -r requirements.txt pyinstaller pywebview
    build/venv/Scripts/python scripts/build_app.py

Makes two downloads in dist/: raxxla-hunter-<version>.zip, Hunter's code, which is what
an update is; and RaxxlaHunter-Setup-<version>.exe, the shell with that code in it, for
new people and for when the shell itself changes (versions.py).

The shell is built once for each SHELL number and kept in build/shell-<number>, then used
again for every version after it. Windows judges each new program from scratch, so don't
delete that folder: a rebuilt shell is a stranger to it.

The installer needs Inno Setup 6 (winget install JRSoftware.InnoSetup). Without it, or
with --no-installer, you get the app folder and the zip. The catalogue that ships is fetched
fresh; --keep-catalogue reuses the last one.
"""
from __future__ import annotations

import compileall
import contextlib
import hashlib
import importlib.metadata
import json
import os
import py_compile
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import announce  # noqa: E402  (beside this script)
from version import VERSION  # noqa: E402
from versions import SHELL  # noqa: E402

BUILD, DIST = ROOT / "build", ROOT / "dist"
KEPT = BUILD / f"shell-{SHELL}"
SEED = BUILD / "catalog_seed.db"
NAME = "Raxxla Hunter"

# Named one by one, so nothing personal in data/ can ship by being there. Not id64_names.json:
# it covers only its author's systems. Not data/raw/ggg_catalog.json either, unless CMDR Arcanic says yes.
DATA = ["static", "vendor", "data/colonisation_facilities.json", "data/market_model.json",
        "scripts/catalog_schema.sql", "scripts/fetch.py", "scripts/build_catalog.py",
        "scripts/extract_beacons.py", *(f"scripts/import_{n}.py" for n in (
            "guardian_ruins", "thargoid_sites", "canonn_beacons", "gec_sites", "ggg_catalog"))]
SHELL_FILES = {"shell.py", "versions.py"}
# The code isn't in the shell when it is built, so PyInstaller can't see what it needs: these
# libraries, and all of Python's own. A new library here means raising SHELL and NEEDS_SHELL.
LIBRARIES = ["flask", "werkzeug.serving", "zmq", "webview"]
NOT_NEEDED = {"antigravity", "this", "idlelib", "tkinter", "_tkinter", "turtle", "turtledemo", "lib2to3", "ensurepip", "venv", "test"}


def standard_library() -> list[str]:
    import importlib.util
    import pkgutil
    out = []
    for name in sorted(sys.stdlib_module_names - NOT_NEEDED):
        spec = importlib.util.find_spec(name) if name != "__main__" else None
        if spec:
            out.append(name)
            out += [m.name for m in pkgutil.walk_packages(spec.submodule_search_locations or [], name + ".", onerror=lambda _: None)
                    if not {"test", "tests", "__main__"} & set(m.name.split("."))]
    return out


def gather(out: Path, seed: Path) -> None:
    """Hunter's code and data, as the shell runs it."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for f in [*(p.name for p in ROOT.glob("*.py") if p.name not in SHELL_FILES), *DATA, "LICENSE", "CHANGES.md"]:
        (out / f).parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / f).is_dir():
            shutil.copytree(ROOT / f, out / f, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(ROOT / f, out / f)
    shutil.copy(seed, out / "data" / "catalog_seed.db")


def pack(folder: Path, out: Path) -> None:
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(f, f.relative_to(folder).as_posix())


def licences(out: Path) -> None:
    """The licence of everything bundled, which most of them ask to be passed on."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for name in ("Flask", "Werkzeug", "Jinja2", "MarkupSafe", "itsdangerous", "click", "blinker", "pyzmq", "pywebview",
                 "pythonnet", "clr_loader", "cffi", "pycparser", "bottle", "proxy_tools", "typing_extensions", "pyinstaller"):
        dist = importlib.metadata.distribution(name)
        texts = [f for f in dist.files or [] if any(w in f.name.lower() for w in ("licen", "copying", "notice")) and f.suffix != ".py"]
        body = "\n\n".join(Path(dist.locate_file(f)).read_text(encoding="utf-8", errors="replace") for f in texts)
        (out / f"{name}.txt").write_text(f"{name} {dist.version}\n{dist.metadata.get('Home-page') or ''}\n\n"
                                         f"{body or dist.metadata.get('License') or 'See the project page.'}\n", encoding="utf-8")
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", out / "Python.txt")
    shutil.copy(ROOT / "vendor/regionmap/LICENSE", out / "EliteDangerousRegionMap.txt")
    shutil.copy(ROOT / "vendor/edtslib/LICENSE.txt", out / "EDTS.txt")
    (out / "GEC scenic sites.txt").write_text(
        "The scenic_sites table of the catalogue comes from the Galactic Exploration Catalog by CMDR Orvidius and its "
        "submitters:\nhttps://edastro.com/gec/\n\nLicensed CC BY-NC-SA 3.0: https://creativecommons.org/licenses/by-nc-sa/3.0/\n"
        "Changed: only some of its fields are kept. This copy is shared under the same licence.\n", encoding="utf-8")


def check_seed(path: Path) -> None:
    """Stop the build if the catalogue holds something we may not pass on."""
    with contextlib.closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "green_gas_giants" in tables and db.execute("SELECT 1 FROM green_gas_giants LIMIT 1").fetchone():
            raise SystemExit("The catalogue has edGGG's list in it. Build again without --keep-catalogue.")
        if any(db.execute(f"SELECT 1 FROM {t} WHERE visited LIMIT 1").fetchone() for t in ("xeno_sites", "tourist_beacons", "scenic_sites")):
            raise SystemExit("The catalogue has somebody's visits in it. Build again without --keep-catalogue.")


def check_shell(work: Path) -> None:
    """Hunter's own modules frozen into the shell would win over every update."""
    toc = next(work.glob("PYZ-*.toc")).read_text(encoding="utf-8")
    ours = [p.stem for p in ROOT.glob("*.py") if p.name not in SHELL_FILES and f"('{p.stem}'," in toc]
    if ours or "('versions'," not in toc:
        raise SystemExit(f"The shell must hold versions.py and nothing else of Hunter. Found: {ours}")


def run(*cmd, **kw) -> None:
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def main() -> int:
    if "--keep-catalogue" not in sys.argv or not SEED.exists():
        SEED.parent.mkdir(exist_ok=True)
        # Its own library and no game folder: nothing of whoever builds this can get in.
        run(sys.executable, "scripts/build_catalog.py", "--seed", env={**os.environ, "RAXXLA_CATALOG_DB": str(SEED),
            "RAXXLA_LIBRARY_DIR": str(BUILD / "library"), "RAXXLA_JOURNAL_DIR": str(BUILD / "no-journals")})
    check_seed(SEED)
    code = BUILD / "hunter"
    gather(code, SEED)
    update = DIST / f"raxxla-hunter-{VERSION}.zip"
    pack(code, update)
    print(f"Update: {update} ({update.stat().st_size / 1e6:.1f} MB)")
    # The installer's copy comes compiled, so the first start is quick.
    compileall.compile_dir(code, quiet=1, stripdir=code, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    app = DIST / NAME
    shutil.rmtree(app, ignore_errors=True)
    shutil.copytree(shell(), app)
    shutil.copytree(code, app / "_internal" / "hunter")
    licences(app / "_internal" / "licences")
    print(f"App: {app} ({sum(f.stat().st_size for f in app.rglob('*') if f.is_file()) / 1e6:.0f} MB)")
    return installer() or announce.main()


def made_from() -> dict:
    """What the shell is, apart from Python and the libraries' own versions."""
    return {"libraries": LIBRARIES, **{f: hashlib.sha256((ROOT / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for f in sorted(SHELL_FILES)}}


def shell() -> Path:
    """The shell for this SHELL number: the one kept from before, or a new one."""
    app, note = KEPT / NAME, KEPT / "made_from.json"
    if note.exists():
        if json.loads(note.read_text(encoding="utf-8")) != made_from():
            raise SystemExit("The shell changed. Raise SHELL in versions.py, and NEEDS_SHELL in version.py if the code needs the new one.")
        print(f"Shell {SHELL}: kept from before")
        return app
    args = ["--windowed", "--name", NAME, "--icon", ROOT / "static/icons/raxxla-hunter.ico",
            "--specpath", BUILD,
            "--exclude-module", "tkinter", "--version-file", write_version_file()]
    spec = BUILD / f"{NAME}.spec"
    run(sys.executable, "-m", "PyInstaller.utils.cliutils.makespec", *args, "shell.py")
    # Hundreds of modules: too long for a Windows command line, so they go in the spec file.
    text = spec.read_text(encoding="utf-8")
    assert text.count("hiddenimports=[]") == 1
    spec.write_text(text.replace("hiddenimports=[]", f"hiddenimports={LIBRARIES + standard_library()!r}"), encoding="utf-8")
    run(sys.executable, "-m", "PyInstaller", "--log-level", "ERROR", "--noconfirm", "--distpath", KEPT, "--workpath", BUILD / "work", spec)
    check_shell(BUILD / "work" / NAME)
    note.write_text(json.dumps(made_from(), indent=1), encoding="utf-8")
    print(f"Shell {SHELL}: new")
    return app


def installer() -> int:

    iscc = shutil.which("ISCC") or Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe"
    if "--no-installer" in sys.argv or not Path(iscc).exists():
        return 0
    run(iscc, "/Q", f"/DVersion={VERSION}", "scripts/installer.iss")
    setup = DIST / f"RaxxlaHunter-Setup-{VERSION}.exe"
    print(f"Installer: {setup} ({setup.stat().st_size / 1e6:.0f} MB)\nSHA-256: {hashlib.sha256(setup.read_bytes()).hexdigest()}")
    return 0


def write_version_file() -> Path:
    nums = (SHELL, 0, 0, 0)
    out = BUILD / "version_info.txt"
    out.write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={nums}, prodvers={nums}),
  kids=[StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', '{NAME}'), StringStruct('ProductName', '{NAME}'),
    StringStruct('FileVersion', 'shell {SHELL}'), StringStruct('ProductVersion', 'shell {SHELL}')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    return out


if __name__ == "__main__":
    raise SystemExit(main())
