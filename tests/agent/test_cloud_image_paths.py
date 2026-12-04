"""Cloud path mode defers attachment inspection until an explicit tool call."""
import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.image_routing import decide_image_input_mode, image_path_message
from agent.vision_message_prep import VisionMessagePrepMixin
from gateway.run_inbound import GatewayInboundMixin
from hermes_cli.cli_chat_turn_mixin import CLIChatTurnMixin
from hermes_cli.cli_single_query import _route_single_query_images
from tools.vision_tools import _build_native_vision_tool_result, _native_tool_result_images


def _config(route, api_mode, vision=True):
    return {
        "agent": {"image_input_mode": "path"},
        "auxiliary": {"vision": {"provider": "cpa-gemini", "model": "aux"}},
        "providers": {route: {"api_mode": api_mode, "models": {"selected": {"supports_vision": vision}}}},
    }


def test_path_submits_only_references_on_gateway_and_cli(monkeypatch, tmp_path):
    pic = tmp_path / "first image.png"
    pic.touch()
    cfg = _config("cpa-gemini", "chat_completions")
    monkeypatch.setattr("hermes_cli.config.load_config", lambda: cfg)
    mode = decide_image_input_mode("cpa-gemini", "selected", cfg)
    gateway = SimpleNamespace(_decide_image_input_mode=lambda **kw: mode)
    cli = SimpleNamespace(model="selected", provider="cpa-gemini", requested_provider="")
    expected = image_path_message("caption", [pic])
    assert mode == "path"
    assert "caption" in expected and str(pic) in expected and "vision_analyze" in expected
    assert asyncio.run(GatewayInboundMixin._enrich_inbound_images(gateway, None, "s", "caption", [str(pic)])) == expected
    assert CLIChatTurnMixin._chat_route_images(cli, "caption", [pic]) == expected
    assert _route_single_query_images(cli, "caption", "caption", [pic], []) == expected


@pytest.mark.parametrize("route,api_mode,vision,expected", [
    ("cpa-gemini", "chat_completions", True, True),
    ("cpa-anthropic", "anthropic_messages", True, True),
    ("cpa-anthropic", "anthropic_messages", False, False),
    ("cpa-chat", "chat_completions", True, False),
    ("cpa", "codex_responses", True, False),
])
def test_explicit_inspection_respects_model_and_protocol(route, api_mode, vision, expected):
    assert _native_tool_result_images(route, "selected", _config(route, api_mode, vision)) is expected


def test_child_inline_image_is_referenced_by_path(tmp_path, monkeypatch):
    from tools.delegate_tool import _build_child_goal_message
    monkeypatch.setattr("gateway.platforms.base.get_image_cache_dir", lambda: tmp_path)
    monkeypatch.setattr("agent.image_routing.decide_image_input_mode", lambda *a, **kw: "path")
    data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABh6FO1AAAAABJRU5ErkJggg==")
    url = "data:image/png;base64," + base64.b64encode(data).decode()
    message = _build_child_goal_message("identify", [url], SimpleNamespace(model="selected", provider="cpa-gemini"))
    files = list(tmp_path.glob("*.png"))
    assert len(files) == 1 and files[0].read_bytes() == data
    assert str(files[0]) in message and "base64" not in message


def test_stripped_native_result_never_claims_pixels_were_delivered():
    agent = VisionMessagePrepMixin()
    agent.provider, agent.model = "custom", "selected"
    agent._model_supports_vision = Mock(return_value=True)
    agent._provider_supports_vision_tool_messages = Mock(return_value=False)
    result = _build_native_vision_tool_result("img.png", "", "data:image/png;base64,AA==", 1)
    text = agent._tool_result_content_for_active_model("vision_analyze", result)
    assert "No pixels" in text and "attached natively" not in text
