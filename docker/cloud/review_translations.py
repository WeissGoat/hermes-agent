"""Audit the actual cloud-zh render sites offline. Never approve a translation during a build."""
import argparse
from collections import defaultdict
from contextlib import ExitStack
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


def _main_prompts(root, work, settings):
    from agent import prompt_builder as pb, system_prompt as sp
    from gateway.platform_registry import platform_registry

    # Read the shipped Telegram hint without initializing the bot or discovering user plugins.
    tg = runpy.run_path(str(root / "plugins/platforms/telegram/adapter_hint.py"))
    entry = SimpleNamespace(platform_hint=tg["PLATFORM_HINT"], platform_hint_tool_notes=tg["PLATFORM_HINT_TOOL_NOTES"])
    with patch.object(platform_registry, "get", return_value=entry), patch.object(sp, "_telegram_rich_messages_enabled", return_value=True):
        for platform in ("telegram", "cli", "tui", "desktop"):
            sp._default_platform_hint(platform, {"clarify"})
        sp._tui_embedded_pane_clarifier("TUI")

    agent = SimpleNamespace(
        _prompt_replacements=settings, load_soul_identity=False, skip_context_files=True,
        _tool_use_enforcement=True, _execution_guidance=False, _bot_mode_protocol=False,
        valid_tool_names={"session_search", "skill_manage", "skill_view"}, model="gemini", platform="cli",
    )
    with ExitStack() as stack:
        # Stub only external state, preserving the real identity, help, guidance and anchor gates.
        for name, value in (
            ("_skills_prompt", "- hermes-agent: example"), ("_auto_load_parts", []),
            ("_coding_parts", ([], [], [])), ("_alibaba_identity_part", []),
            ("_memory_parts", []), ("_frozen_plugin_prompt_sections", ()),
            ("_timestamp_line", ""), ("platform_hint", ""),
        ):
            stack.enter_context(patch.object(sp, name, return_value=value))
        stack.enter_context(patch.object(pb, "build_environment_hints", return_value="fixture"))
        stack.enter_context(patch("agent.environment_probe.get_environment_probe_line", return_value="Python toolchain: example"))
        with patch.object(sp, "_active_profile_name", return_value="default"):
            sp.build_system_prompt_parts(agent)
        with patch.object(sp, "_active_profile_name", return_value="sample"):
            sp._active_profile_line(agent)
    with patch.object(pb, "get_scratch_dir", return_value=work):
        pb._local_host_hints()
    for probe in ("example", None):
        with patch.object(pb, "_probe_remote_backend", return_value=probe):
            pb._remote_backend_hint("docker")


def _variants_and_children(work):
    from agent import coding_context as cc, prompt_builder as pb
    from agent.subagents.progress import _build_child_system_prompt, child_task_message

    pb._windows_host_hints()
    for notes, profile in ((True, True), (False, True), (True, False)):
        for write in (True, False):
            pb.build_memory_guidance(notes, profile, skill_manage_available=write)
    for single in (False, True):
        with patch("agent.oneshot_footprint.is_single_query_session", return_value=single):
            for tools in ({"skill_view"}, {"web_search", "skill_view", "skill_manage"}):
                pb._render_skills_index({"example": [("sample", "Fixture")]}, frozenset({"example"}), tools, ["duplicate"])
    with patch.object(cc, "_workspace_roots", return_value=(None, work)):
        cc.build_coding_workspace_block(work)
    for model, tools in (("gpt", {"todo_list"}), ("gemini", set())):
        mode = cc.RuntimeMode(cc.CODING_PROFILE, "cli", work, model=model, instructions="sample")
        mode.system_prompt_parts(tools, workspace_block="")
    for limit in (2, 3):
        _build_child_system_prompt(workspace_path=str(work), role="orchestrator", max_spawn_depth=limit)
    child_task_message("goal", "brief")


def collect(root: Path, work: Path) -> dict[str, dict[str, str]]:
    from agent import prompt_replacements as wording

    observed = defaultdict(dict)

    def capture(key, original):
        observed[key][wording.source_digest(original)] = original
        return False

    settings = wording.from_config({"preset": "cloud-zh"})
    (work / "AGENTS.md").write_text("Example project", encoding="utf-8")
    with patch.object(wording, "_approved", capture), wording.scope(settings):
        _main_prompts(root, work, settings)
        _variants_and_children(work)
    return dict(observed)


def differences(observed, reviewed, translated):
    """A missing probe is as important as a deleted rule. Both need review."""
    for key in sorted(observed.keys() | reviewed.keys() | translated):
        if key not in observed:
            yield key, "removed or no longer exercised"
        elif key not in translated or key not in reviewed:
            yield key, "new or untranslated"
        elif set(observed[key]) != set(reviewed[key]):
            yield key, "changed" if set(observed[key]) - set(reviewed[key]) else "variant removed"


def report(observed, reviewed, translated, *, show=None):
    pending = dict(differences(observed, reviewed, translated))
    print(f"cloud-zh review: {len(observed)} slots, {sum(map(len, observed.values()))} English variants, {len(pending)} pending")
    for key, status in pending.items():
        print(f"  {key}: {status}")
    if show and show not in observed:
        raise SystemExit(f"Unknown or removed prompt: {show}")
    for key in sorted(observed):
        if key in pending or key == show:
            for digest, text in sorted(observed[key].items()):
                print(f"  {key} {digest}")
                if key == show:
                    print(text)
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", metavar="KEY", help="show English fixture source and fingerprints for one slot")
    parser.add_argument("--strict", action="store_true", help="fail on any pending review")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        os.environ["HERMES_HOME"] = str(work / "profile")
        from agent import prompt_replacements as wording
        observed = collect(root, work)
        pending = report(observed, wording.REVIEWED, wording.WORDING.keys() | wording._STRUCTURAL_KEYS, show=args.show)
        if args.strict and pending:
            raise SystemExit("Review changed prompt translations before release.")


if __name__ == "__main__":
    main()
