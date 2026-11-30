"""Native generateContent on an explicitly configured CPA relay."""
from typing import Any

import httpx

from .api_key import GeminiProfile


class GeminiRelayProfile(GeminiProfile):
    def create_client(self, **kwargs: Any) -> Any:
        from .native_adapter import GeminiNativeClient

        if not kwargs.get("base_url"):
            raise ValueError("Configure a Gemini relay base_url before using cpa-gemini")
        return GeminiNativeClient(**kwargs)

    def fetch_models(self, *, api_key=None, base_url=None, timeout=8.0):
        if not base_url:
            return None
        try:
            response = httpx.get(
                base_url.rstrip("/") + "/models",
                headers={"x-goog-api-key": api_key} if api_key else {},
                timeout=timeout,
            )
            response.raise_for_status()
            return [row["name"].removeprefix("models/") for row in response.json()["models"]]
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            return None


relay = GeminiRelayProfile(
    name="cpa-gemini", aliases=("custom:cpa-gemini",), display_name="CPA Gemini",
    api_mode="chat_completions", base_url="", auth_type="api_key",
    supports_vision=True, strict_client=True, forwards_max_tokens=True,
    replays_tool_call_signatures=True,
)
