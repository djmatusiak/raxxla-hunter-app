"""Host / Origin gate and security headers (server_control.install_guards)."""
import unittest

from flask import Flask

import server_control


def make(host="127.0.0.1", csp=server_control.APP_CSP):
    app = Flask(__name__)
    server_control.install_guards(app, host, csp=csp)
    app.add_url_rule("/r", "r", lambda: "ok", methods=["GET", "POST", "DELETE"])
    app.add_url_rule("/api/r", "api_r", lambda: "ok")
    return app.test_client()


class RequestGuards(unittest.TestCase):
    def test_loopback_hosts_served(self):
        c = make()
        for h in ("127.0.0.1:8765", "localhost:8765", "localhost", "[::1]:8765"):
            self.assertEqual(c.get("/r", headers={"Host": h}).status_code, 200, h)

    def test_rebound_host_refused(self):
        self.assertEqual(make().get("/r", headers={"Host": "evil.example:8765"}).status_code, 403)

    def test_lan_bind_skips_host_check(self):
        self.assertEqual(make("0.0.0.0").get("/r", headers={"Host": "192.168.1.5:8765"}).status_code, 200)

    def test_same_origin_write_allowed(self):
        r = make().post("/r", headers={"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765",
                                       "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 200)

    def test_cross_site_write_refused(self):
        c = make()
        self.assertEqual(c.post("/r", headers={"Host": "127.0.0.1:8765",
                                               "Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(c.post("/r", headers={"Host": "127.0.0.1:8765",
                                               "Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(c.delete("/r", headers={"Host": "127.0.0.1:8765",
                                                 "Origin": "null"}).status_code, 403)

    def test_cross_site_api_read_refused(self):
        # An <img src="http://127.0.0.1:8765/api/...?refresh=1"> on any page
        # would otherwise spend EDSM/Spansh calls.
        c = make()
        for site in ("cross-site", "same-site"):
            self.assertEqual(c.get("/api/r", headers={"Sec-Fetch-Site": site}).status_code, 403)
        for site in ("same-origin", "none"):
            self.assertEqual(c.get("/api/r", headers={"Sec-Fetch-Site": site}).status_code, 200)
        self.assertEqual(c.get("/api/r").status_code, 200)

    def test_link_to_a_page_still_works(self):
        self.assertEqual(make().get("/r", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)

    def test_headers(self):
        r = make().get("/r")
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
        r = make(csp=None).get("/r")
        self.assertNotIn("Content-Security-Policy", r.headers)
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")


if __name__ == "__main__":
    unittest.main()
