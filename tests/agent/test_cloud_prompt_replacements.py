"""Profile-local wording stays out of user content and persisted-prompt boundaries."""
from types import SimpleNamespace
from unittest.mock import patch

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
    assert "hermes config set" not in chinese and "skill_manage(" not in chinese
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
