"""Catalog discovery uses original server ids without changing the chat transport."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from hermes_cli.model_switch_providers import _load_picker_endpoint
from hermes_cli.models import cached_fetch_api_models, probe_api_models
from hermes_cli.models_validate import catalog_api_mode, validate_requested_model


@pytest.fixture
def catalog_server():
    state = {"calls": [], "native_only": False, "rate_limited": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            headers = {name.lower(): value for name, value in self.headers.items()}
            state["calls"].append((self.path, headers))
            native = "anthropic-version" in headers
            code = 200
            next_page = state.get("paged") and self.path == "/v1/models?after_id=native-model"
            if self.path != "/v1/models" and not next_page:
                code = 404
            elif state["rate_limited"]:
                code = 429
            elif state["native_only"] and not native:
                code = 401
            ids = ["native-model"] if state["native_only"] else ["source-model", "source-model-high"]
            if native and not state["native_only"]:
                ids = ["compat-alias-one", "compat-alias-two"]
            if next_page:
                ids = ["native-model-2"]
            body = json.dumps({
                "data": [{"id": mid, "display_name": "Friendly Name"} for mid in ids],
                "has_more": bool(state.get("paged") and not next_page),
            }).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", state
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def _picker(url, headers=None, slug="cpa-anthropic"):
    return _load_picker_endpoint(slug, "test-key", url, "custom", headers, "anthropic_messages")


def test_only_cpa_prefers_the_original_model_ids(catalog_server):
    url, state = catalog_server
    assert _picker(url, slug="custom:cpa-anthropic") == ["source-model", "source-model-high"]
    assert _picker(url, slug="custom:another") == ["compat-alias-one", "compat-alias-two"]
    status = validate_requested_model("source-model", "custom:cpa-anthropic", api_key="test-key",
                                      base_url=url, api_mode="anthropic_messages")
    assert status["recognized"] and status["persist"]


def test_anthropic_chat_gets_original_catalog_ids_and_disk_cache(catalog_server):
    url, state = catalog_server
    mode = catalog_api_mode("cpa-anthropic", "anthropic_messages")
    ids = cached_fetch_api_models("test-key", url, api_mode=mode, headers={"X-Tenant": "one"})
    assert ids == ["source-model", "source-model-high"]
    assert len(state["calls"]) == 1
    headers = state["calls"][0][1]
    assert headers["authorization"] == "Bearer test-key"
    assert headers["x-tenant"] == "one"
    assert "x-api-key" not in headers
    assert "anthropic-version" not in headers
    cached = cached_fetch_api_models(
        "test-key", url, api_mode=mode, headers={"X-Tenant": "one"}, cache_only=True)
    assert cached == ids
    assert len(state["calls"]) == 1


def test_native_only_anthropic_catalog_falls_back_without_rewriting_ids(catalog_server):
    url, state = catalog_server
    state["native_only"] = True
    result = _picker(url)
    assert result == ["native-model"]
    assert len(state["calls"]) == 2
    assert state["calls"][0][1]["authorization"] == "Bearer test-key"
    assert state["calls"][1][1]["x-api-key"] == "test-key"
    assert state["calls"][1][1]["anthropic-version"] == "2023-06-01"


def test_native_fallback_keeps_auth_and_cursor_across_pages(catalog_server):
    url, state = catalog_server
    state.update(native_only=True, paged=True)
    result = probe_api_models("test-key", url, api_mode=catalog_api_mode("cpa-anthropic", "anthropic_messages"),
                              raw_picker_catalog=True)
    assert result["models"] == ["native-model", "native-model-2"]
    path, headers = state["calls"][-1]
    assert path == "/v1/models?after_id=native-model"
    assert headers["x-api-key"] == "test-key" and "authorization" not in headers


def test_rate_limit_does_not_trigger_anthropic_auth_retry(catalog_server):
    url, state = catalog_server
    state["rate_limited"] = True
    result = _picker(url)
    assert result is None
    assert len(state["calls"]) == 2  # /v1/models then the existing /models URL fallback
    assert all("anthropic-version" not in headers for _, headers in state["calls"])


@pytest.fixture
def native_catalog_server():
    state = {"ids": ["future-model", "vendor/custom-alias"], "calls": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            state["calls"].append(self.path)
            authorized = self.headers.get("x-goog-api-key") == "native-key"
            body = json.dumps({"models": [{"name": "models/" + mid, "displayName": "Friendly label"}
                                          for mid in state["ids"]]}).encode()
            self.send_response(200 if authorized and self.path == "/v1beta/models" else 403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1beta", state
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_native_catalog_uses_server_ids_and_native_auth(native_catalog_server):
    url, state = native_catalog_server
    result = probe_api_models("native-key", url, api_mode=catalog_api_mode("cpa-gemini", "chat_completions"))
    assert result["models"] == state["ids"]
    assert result["resolved_base_url"] == url
    assert state["calls"] == ["/v1beta/models"]


def test_native_catalog_refresh_finds_new_models_without_config(native_catalog_server):
    url, state = native_catalog_server
    mode = catalog_api_mode("custom:cpa-gemini", "chat_completions")
    assert cached_fetch_api_models("native-key", url, api_mode=mode) == state["ids"]
    state["ids"].append("new-server-model")
    assert cached_fetch_api_models("native-key", url, api_mode=mode, force_refresh=True) == state["ids"]
    assert cached_fetch_api_models("native-key", url, api_mode=mode, cache_only=True) == state["ids"]
    assert state["calls"] == ["/v1beta/models", "/v1beta/models"]
