"""Native generateContent on an explicitly configured CPA relay."""
from functools import lru_cache
from time import monotonic
from typing import Any

import httpx

from providers.base import ProviderProfile


def _read_catalog(base_url, api_key, timeout, headers=None):
    request_headers = {"x-goog-api-key": api_key} if api_key else {}
    request_headers.update(headers or {})
    rows = {}
    seen_tokens = set()
    params = {}
    with httpx.Client(timeout=timeout, headers=request_headers) as client:
        while True:
            response = client.get(base_url.rstrip("/") + "/models", params=params)
            response.raise_for_status()
            page = response.json()
            rows.update((row["name"].removeprefix("models/"), row) for row in page["models"])
            token = page.get("nextPageToken")
            if not token:
                return rows
            if token in seen_tokens:
                raise ValueError("Repeated Gemini catalog page")
            seen_tokens.add(token)
            params = {"pageToken": token}


@lru_cache(maxsize=16)
def _catalog(base_url, api_key, timeout, time_bucket):
    return _read_catalog(base_url, api_key, timeout)


class GeminiRelayProfile(ProviderProfile):
    def build_extra_body(self, *, session_id=None, **context):
        from agent.reasoning_effort import gemini_thinking_config

        thinking = gemini_thinking_config(context.get("model"), context.get("reasoning_config"))
        return {"thinking_config": thinking} if thinking else {}

    def create_client(self, **kwargs: Any) -> Any:
        from .native_adapter import GeminiNativeClient

        if not kwargs.get("base_url"):
            raise ValueError("Configure a Gemini relay base_url before using cpa-gemini")
        return GeminiNativeClient(**kwargs)

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        if not base_url:
            return None
        try:
            return list(_catalog(base_url, api_key, timeout, int(monotonic() // 300)))
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            return None

    def fetch_picker_models(self, *, api_key, base_url, headers=None):
        """A provider tap requests a fresh Gemini catalog, independent of the modality cache."""
        return list(_read_catalog(base_url, api_key, 5.0, headers))

    def catalog_vision_support(self, model, base_url, api_key):
        rows = _catalog(base_url, api_key, 3.0, int(monotonic() // 300))
        modalities = rows.get(model, {}).get("supportedInputModalities")
        return "image" in modalities if isinstance(modalities, list) else None


relay = GeminiRelayProfile(
    name="cpa-gemini", aliases=("custom:cpa-gemini",), display_name="CPA Gemini",
    api_mode="chat_completions", base_url="", auth_type="api_key",
    supports_vision=True, strict_client=True, forwards_max_tokens=True,
    replays_tool_call_signatures=True,
)
