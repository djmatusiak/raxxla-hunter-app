"""The commander's picture."""
import base64
import unittest
from unittest import mock

import avatar
import lighthouse
from tests.support import isolated_app

PNG, JPG = b"\x89PNG\r\n\x1a\n" + b"p" * 20, b"\xff\xd8\xff" + b"j" * 21
CONTROL = {"X-Raxxla-Control": "1"}


class TestAvatar(unittest.TestCase):

    def test_set_replace_and_remove(self):
        with isolated_app() as (client, tmp):
            self.assertTrue(avatar.STORE.is_relative_to(tmp), "never the real picture")
            before = avatar.STORE.with_name("avatar-previous.png")
            self.assertEqual(client.get("/avatar.png").status_code, 404)
            self.assertEqual(client.post("/api/avatar", data=PNG).status_code, 403)
            for bad in (b"", b"<svg onload=x>", PNG + b"0" * avatar.MAX_BYTES):
                self.assertIn(client.post("/api/avatar", data=bad, headers=CONTROL).status_code, (400, 413))
            for raw, kind in ((PNG, "image/png"), (JPG, "image/jpeg")):
                self.assertEqual(client.post("/api/avatar", data=raw, headers=CONTROL).status_code, 200)
                r = client.get("/avatar.png")
                self.assertEqual((r.data, r.mimetype), (raw, kind))
            self.assertEqual(before.read_bytes(), PNG, "the one it replaced is kept")
            self.assertEqual(client.delete("/api/avatar", headers=CONTROL).status_code, 200)
            self.assertEqual((client.get("/avatar.png").status_code, before.read_bytes()), (404, JPG))

    def test_the_one_on_lighthouse(self):
        with mock.patch.object(lighthouse, "_link", return_value={"key": "k"}):
            for said, ok in ((f"data:image/jpeg;base64,{base64.b64encode(JPG).decode()}", True), ("", False), (None, False), ("https://example.com/a.jpg", False), ("data:image/jpeg;base64,A", False)):
                with mock.patch.object(lighthouse, "_ask", return_value={"picture": said}) as ask:
                    if ok:
                        self.assertEqual(lighthouse.picture("Demo"), JPG)
                        self.assertEqual(ask.call_args.args, ("picture",))
                    else:
                        with self.assertRaises(lighthouse.LighthouseError):
                            lighthouse.picture("Demo")


if __name__ == "__main__":
    unittest.main()
