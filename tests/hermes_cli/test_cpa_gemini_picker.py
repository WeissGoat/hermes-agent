"""Fold only interchangeable CPA Gemini effort choices, keeping the source catalog intact."""

import pytest

from hermes_cli.models_validate import drop_unofferable_model_ids, offered_model_ids


@pytest.mark.parametrize("provider", ["cpa-gemini", "custom:cpa-gemini", "cpa-chat", "cpa-anthropic", "cpa"])
def test_cpa_picker_uses_returned_family_id_only(provider):
    ids = ["gemini-helium-high", "gemini-4-hydrogen", "gemini-helium", "gemini-helium-tiered-xhigh",
           "gemini-helium-xhigh", "gemini-4-hydrogen-low", "gemini-4-hydrogen-sonar", "gemini-helium-medium",
           "gemini-other-high", "other", "other-low"]
    original = ids.copy()
    row = {"slug": provider, "models": ids, "total_models": len(ids)}
    drop_unofferable_model_ids([row])
    assert row["models"] == ["gemini-4-hydrogen", "gemini-helium", "gemini-helium-tiered-xhigh",
                             "gemini-4-hydrogen-sonar", "gemini-other-high", "other", "other-low"]
    assert row["total_models"] == len(row["models"])
    assert ids == original
    assert offered_model_ids(ids, "other-provider") == ids
    assert offered_model_ids(["gemini-helium-xhigh"], provider) == ["gemini-helium-xhigh"]


def test_native_catalog_round_trip_for_bare_and_manual_ids(monkeypatch):
    from hermes_cli import models
    from hermes_cli.models_validate import validate_requested_model

    base = "http://127.0.0.1:39021/v1beta"

    def catalog(url, **kwargs):
        if url == base + "/models":
            return {"models": [{"name": "models/gemini-helium"}], "nextPageToken": "a+b"}
        assert url == base + "/models?pageToken=a%2Bb"
        return {"models": [{"name": "models/gemini-helium-xhigh", "displayName": "Extra"}]}

    monkeypatch.setattr(models, "_get_json", catalog)
    ids = models.fetch_api_models("test-only", base)
    assert ids == ["gemini-helium", "gemini-helium-xhigh"]
    assert offered_model_ids(ids, "cpa-gemini", base) == ["gemini-helium"]
    for provider in ("cpa-gemini", "custom:cpa-gemini"):
        for model in ids:
            status = validate_requested_model(model, provider, api_key="test-only", base_url=base)
            assert status["accepted"] and status["recognized"] and status["persist"]
