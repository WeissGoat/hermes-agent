"""Offline checks inside the cloud image. Run from /opt/hermes."""
import json
import sys
sys.path.insert(0, "/opt/hermes")

from providers import get_provider_profile

profile = get_provider_profile("custom:cpa-gemini")
from plugins.model_providers.google.native_adapter import GeminiNativeClient, translate_stream_event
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

from agent import prompt_builder, system_prompt
from types import SimpleNamespace

identity, used_soul = system_prompt._identity_parts(
    SimpleNamespace(load_soul_identity=False, skip_context_files=True), None
)
assert not used_soul and identity[0].startswith("你是一个 agent。")
assert system_prompt.HERMES_AGENT_HELP_GUIDANCE.startswith("你是一个 agent。")
assert "skill_view" not in system_prompt.HERMES_AGENT_HELP_GUIDANCE_NO_SKILLS
assert prompt_builder.build_memory_guidance(False, False) == ""
assert prompt_builder.STEER_MARKER_OPEN in system_prompt.STEER_CHANNEL_NOTE
print("Cloud default identity and tool-aware guidance passed")
