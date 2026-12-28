from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from researcher.providers import (
    ResearchLimits,
    Settings,
)
from researcher.server import create_registry, make_handler


class LocalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = Settings("", "", "https://api.openai.com/v1", "test-model", ResearchLimits())
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(cls.settings, create_registry(cls.settings)),
        )
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_config_reports_missing_providers_without_exposing_credentials(self):
        with urllib.request.urlopen(f"{self.base}/api/config") as response:
            config = json.loads(response.read())
        self.assertFalse(config["search_configured"])
        self.assertFalse(config["model_configured"])
        self.assertNotIn("api_key", json.dumps(config))
        self.assertEqual(config["limits"]["max_sources"], 10)

    def test_unconfigured_brief_returns_explicit_provider_error(self):
        request = urllib.request.Request(
            f"{self.base}/api/brief",
            data=json.dumps({"question": "What makes a research question useful?"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request)
        self.assertEqual(raised.exception.code, 503)
        body = json.loads(raised.exception.read())
        raised.exception.close()
        self.assertIn("language model is not configured", body["error"])

    def test_rejects_cross_origin_mutations(self):
        request = urllib.request.Request(
            f"{self.base}/api/brief",
            data=json.dumps({"question": "What makes a research question useful?"}).encode(),
            headers={
                "Content-Type": "application/json",
                "Origin": "http://untrusted.example",
            },
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request)
        self.assertEqual(raised.exception.code, 400)
        self.assertIn("Cross-origin", raised.exception.read().decode())
        raised.exception.close()

    def test_serves_application_assets(self):
        with urllib.request.urlopen(f"{self.base}/") as response:
            page = response.read().decode()
        self.assertIn("Cite every claim", page)
        with urllib.request.urlopen(f"{self.base}/app.js") as response:
            self.assertIn(b"function exportReport", response.read())


if __name__ == "__main__":
    unittest.main()
