"""Offline checks inside the cloud image. Run from /opt/hermes."""
import json
import sys
sys.path.insert(0, "/opt/hermes")

from providers import get_provider_profile

profile = get_provider_profile("custom:cpa-gemini")
from plugins.model_providers.cpa_gemini.native_adapter import GeminiNativeClient, build_gemini_request, translate_stream_event
assert profile.name == "cpa-gemini"
with profile.create_client(base_url="http://localhost/v1beta", api_key="test") as client:
    assert isinstance(client, GeminiNativeClient)

slots = {}
calls = []
for i in range(6):
    fc = {"id": f"call-{i}", "name": "read_file", "args": {"path": f"/work/{i}"}}
    event = {"candidates": [{"content": {"parts": [{"functionCall": fc}]}}]}
    for chunk in translate_stream_event(event, "gemini-4-neon-xhigh", slots):
        calls.extend(chunk.choices[0].delta.tool_calls or [])
assert [call.index for call in calls] == list(range(6))
assert [json.loads(call.function.arguments)["path"] for call in calls] == [f"/work/{i}" for i in range(6)]
print("Named relay profile and six independent stream slots passed")

# A fast-path success message alone says nothing about pixels on the wire.
png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
for model in ("gemini-helium", "gemini-helium-xhigh", "gemini-4-hydrogen"):
    payload = build_gemini_request(model=model, messages=[
        {"role": "assistant", "tool_calls": [
            {"id": "view", "type": "function", "function": {"name": "vision_analyze", "arguments": "{}"}}]},
        {"role": "tool", "name": "vision_analyze", "tool_call_id": "view", "content": [
            {"type": "text", "text": "Image loaded"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png}}]},
    ])
    response = payload["contents"][-1]["parts"][0]["functionResponse"]
    assert response["id"] == "view" and response["parts"][0]["inlineData"]["data"] == png, model
print("Helium and Hydrogen native tool image replay passed")

from agent import prompt_builder, prompt_replacements as wording, system_prompt
from agent.surface_switch import split_runtime_boundary
from types import SimpleNamespace

stub = SimpleNamespace(load_soul_identity=False, skip_context_files=True)
source = prompt_builder.DEFAULT_AGENT_IDENTITY
localized = (wording.WORDING["identity.default"] if wording._approved("identity.default", source) else source)
for config, expected in (({}, source), ({"preset": "cloud-zh"}, localized), ({}, source)):
    with wording.scope(wording.from_config(config)):
        identity, used_soul = system_prompt._identity_parts(stub, None)
        assert not used_soul and identity[0] == expected
        assert prompt_builder.build_memory_guidance(False, False) == ""
        heading, end = wording.runtime_boundary(prompt_builder.RUNTIME_ENVIRONMENT_HEADING, prompt_builder.RUNTIME_ENVIRONMENT_END)
        assert split_runtime_boundary(f"id\n\n{heading}\n\nhost\n\n{end}")[0] == "id"
original = prompt_builder.build_memory_guidance(False, True, skill_manage_available=False)
with wording.scope(wording.from_config({"preset": "cloud-zh"})):
    read_only = prompt_builder.build_memory_guidance(False, True, skill_manage_available=False)
    if wording._approved("memory.profile_only", original):
        assert "target='user'" in read_only and "即使当前无法写入技能" in read_only
        assert "替换或合并过时条目" in read_only
    else:
        assert read_only == original
    changed = system_prompt.PARALLEL_TOOL_CALL_GUIDANCE + "\nNew upstream rule."
    assert wording.render("task.parallel", changed) == changed
    bridge = SimpleNamespace(valid_tool_names={"tool_search", "tool_call"}, _kanban_worker_guidance="")
    assert system_prompt._tool_guidance_block(bridge) is None
    assert wording.render("task.completion", "") == ""
print("Stock and localized wording, memory and history gates, and persisted runtime delimiters passed")

# Exercise the built-in engine through the same settings and factory as a real agent.
# A partial Dockerfile overlay used to accept the key but silently use the stock budget.
from agent.agent_init import _parse_compression_config
from agent.context_compressor import ContextCompressor
from agent.context_engine.host import build_stock_compressor
from hermes_cli.config_defaults import DEFAULT_CONFIG

assert DEFAULT_CONFIG["compression"]["summary_tokens_ceiling"] == 10_000
for mode, settings, expected in (
    ("legacy", {}, 10_000),
    ("lean", {"summary_tokens_ceiling": 12_000}, 12_000),
):
    owner = SimpleNamespace(model="large", provider="custom", quiet_mode=True, base_url="", api_mode="")
    cs = _parse_compression_config(owner, {"compression": {"tail_mode": mode, **settings}})
    cc = build_stock_compressor(owner, cs, None, 1_000_000, max_tokens=lambda _: None,
                                compressor_cls=ContextCompressor)
    assert cc.tail_mode == mode and cc.max_summary_tokens == expected, mode
    cc.update_model("small", context_length=100_000)
    assert cc.max_summary_tokens == 5_000
print("Default and per-profile summary targets passed")
