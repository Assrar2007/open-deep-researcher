from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

from researcher.providers import (
    OpenAICompatibleProvider,
    ProviderError,
    ResearchLimits,
    Settings,
    TavilySearchProvider,
)


class ProviderAdapterTests(unittest.TestCase):
    def test_tavily_search_uses_bounded_depth_and_keeps_key_in_request_body(self):
        with patch(
            "researcher.providers._post_json",
            return_value={"results": [{"url": "https://example.org"}]},
        ) as post:
            results = TavilySearchProvider("private-test-key").search(
                "a research query", max_results=50, depth="advanced"
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(post.call_args.args[0], "https://api.tavily.com/search")
        payload = post.call_args.args[1]
        self.assertEqual(payload["api_key"], "private-test-key")
        self.assertEqual(payload["max_results"], 10)
        self.assertEqual(payload["search_depth"], "advanced")
        self.assertNotIn("private-test-key", post.call_args.args[0])

    def test_model_adapter_extracts_json_and_surfaces_malformed_output(self):
        response = {
            "choices": [{"message": {"content": json.dumps({"title": "A brief"})}}]
        }
        with patch("researcher.providers._post_json", return_value=response) as post:
            result = OpenAICompatibleProvider(
                "key", "https://api.example.test/v1", "model"
            ).complete_json("plan", {"question": "test"})
        self.assertEqual(result, {"title": "A brief"})
        self.assertEqual(
            post.call_args.args[1]["response_format"], {"type": "json_object"}
        )

        with patch(
            "researcher.providers._post_json",
            return_value={"choices": [{"message": {"content": "not json"}}]},
        ):
            with self.assertRaisesRegex(ProviderError, "requested JSON"):
                OpenAICompatibleProvider(
                    "key", "https://api.example.test/v1", "model"
                ).complete_json("plan", {})

    def test_model_endpoint_requires_https_or_loopback_http(self):
        unsafe = Settings("", "key", "http://model.example.com/v1", "model", ResearchLimits())
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            unsafe.validate_model_endpoint()
        local = Settings("", "", "http://localhost:11434/v1", "local-model", ResearchLimits())
        local.validate_model_endpoint()
        self.assertTrue(local.model_configured)

    def test_environment_resource_limits_are_validated(self):
        with patch.dict(os.environ, {"RESEARCH_MAX_SOURCES": "21"}):
            with self.assertRaisesRegex(ValueError, "RESEARCH_MAX_SOURCES"):
                ResearchLimits.from_env()


if __name__ == "__main__":
    unittest.main()
