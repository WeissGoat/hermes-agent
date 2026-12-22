import pytest

from providers import get_provider_profile


_PNG_DATA_URL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _vision_tool_messages():
    """Assistant tool_call + tool result carrying a text part and an image part."""
    return [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "vision_analyze", "arguments": "{}"},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "vision_analyze",
            "content": [
                {"type": "text", "text": "a red pixel"},
                {"type": "image_url", "image_url": {"url": _PNG_DATA_URL}},
            ],
        },
    ]


@pytest.mark.parametrize(
    "model",
    [
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
        "gemini-3-pro-preview",
        "gemini-3.1-flash-lite-preview",
        "gemini-4-hydrogen",
        "gemini-helium",
        "google/gemini-helium-xhigh",
        "gemini/gemini-helium-tiered-high",
    ],
)
def test_modern_gemini_embeds_image_in_function_response_parts(model):
    """The tool response carries the matching call ID and the exact image bytes."""
    assert get_provider_profile("custom:cpa-gemini").name == "cpa-gemini"
    from plugins.model_providers.cpa_gemini.native_adapter import build_gemini_request

    request = build_gemini_request(
        messages=_vision_tool_messages(),
        model=model,
        tools=[],
        tool_choice=None,
    )
    # A truncated history can acquire a leading synthetic user turn.
    parts = [part for turn in request["contents"] for part in turn["parts"]]
    (call,) = [part["functionCall"] for part in parts if "functionCall" in part]
    (fr,) = [part["functionResponse"] for part in parts if "functionResponse" in part]
    assert "parts" in fr, "Gemini 3+ must embed image inlineData in functionResponse.parts"
    assert fr["id"] == call["id"] == "call_1"
    assert fr["parts"][0]["inlineData"]["mimeType"] == "image/png"
    assert fr["parts"][0]["inlineData"]["data"] == _PNG_DATA_URL.split(",", 1)[1]
