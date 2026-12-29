"""Small, replaceable adapters for Tavily search and OpenAI-compatible models."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class ProviderError(Exception):
    """A safe, user-displayable provider or provider-response error.

    ``retryable`` marks transient failures (rate limits, 5xx, network errors).
    """

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504}
MAX_RETRIES = 2
RETRY_BASE_DELAY = 1.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float = 35,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=max(1, timeout)) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise ProviderError(
                "Provider rate limit reached (HTTP 429). Wait a moment or check your plan's usage limits.",
                retryable=True,
            ) from None
        if error.code in {401, 403}:
            raise ProviderError(
                f"Provider rejected the credentials (HTTP {error.code}). Check the API key."
            ) from None
        raise ProviderError(
            f"Provider returned HTTP {error.code}. Check its settings or usage limits.",
            retryable=error.code in RETRY_STATUSES,
        ) from None
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError):
        raise ProviderError(
            "Could not reach the configured provider. Check the connection and try again.",
            retryable=True,
        ) from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("Provider response exceeded the 2 MB response limit.")
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ProviderError("Provider returned invalid JSON.") from None
    if not isinstance(parsed, dict):
        raise ProviderError("Provider returned an unexpected response shape.")
    return parsed


def post_json_with_retry(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float = 35,
    retries: int = MAX_RETRIES,
    base_delay: float = RETRY_BASE_DELAY,
    sleep=time.sleep,
) -> dict[str, Any]:
    """POST with bounded exponential backoff for transient provider errors only.

    The total time spent never exceeds ``timeout`` (the caller's remaining budget).
    """
    deadline = time.monotonic() + max(1, timeout)
    attempt = 0
    while True:
        remaining = deadline - time.monotonic()
        try:
            return _post_json(url, payload, headers, timeout=remaining)
        except ProviderError as error:
            delay = base_delay * (2**attempt)
            if (
                not error.retryable
                or attempt >= retries
                or deadline - time.monotonic() <= delay + 1
            ):
                raise
            sleep(delay)
            attempt += 1


@dataclass(frozen=True)
class Settings:
    tavily_api_key: str
    model_api_key: str
    model_base_url: str
    model_name: str
    limits: "ResearchLimits"

    @classmethod
    def from_env(cls) -> "Settings":
        base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
        model_name = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
        settings = cls(
            tavily_api_key=os.environ.get("TAVILY_API_KEY", "").strip(),
            model_api_key=os.environ.get("OPENAI_API_KEY", "").strip(),
            model_base_url=base_url,
            model_name=model_name,
            limits=ResearchLimits.from_env(),
        )
        settings.validate_model_endpoint()
        return settings

    def validate_model_endpoint(self) -> None:
        parsed = urllib.parse.urlsplit(self.model_base_url)
        host = (parsed.hostname or "").lower()
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if (
            parsed.scheme not in {"http", "https"}
            or not host
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or (parsed.scheme != "https" and host not in local_hosts)
        ):
            raise ValueError(
                "OPENAI_BASE_URL must use HTTPS, or HTTP on localhost for a local model."
            )

    @property
    def model_configured(self) -> bool:
        host = (urllib.parse.urlsplit(self.model_base_url).hostname or "").lower()
        return bool(self.model_api_key) or host in {"localhost", "127.0.0.1", "::1"}

    @property
    def search_configured(self) -> bool:
        return bool(self.tavily_api_key)


class TavilySearchProvider:
    def __init__(self, api_key: str):
        self._api_key = api_key

    def search(
        self, query: str, max_results: int = 5, depth: str = "basic", timeout: float = 35
    ) -> list[dict[str, Any]]:
        if not self._api_key:
            raise ProviderError("Web search is not configured. Set TAVILY_API_KEY and restart the app.")
        data = post_json_with_retry(
            "https://api.tavily.com/search",
            {
                "api_key": self._api_key,
                "query": query,
                "search_depth": depth if depth in {"fast", "basic", "advanced"} else "basic",
                "max_results": min(max_results, 10),
                "include_answer": False,
                "include_raw_content": False,
                "include_images": False,
            },
            {},
            timeout=timeout,
        )
        results = data.get("results")
        if not isinstance(results, list):
            raise ProviderError("Web search returned no valid results list.")
        return [item for item in results if isinstance(item, dict)]


class OpenAICompatibleProvider:
    def __init__(self, api_key: str, base_url: str, model: str):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model

    def complete_json(
        self,
        system_prompt: str,
        user_payload: dict[str, Any],
        timeout: float = 35,
    ) -> dict[str, Any]:
        host = (urllib.parse.urlsplit(self._base_url).hostname or "").lower()
        if not self._api_key and host not in {"localhost", "127.0.0.1", "::1"}:
            raise ProviderError("The language model is not configured. Set OPENAI_API_KEY or use a local model.")
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        data = post_json_with_retry(
            f"{self._base_url}/chat/completions",
            {
                "model": self._model,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
                ],
            },
            headers,
            timeout=timeout,
        )
        try:
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError
            result = json.loads(content)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            raise ProviderError("The language model did not return the requested JSON structure.") from None
        if not isinstance(result, dict):
            raise ProviderError("The language model returned an unexpected JSON shape.")
        return result


@dataclass(frozen=True)
class ResearchLimits:
    max_searches: int = 6
    max_sources: int = 10
    max_run_seconds: int = 240
    max_model_calls: int = 3

    @classmethod
    def from_env(cls) -> "ResearchLimits":
        return cls(
            max_searches=_bounded_env_int("RESEARCH_MAX_SEARCHES", 6, 1, 6),
            max_sources=_bounded_env_int("RESEARCH_MAX_SOURCES", 10, 1, 20),
            max_run_seconds=_bounded_env_int("RESEARCH_MAX_RUN_SECONDS", 240, 30, 600),
            max_model_calls=_bounded_env_int("RESEARCH_MAX_MODEL_CALLS", 3, 2, 3),
        )


def _bounded_env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}.") from None
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}.")
    return value
