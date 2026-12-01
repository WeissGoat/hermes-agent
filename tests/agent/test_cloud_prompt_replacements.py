"""Profile-local wording stays out of user content and persisted-prompt boundaries."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent import prompt_builder as pb, prompt_replacements as wording, system_prompt as sp
from agent.coding_context import WORKSPACE_BLOCK_HEADER
from agent.surface_switch import runtime_host_value, split_runtime_boundary
from tools.delegate_tool_progress import _build_child_system_prompt, child_task_message


def test_opt_in_overrides_and_custom_soul():
    stock = wording.ORIGINAL
    preset = wording.from_config({"preset": "cloud-zh", "overrides": {"task.parallel": None}})
    custom = wording.from_config({"overrides": {"task.completion": "Finish this.", "delegate.workspace": "{wrong}"}})
    stub = SimpleNamespace(load_soul_identity=True, skip_context_files=False)
    with wording.scope(preset):
        assert wording.render("task.parallel", "parallel") == "parallel"
        assert wording.render("task.completion", "complete").startswith("# 完成任务")
        with patch.object(pb, "load_soul_md", return_value=pb.DEFAULT_AGENT_IDENTITY):
            assert sp._identity_parts(stub, None)[0][0].startswith("你是一个 agent。")
        with patch.object(pb, "load_soul_md", return_value="Hermes / custom {path}"):
            assert sp._identity_parts(stub, None) == (["Hermes / custom {path}"], True)
        with wording.scope(custom):
            assert wording.render("task.completion", "complete") == "Finish this."
            assert wording.render("delegate.workspace", "original", path="/tmp") == "original"
    assert wording.current() == stock
    assert wording.render("task.completion", "complete") == "complete"


def test_shared_skill_cache_is_scoped_to_wording(tmp_path):
    skills = tmp_path / "skills"
    one = skills / "sentinel"
    one.mkdir(parents=True)
    (one / "SKILL.md").write_text("---\nname: sentinel\ndescription: Hermes {path} fixture\n---\nBody\n")
    def index():
        return pb.build_skills_system_prompt(available_tools={"skill_view"}, skills_dir_override=skills)
    original = index()
    with wording.scope(wording.from_config({"preset": "cloud-zh"})):
        chinese = index()
    assert original.startswith("## Skills\n") and chinese.startswith("## 技能\n")
    assert "- sentinel: Hermes {path} fixture" in original and "- sentinel: Hermes {path} fixture" in chinese
    # v0.23.5 includes repair advice even in this read-only skills index.
    assert "skill_manage(action='patch')" in original and "skill_manage(action='patch')" in chinese
    assert "hermes config set" not in chinese
    assert index() == original


def test_can_recover_both_persisted_anchors_outside_their_scope(tmp_path):
    for config in ({}, {"preset": "cloud-zh"}):
        with wording.scope(wording.from_config(config)):
            head, end = wording.runtime_boundary(pb.RUNTIME_ENVIRONMENT_HEADING, pb.RUNTIME_ENVIRONMENT_END)
            workspace = f"{wording.workspace_heading(WORKSPACE_BLOCK_HEADER)}\n- Root: {tmp_path}"
        prompt = f"id\n\n{workspace}\n\n{head}\n\nUser home directory: /home\nCurrent working directory: /work\n\n{end}"
        assert split_runtime_boundary(prompt)[0] == f"id\n\n{workspace}"
        assert runtime_host_value(prompt, "Current working directory") == "/work"
        assert sp._persisted_workspace_block(prompt, str(tmp_path)) == workspace


def test_child_roles_preserve_project_and_first_user_turn(tmp_path):
    content = "Hermes / Nous / {context} / {path}"
    (tmp_path / "AGENTS.md").write_text(content)
    with wording.scope(wording.from_config({"preset": "cloud-zh"})):
        leaf = _build_child_system_prompt(workspace_path=str(tmp_path))
        orchestrator = _build_child_system_prompt(role="orchestrator", child_depth=1, max_spawn_depth=2)
        assert str(tmp_path) in leaf and content in leaf and "## 委派子任务" not in leaf
        assert "## 委派子任务" in orchestrator and "下一层将达到深度上限" in orchestrator
        assert child_task_message("goal {path}", content) == f"上下文：\n{content}\n\n任务：\ngoal {{path}}"
        assert child_task_message("goal {context}", None) == "goal {context}"


@pytest.mark.parametrize("notes,profile", [(False, False), (False, True), (True, False), (True, True)])
@pytest.mark.parametrize("can_write_skills", [False, True])
def test_v0235_memory_targets_share_the_official_policy(notes, profile, can_write_skills):
    def guidance():
        return pb.build_memory_guidance(notes, profile, skill_manage_available=can_write_skills)
    english = guidance()
    with wording.scope(wording.from_config({"preset": "cloud-zh"})):
        chinese = guidance()
    if not (notes or profile):
        assert english == chinese == ""
        return
    assert ("target='user'" in english) == ("target='user'" in chinese) == (not notes)
    assert ("skill_manage" in english) == ("skill_manage" in chinese) == can_write_skills
    assert "EVERY session" in english and "每个会话中都适用" in chinese
    assert "replace or consolidate stale entries" in english and "替换或合并过时条目" in chinese
    assert "procedures and workflows belong in skills" in english and "流程和工作方法应保存在技能" in chinese
    if not can_write_skills:
        assert "even when skill writing is unavailable" in english and "即使当前无法写入技能" in chinese


@pytest.mark.parametrize("names", [{"session_search"}, {"tool_search", "tool_call"}, set()])
def test_v0235_history_guidance_uses_the_same_tool_gate(names):
    agent = SimpleNamespace(valid_tool_names=names, _kanban_worker_guidance="")
    with patch("agent.tool_executor._tool_search_scoped_names", side_effect=AssertionError("unexpected catalog lookup")):
        original = sp._tool_guidance_block(agent)
        with wording.scope(wording.from_config({"preset": "cloud-zh"})):
            localized = sp._tool_guidance_block(agent)
    if "session_search" in names:
        assert "session_search" in original and "session_search" in localized
    else:
        assert original is None and localized is None


def test_existing_override_fields_and_absent_originals():
    config = {"preset": "cloud-zh", "overrides": {
        "memory.notes": "notes {skill_route}{profile_note}",
        "memory.profile_only": "my profile",
        "skills.interactive": "skills {basic_tools} {self_help}{manage}",
    }}
    with wording.scope(wording.from_config(config)):
        assert pb.build_memory_guidance(True, False).startswith("notes ")
        assert pb.build_memory_guidance(False, True) == "my profile"
        assert pb._render_skills_index({"tools": [("example", "")]}, None, {"skill_view"}).startswith("skills terminal ")
        assert wording.render("memory.profile_only", "") == ""
