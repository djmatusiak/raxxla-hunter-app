"""Hunter updating itself (updates.py) and announcing a version (scripts/announce.py)."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import announce
import desktop
import net_gateway
import server_control
import updates
import versions
from tests.support import isolated_app
from version import VERSION

HEAD = {"X-Raxxla-Control": "1"}
SETUP = b"MZ pretend installer"
GOOD = {"version": "99.0.0", "notes": ["Shiny"], "url": "https://example.com/s.exe", "size": len(SETUP),
        "sha256": hashlib.sha256(SETUP).hexdigest()}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.app = mock.Mock()
        for p in (mock.patch.object(updates, "FOLDER", self.dir), mock.patch.object(updates, "AFTER", self.dir / "installing.json"),
                  mock.patch.object(server_control, "DESKTOP", self.app),
                  mock.patch.object(versions, "FOLDER", self.dir / "versions"), mock.patch.object(versions, "STATE", self.dir / "versions" / "versions.json"),
                  mock.patch.object(versions, "RUNNING", versions.BUILTIN),
                  mock.patch.dict(updates._state, {"status": "idle", "found": None, "done": 0, "error": None, "updated": None}),
                  mock.patch.dict(net_gateway._MIN_INTERVAL, {"updates": 0})):
            p.start()
            self.addCleanup(p.stop)

    def site(self, body):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        return mock.patch.object(net_gateway.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(body))

    def check(self, body):
        with self.site(body):
            updates.check()
        return updates.state()


class TestChecking(Base):
    def test_finds_a_newer_one(self):
        s = self.check(GOOD)
        self.assertEqual((s["status"], s["newer"]), ("available", {"version": "99.0.0", "notes": ["Shiny"], "size": len(SETUP)}))

    def test_never_goes_back_or_sideways(self):
        for v in (VERSION, "0.0.1", "0.8.99"):
            self.assertEqual(self.check({**GOOD, "version": v})["status"], "newest", v)

    def test_ten_is_more_than_nine(self):
        self.assertGreater(updates.number("0.10.0"), updates.number("0.9.9"))
        self.assertEqual(updates.number("1.0"), updates.number("1.0.0"))

    def test_nothing_to_install_yet(self):
        self.assertEqual(self.check({"version": "99.0.0"})["status"], "newest")

    def test_anything_odd_is_a_failed_check(self):
        for body in (b"<!doctype html>", b"[]", b"\xff", {**GOOD, "version": "1.0; rm"}, {**GOOD, "version": 9}, {**GOOD, "url": "http://example.com/s.exe"},
                     {**GOOD, "url": "file:///c:/x"}, {**GOOD, "size": 0}, {**GOOD, "size": True}, {**GOOD, "size": 10**12},
                     {**GOOD, "sha256": "A" * 64}, {**GOOD, "sha256": None}, {**GOOD, "url": "http://127.0.0.1/s.exe"}):
            s = self.check(body)
            self.assertEqual((s["status"], s["newer"]), ("failed", None), body)
            self.assertTrue(s["error"])

    def test_only_this_computer_can_stand_in_for_the_site(self):
        for url, used in (("https://evil.example/v.json", updates.SITE), ("http://127.0.0.1:1/v.json", "http://127.0.0.1:1/v.json")):
            with mock.patch.dict("os.environ", RAXXLA_UPDATE_URL=url):
                self.assertEqual(updates._url(), used)


class TestInstalling(Base):
    def install(self, body):
        self.check(GOOD)
        with self.site(body), mock.patch.object(updates.threading, "Thread") as thread:
            updates.install()
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        return updates.state()

    def test_the_right_file_is_handed_over(self):
        self.assertEqual(self.install(SETUP)["status"], "installing")
        setup = self.app.install.call_args.args[0]
        self.assertEqual(setup.read_bytes(), SETUP)

    def test_a_wrong_file_is_deleted_and_never_run(self):
        for body in (SETUP[:-1] + b"!", SETUP + b"more", b"", SETUP[:5]):
            s = self.install(body)
            self.assertEqual(s["status"], "available")     # so it can be tried again
            self.assertIn("deleted", s["error"])
            self.assertEqual(list(self.dir.iterdir()), [])
        self.app.install.assert_not_called()

    def test_needs_the_app_and_something_found(self):
        self.assertRaises(updates.UpdateError, updates.install)
        self.check(GOOD)
        with mock.patch.object(server_control, "DESKTOP", None):
            self.assertRaises(updates.UpdateError, updates.install)

    def test_says_what_changed_after(self):
        for version, said in ((VERSION, {"version": VERSION, "notes": ["Shiny"]}), ("99.0.0", None)):
            updates._state["updated"] = None
            updates.AFTER.write_text(json.dumps({"version": version, "notes": ["Shiny"]}))
            (self.dir / "RaxxlaHunter-Setup-1.0.0.exe").write_bytes(b"x")
            with mock.patch.object(updates.threading, "Thread"):
                updates.start()
            self.assertEqual(updates.state()["updated"], said)
            self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_page_needs_our_own_header(self):
        with isolated_app() as (client, _):
            self.assertEqual(client.post("/api/update/install").status_code, 403)
            self.assertEqual(client.post("/api/update/install", headers=HEAD).status_code, 409)
            self.assertEqual(client.post("/api/update/nope", headers=HEAD).status_code, 404)
            self.assertEqual(client.get("/api/update").get_json()["version"], VERSION)

    def test_the_installer_starts_only_once_the_window_is_gone(self):
        d = desktop.Desktop()
        d.window = mock.Mock()
        with mock.patch.object(desktop, "hand_over") as go:
            d.install(Path("x.exe"))
        d.window.destroy.assert_called_once()
        go.assert_not_called()

    def test_hunter_comes_back_if_windows_blocks_the_installer(self):
        with mock.patch.object(desktop.subprocess, "Popen", side_effect=[OSError("blocked by policy"), mock.Mock()]) as run, \
                mock.patch.object(desktop, "message") as said, mock.patch.object(desktop, "ctypes"):
            desktop.hand_over(self.dir / "s.exe")
        said.assert_called_once()
        self.assertIn("--restarted", run.call_args.args[0])


def code_zip(version, **files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in {"version.py": f'VERSION = "{version}"\nNEEDS_SHELL = 1\n', "desktop.py": "", **files}.items():
            z.writestr(name, text)
    return out.getvalue()


class TestCodeUpdates(Base):
    def offer(self, body, version="99.0.0", shell=versions.SHELL):
        return {**GOOD, "version": version, "code": {"shell": shell, "url": "https://example.com/h.zip", "size": len(body),
                                                     "sha256": hashlib.sha256(body).hexdigest()}}

    def install(self, body, version="99.0.0"):
        self.check(self.offer(body, version))
        with self.site(body), mock.patch.object(updates.threading, "Thread") as thread:
            updates.install()
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        after = updates.state()
        updates._state["status"] = "idle"       # the restart
        return after

    def test_goes_in_its_own_folder_and_restarts(self):
        self.install(code_zip("99.0.0"))
        self.app.restart.assert_called_once()
        self.app.install.assert_not_called()
        self.assertEqual(versions.choose(), self.dir / "versions" / "99.0.0")

    def test_a_newer_shell_takes_the_whole_installer(self):
        for shell, size in ((versions.SHELL, 1), (versions.SHELL + 1, len(SETUP))):
            self.assertEqual(updates.read(json.dumps(self.offer(b"x", shell=shell)).encode())["size"], size)

    def test_a_download_that_lies_changes_nothing(self):
        for body in (code_zip("98.0.0"), b"not a zip"):
            self.assertTrue(self.install(body)["error"])
            self.assertEqual(versions.choose(), versions.BUILTIN)
        self.app.restart.assert_not_called()

    def test_a_version_that_cannot_start_goes_away(self):
        self.install(code_zip("99.0.0"))
        with mock.patch.object(versions, "RUNNING", versions.choose()):
            self.assertTrue(versions.failed())
            self.assertFalse(versions.failed())     # nothing further back
        self.assertEqual(versions.choose(), versions.BUILTIN)
        self.assertEqual(updates.state()["failed"], "99.0.0")
        self.assertEqual(updates.state()["others"], [])
        self.assertEqual(self.check(self.offer(b"x"))["status"], "newest")      # not offered again
        updates.seen()
        self.assertIsNone(updates.state()["failed"])

    def test_two_starts_without_a_page_count_as_broken(self):
        self.install(code_zip("99.0.0"))
        for _ in range(versions.TRIES):
            with mock.patch.object(versions, "RUNNING", versions.choose()):
                self.assertNotEqual(versions.RUNNING, versions.BUILTIN)
                versions.trying()
        self.assertEqual(versions.choose(), versions.BUILTIN)

    def test_once_its_page_opened_it_stays(self):
        self.install(code_zip("99.0.0"))
        with mock.patch.object(versions, "RUNNING", versions.choose()), isolated_app() as (client, _):
            client.get("/api/update")
            for _ in range(5):
                versions.trying()
            self.assertFalse(versions.failed())
        self.assertEqual(versions.choose().name, "99.0.0")

    def test_a_newer_installer_wins(self):
        self.install(code_zip("99.0.0"))
        s = json.loads(versions.STATE.read_text())
        versions.STATE.write_text(json.dumps({**s, "builtin": "0.0.1"}))
        self.assertEqual(versions.choose(), versions.BUILTIN)
        for broken in ("[]", "{", ""):
            versions.STATE.write_text(broken)
            self.assertEqual(versions.choose(), versions.BUILTIN)

    def test_switching_by_hand(self):
        for v in ("9.9.9", "..", "0.0.1"):
            self.assertRaises(updates.UpdateError, updates.use, v)
        self.install(code_zip("99.0.0"))
        self.app.reset_mock()
        updates.use("99.0.0")
        self.app.restart.assert_called_once()
        with isolated_app() as (client, _):
            self.assertEqual(client.post("/api/update/use/99.0.0").status_code, 403)
            self.assertEqual(client.post("/api/update/use/9.9.9", headers=HEAD).status_code, 409)

    def test_old_versions_are_tidied_away(self):
        for n in range(6):
            f = versions.FOLDER / f"0.0.{n + 1}"
            f.mkdir(parents=True)
            (f / "version.py").write_text(f'VERSION = "{f.name}"\n')
            (f / "desktop.py").write_text("")
        with mock.patch.object(updates.threading, "Thread"):
            updates.start()
        self.assertEqual(sorted(p.name for p in versions.FOLDER.iterdir()), ["0.0.5", "0.0.6"])


class TestRelease(Base):
    def test_a_release_is_what_hunter_reads(self):
        (self.dir / "dist").mkdir()
        for name in (f"RaxxlaHunter-Setup-{VERSION}.exe", f"raxxla-hunter-{VERSION}.zip"):
            (self.dir / "dist" / name).write_bytes(SETUP)
        (self.dir / "CHANGES.md").write_text(f"## {VERSION}\n\n- One\n- Two\n\n## 0.0.1\n\n- Old\n")
        with mock.patch.object(announce, "ROOT", self.dir), mock.patch("builtins.print"):
            announce.main()
            announce.main()     # building again replaces it
        out = self.dir / "dist" / f"release-{VERSION}"
        d = updates.read((out / "hunter-version.json").read_bytes())
        self.assertEqual((d["version"], d["notes"], d["sha256"], d["kind"]), (VERSION, ["One", "Two"], GOOD["sha256"], "code"))
        whole = json.loads((out / "hunter-version.json").read_text())
        self.assertTrue(whole["url"].endswith(".exe"))      # Hunter 0.9.1 reads only this one
        for f in (whole, whole["code"]):
            self.assertEqual((out / f["url"].rsplit("/", 1)[1]).read_bytes(), SETUP)
            self.assertIn(f"/v{VERSION}/", f["url"])

    def test_every_version_says_what_is_new(self):
        text = (Path(__file__).resolve().parent.parent / "CHANGES.md").read_text(encoding="utf-8")
        self.assertTrue(announce.notes(VERSION, text))
        self.assertRaises(SystemExit, announce.notes, "9.9.9", text)
        self.assertRaises(SystemExit, announce.notes, "1.0.0", "## 1.0.0\n\n- " + "x" * (updates.MAX_NOTE + 1))


if __name__ == "__main__":
    unittest.main()
