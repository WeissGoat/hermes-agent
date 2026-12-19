# Cloud image

Build from the repository root with `docker build -f docker/cloud/Dockerfile -t hermes-cloud:v0.23.5-candidate .`. The build runs the offline Gemini stream regression. When merging a stable tag, update the base tag and manifest digest together. The fork ships optional per-profile Chinese prompt wording, a named CPA generateContent provider and a Python 3.11 tool environment. Use `python3.11 -m pip` for tools.

Use `gateway run --no-supervise` with `HERMES_RUN_AS_ROOT=1` and `HERMES_GATEWAY_NO_SUPERVISE=1` for a foreground root gateway. Profile supervisors continue to run as the upstream service user. Docker exec uses the upstream CLI shim; use `HERMES_DOCKER_EXEC_AS_ROOT=1` for an administrative CLI command. Supply provider URLs and key references through the mounted profile. No credentials belong in this repository.

In root mode the foreground gateway and administrative CLI use `/root/.local/state/hermes/gateway-locks` by default. The Dashboard keeps its own locks under `/opt/data`. Both still use the same profile and workspace. An explicit `HERMES_GATEWAY_LOCK_DIR` or absolute `XDG_STATE_HOME` takes precedence. Keep custom lock locations separate for different OS users.

The optional private service image adds the existing batch web app and tunnel startup definitions. To build it, pass the private directory containing just those two s6 service directories as the Docker build context, with `-f docker/cloud/Dockerfile.services`. Its services require the existing deployment mounts at runtime. Use the core cloud image for isolated root and relay smoke tests.

For an upgrade rehearsal use a separate data directory, a temporary writable project mount and a private API gateway. Validate UID and file operations through a gateway turn. For the Gemini regression check six read_file calls in one assistant turn and compare all six returned file contents. Verify a tool round trip on Anthropic too. Exercise a consistent database copy before any production cutover.

## 旧云端工作区

显式配置 `agent.image_input_mode: path` 后，网关或 CLI 只发送图片引用。模型调用 `vision_analyze` 时按当前会话模型与协议选择原生工具图片或辅助描述。无此配置时沿用上游默认策略。

候选提供旧项目使用的 CPython 3.11.15 安装路径，以及独立的 `python3.11` 工具环境。已有项目的虚拟环境继续使用其自身的包。云端技能的额外依赖在 Hermes 主解释器的锁定包之后加载。私有服务镜像另外安装批处理 Web 应用所需的 ASGI 依赖。

复用部署参数时，将此目录的 `compose.candidate.yaml` 作为第二个 Compose 文件。用 `docker compose -f <生产-compose> -f <候选覆盖文件> config` 核对合并结果。该文件选用服务镜像、清除旧构建配置，并保留项目 uv 包装器及官方 Hermes CLI 入口的优先级。

## 配置候选镜像的提示词

在该 profile 的 `config.yaml` 里配置 `agent.prompt_replacements`。省略整项或使用 `{}`，新会话使用当前版本 Hermes 的官方文案。要启用云端中文预设：

```yaml
agent:
  prompt_replacements:
    preset: cloud-zh
```

`overrides` 可单独使用，也可以覆盖预设。字符串是该段的完整新文案，`null` 表示该段使用官方原文。例如启用中文预设，保留官方 Desktop 预览说明，并自定义任务完成要求：

```yaml
agent:
  prompt_replacements:
    preset: cloud-zh
    overrides:
      desktop.hint: null
      task.completion: |-
        完成用户要求的工作，运行相关验证，再报告结果。
```

如果只需要改一个段落，删去上例的 `preset` 和 `desktop.hint`，只留 `overrides.task.completion`。含有 `{path}`、`{context}` 等字段的模板必须保留同一组占位符。程序按字段插入真实值一次。未知键或无效模板会记录警告。`runtime.boundary` 和 `coding.workspace_heading` 用于读回保存的会话，只接受预设或 `null`，两种历史格式均可识别。

| 用途 | 配置键 |
| --- | --- |
| 内置身份与帮助 | `identity.default`、`help.with_skill`、`help.docs_only` |
| 完成任务、实际用工具、并行、Gemini/Gemma 工作方法 | `task.completion`、`task.tools`、`task.parallel`、`task.gemini` |
| 记忆与历史搜索 | `memory.notes`、`memory.profile_only`、`history.direct` |
| 技能的写入、索引、精简与单次查询 | `skills.maintenance`、`skills.interactive`、`skills.after_index`、`skills.compact`、`skills.duplicate`、`skills.oneshot` |
| 中途用户更新 | `steering.update` |
| 终端与桌面 | `cli.hint`、`tui.hint`、`tui.embedded`、`desktop.hint` |
| Telegram 媒体、按钮与富文本 | `telegram.hint`、`telegram.clarify`、`telegram.rich` |
| 项目说明与编程场景 | `project.intro`、`coding.brief`、`coding.edit_patch`、`coding.edit_replace`、`coding.operator`、`coding.workspace_heading` |
| 运行环境与配置档 | `runtime.boundary`、`runtime.profile_default`、`runtime.profile_named`、`runtime.remote_probed`、`runtime.remote_unprobed`、`runtime.scratch`、`runtime.toolchain` |
| 子 Agent 的角色、项目说明、交付及深度 | `delegate.role`、`delegate.workspace`、`delegate.context`、`delegate.completion`、`delegate.orchestrator`、`delegate.depth`、`delegate.leaves`、`delegate.nesting`、`delegate.brief` |

新会话按当前 profile 取值，委派到另一 profile 时取该子 profile 的配置。恢复旧会话会复用已保存的提示词。自写 `SOUL.md` 优先，只有回退身份及内容等于官方默认模板的 `SOUL.md` 可使用 `identity.default`。项目文件、技能条目、用户消息、工具定义和探测到的值按原文传递。`delegate.brief` 只控制首条用户消息中包住父任务上下文的标签。`platform_hints.<平台>.replace/append` 在平台预设之后生效。

`cloud-zh` 以镜像所固定的官方版本为翻译来源。身份介绍沿用中性称呼，各项操作要求、工具名、文档地址、注入位置与触发条件跟随该版本。比如 v0.23.5 的记忆说明优先把任务专属知识存进技能，两个记忆目标共用容量和写入原则。只有直接提供 `session_search` 的会话才有专门的历史搜索说明。旧候选额外添加的 `history.deferred` 已撤销。旧自定义模板中的 `{self_help}` 和 `{profile_note}` 仍可读取，现展开为空。

云端镜像 CI 会直接读取固定的官方基础镜像，核对身份与帮助、记忆、历史搜索及技能的英文输出。上游这些段落变化时，检查会列出需要重新对照的组名。该检查只在构建验证时运行。

全部中文模板与占位符见 [agent/cloud_prompt_zh.py](../../agent/cloud_prompt_zh.py)。更换上游版本时，可对照同一请求在官方镜像、无配置候选和已启用预设候选中的出站系统段。

候选 Compose 启动时会检查挂载的当前 profile。若缺少 `agent.prompt_replacements`，它会在原配置中补入 `preset: cloud-zh`。已有的设置会保留，包括显式关闭替换的 `prompt_replacements: {}`。直接运行镜像仍按 profile 自身的配置取值。
