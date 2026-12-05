"""Chat /model picker: every model of a provider reaches the adapter; each adapter bounds its own
rendering (Telegram pages, Discord/Slack cap and say "N more"), so the shared listing never cuts
a row below what the adapter can show (#129260)."""

import json
import types

import pytest

import gateway.run as gateway_run
from gateway.config import Platform
from gateway.platforms.base import MessageEvent, MessageType
from gateway.run import GatewayRunner
from gateway.session import SessionSource

_MODELS = [f"bigcat-model-{i:02d}" for i in range(1, 81)]


class _CapturingPickerAdapter:
    def __init__(self):
        self.providers = None

    async def send_model_picker(self, *, providers, **kwargs):
        self.providers = providers
        return types.SimpleNamespace(success=True)


@pytest.mark.asyncio
async def test_model_picker_receives_a_providers_whole_catalog(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    # JSON is valid YAML: a built-in provider whose catalog the user extended past 50 models.
    (home / "config.yaml").write_text(json.dumps({
        "model": {"provider": "deepseek", "default": "bigcat-model-01"},
        "providers": {"deepseek": {"models": _MODELS}}}), encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-not-a-key")
    monkeypatch.setattr(gateway_run, "_hermes_home", home)
    monkeypatch.setattr("agent.models_dev.fetch_models_dev", dict)

    adapter = _CapturingPickerAdapter()
    runner = object.__new__(GatewayRunner)
    runner.adapters = {Platform.TELEGRAM: adapter}
    runner._voice_mode, runner._session_model_overrides, runner._running_agents = {}, {}, {}
    event = MessageEvent(text="/model", message_type=MessageType.TEXT,
                         source=SessionSource(platform=Platform.TELEGRAM, chat_id="1", chat_type="dm"))

    assert await runner._handle_model_command(event) is None  # the picker was sent
    row = next(p for p in adapter.providers if p["slug"] == "deepseek")
    assert row["total_models"] >= len(_MODELS)
    assert len(row["models"]) == row["total_models"]
    assert set(_MODELS) <= set(row["models"])


def test_on_demand_catalog_preserves_raw_ids_and_reprobes_only_the_tapped_route(monkeypatch):
    from hermes_cli.model_switch_providers import list_picker_providers
    from hermes_cli import models
    monkeypatch.setattr("agent.models_dev.fetch_models_dev", dict)
    calls = []
    label = "org/gpt-image-2"
    def get_json(url, *, headers, **kwargs):
        calls.append((url, headers))
        if "after_id=" in url:
            return {"data": [{"id": "org/model.final", "display_name": "Friendly"}]}
        return {"data": [{"id": label}], "has_more": True, "last_id": label}

    monkeypatch.setattr(models, "_get_json", get_json)
    base = "http://127.0.0.1:29911"
    routes = {
        "route-a": {"base_url": base, "api_key": "a", "api_mode": "anthropic_messages"},
        "route-b": {"base_url": base, "api_key": "b", "api_mode": "chat_completions"},
    }
    loaders = {}
    list_picker_providers(user_providers=routes, catalog_loaders=loaders,
                          non_blocking_catalogs=True, probe_custom_providers=False)
    assert not [url for url, _ in calls if url.startswith(base)]
    assert loaders["route-a"]() == [label, "org/model.final"]
    label = "new/model-id"
    assert loaders["route-a"]() == [label, "org/model.final"]
    tapped = [(url,h) for url,h in calls if url.startswith(base)]
    assert len(tapped) == 4
    assert all(headers["x-api-key"] == "a" for _, headers in tapped)
    assert tapped[0][0] == tapped[2][0] == base + "/models"
