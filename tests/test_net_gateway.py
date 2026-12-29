"""net_gateway.py is the one place allowed to call urllib.request.urlopen for
a live provider (see the module docstring). These tests prove the three
things it actually adds over a bare urlopen call: throttling per provider,
an audit trail of every attempt, and that failures still raise (callers rely
on that to fall back to their own stale cache)."""
from __future__ import annotations

import dataclasses
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import net_gateway
from tests.support import fake_network, no_network


class TestNetGateway(unittest.TestCase):

    def setUp(self):
        net_gateway._last_call.clear()
        net_gateway._audit.clear()
        net_gateway._cooldown_until.clear()
        self.addCleanup(net_gateway._cooldown_until.clear)

    def _config(self, **over):
        p = mock.patch.object(net_gateway, "CFG", dataclasses.replace(net_gateway.CFG, **over))
        p.start()
        self.addCleanup(p.stop)

    def test_kill_switch_covers_every_provider(self):
        self._config(network_enabled=False)
        with fake_network(b"{}") as sent:
            for provider in ("edsm", "spansh", "canonn"):
                with self.assertRaises(net_gateway.NetworkRefused):
                    net_gateway.fetch(provider, "https://example.invalid/x")
        self.assertEqual(sent, [])

    def test_disabled_provider_is_refused_and_canonn_defaults_on(self):
        from config import ProviderConfig
        self._config(network_enabled=True, providers=(ProviderConfig("edsm", enabled=False),))
        self.assertFalse(net_gateway.allowed("edsm"))
        self.assertTrue(net_gateway.allowed("canonn"))

    def test_only_https_is_fetched(self):
        with fake_network(b"{}") as sent:
            for url in ("file:///C:/x", "http://example.invalid/x"):
                with self.assertRaises(net_gateway.NetworkRefused):
                    net_gateway.fetch("canonn", url)
        self.assertEqual(sent, [])

    def test_429_stops_calls_to_that_provider_only(self):
        err = urllib.error.HTTPError("https://e.invalid", 429, "slow", {"Retry-After": "120"}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err) as opened:
            with self.assertRaises(urllib.error.HTTPError):
                net_gateway.fetch("edsm", "https://e.invalid")
            with self.assertRaises(net_gateway.NetworkRefused):
                net_gateway.fetch("edsm", "https://e.invalid")
            self.assertEqual(opened.call_count, 1)
        with fake_network(b"{}"):
            net_gateway.fetch("canonn", "https://e.invalid")

    def test_plain_server_error_starts_no_cooldown(self):
        err = urllib.error.HTTPError("https://e.invalid", 503, "down", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(urllib.error.HTTPError):
                net_gateway.fetch("edsm", "https://e.invalid")
        self.assertEqual(net_gateway._cooldown_until, {})

    def test_successful_fetch_is_logged(self):
        with fake_network(b'{"ok": true}'):
            result = net_gateway.fetch_json("edsm", "https://www.edsm.net/x", timeout=5)
        self.assertEqual(result, {"ok": True})
        log = net_gateway.audit_log()
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["provider"], "edsm")
        self.assertTrue(log[0]["ok"])

    def test_failed_fetch_raises_and_is_logged(self):
        with no_network():
            with self.assertRaises(Exception):
                net_gateway.fetch("edsm", "https://www.edsm.net/x", timeout=5)
        log = net_gateway.audit_log()
        self.assertEqual(len(log), 1)
        self.assertFalse(log[0]["ok"])
        self.assertIsNotNone(log[0]["error"])

    def test_empty_body_decodes_to_none(self):
        with fake_network(b""):
            result = net_gateway.fetch_json("edsm", "https://www.edsm.net/x", timeout=5)
        self.assertIsNone(result)

    def test_throttle_enforces_a_floor_between_calls(self):
        net_gateway._MIN_INTERVAL["edsm"] = 0.2
        try:
            with fake_network(b"{}"):
                start = time.time()
                net_gateway.fetch_json("edsm", "https://www.edsm.net/a", timeout=5)
                net_gateway.fetch_json("edsm", "https://www.edsm.net/b", timeout=5)
                elapsed = time.time() - start
            self.assertGreaterEqual(elapsed, 0.2)
        finally:
            net_gateway._MIN_INTERVAL["edsm"] = 0.3

    def test_audit_log_is_bounded(self):
        with fake_network(b"{}"):
            for _ in range(net_gateway._AUDIT_MAX + 10):
                net_gateway.fetch_json("canonn", "https://example.invalid/x", timeout=5)
        self.assertEqual(len(net_gateway.audit_log()), net_gateway._AUDIT_MAX)


if __name__ == "__main__":
    unittest.main()
