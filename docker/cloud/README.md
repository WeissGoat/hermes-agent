# Cloud image

Build from the repository root with `docker build -f docker/cloud/Dockerfile -t hermes-cloud:v1.0.8-candidate .`. The build runs the offline Gemini stream regression. When merging a stable tag, update the base tag and manifest digest together. The fork ships optional per-profile Chinese prompt wording, a named CPA generateContent provider and a Python 3.11 tool environment. Use `python3.11 -m pip` for tools.

## Upgrading from v0.23.5

Keep a consistent backup of each profile before first boot. Opening a v33 session database in v1.0.8 migrates it to v35. Rehearse the upgrade with copies of both profiles and keep Telegram polling, cron, and external services offline. For rollback, restore each backup together with the previous image.

The bundled `cpa-gemini` relay has its own native Gemini transport. Its [source and revision](../../plugins/model-providers/cpa-gemini/README.md) track the upstream Google plugin separately. For future upgrades, review both revisions and rerun the stream, media and model picker tests.

## Runtime

Use `gateway run --no-supervise` with `HERMES_RUN_AS_ROOT=1` and `HERMES_GATEWAY_NO_SUPERVISE=1` for a foreground root gateway. Profile supervisors and the Dashboard continue to run as the upstream service user. In this mode a root caller of the Docker CLI shim keeps the gateway UID by default. An explicit `HERMES_DOCKER_EXEC_AS_ROOT=0` still drops privileges. Supply provider URLs and key references through the mounted profile. No credentials belong in this repository.

In root mode a non-root Dashboard defaults to `dashboard.sessions: legacy`. Web chats stay in the Dashboard process. The root gateway still serves Telegram and owns its private socket. An explicit `gateway` setting requires matching service UIDs. This switch is independent of context compression.

In root mode the foreground gateway and administrative CLI use `/root/.local/state/hermes/gateway-locks` by default. The Dashboard keeps its own locks in `/opt/data/.dashboard/gateway-locks`. Both use the same profile and workspace. An explicit `HERMES_GATEWAY_LOCK_DIR` or absolute `XDG_STATE_HOME` takes precedence. Keep custom lock locations separate for different OS users.

The optional private service image adds the existing batch web app and tunnel startup definitions. To build it, pass the private directory containing just those two s6 service directories as the Docker build context, with `-f docker/cloud/Dockerfile.services`. Its services require the existing deployment mounts at runtime. Use the core cloud image for isolated root and relay smoke tests.

For an upgrade rehearsal use a separate data directory, a temporary writable project mount and a private API gateway. Validate UID and file operations through a gateway turn. For the Gemini regression check six read_file calls in one assistant turn and compare all six returned file contents. Verify a tool round trip on Anthropic too. Exercise a consistent database copy before any production cutover.

## 容器内 root 模式

仅在以 root 启动并显式设置 `HERMES_RUN_AS_ROOT=1` 时启用。启动阶段将数据卷顶层设为 `root:hermes 0750`，保留官方的控制套接字、属主和对端 UID 校验。不要用 `HERMES_HOME_MODE` 覆盖这一权限。只为服务所需的路径设置权限，不递归修改工作区或业务挂载。若受管文件指向其他挂载、非预期链接或硬链接，启动会报错并停止。

凭证池在选取账号时可能写入 `auth.json`。保存凭证时保留启动脚本已准备好的主目录和受管 Profile 目录的 `0750` 权限，凭证文件仍为 `0600`。验证时应在写入凭证后用 Dashboard 查询会话列表，仅检查首页无法发现目录访问错误。

启动脚本为首次写入的凭证文件准备 Dashboard 属主，保留已有凭证和首次启动时的环境变量导入流程。它还会在服务启动前清理上个容器遗留的 `gateway.pid`、`processes.json`，因此只应在容器初始化阶段运行。

## 共享工作区的 Python 环境

在宿主机与容器共用项目目录时，将 `UV_PROJECT_ENVIRONMENT=.venv-hermes` 放在 Hermes 服务的 Compose 环境变量中，参见 [compose.candidate.yaml](compose.candidate.yaml)。相对路径由 uv 按各项目根目录解析。容器内的 `uv run` 和 `uv sync` 使用各项目的 `.venv-hermes`，宿主机继续使用 `.venv`。显式指定解释器的脚本也要选用对应环境。更新后重建容器，分别在两侧的项目目录执行 `uv run --no-sync python -c "import sys; print(sys.executable)"`，确认两侧解释器路径不同。初次创建环境时使用项目的锁文件。

## Dashboard 与数据卷

首次使用前先停掉同一数据卷的写入进程并备份完整目录，包含隐藏文件、链接和权限信息。启动脚本把 `config.yaml`、`.env`、`spawn-ledger.json` 移到数据卷内的 `.dashboard/` 私有目录，并在原路径建立相对软链接。这样 Dashboard 可以原子保存，数据卷顶层仍只允许 root 写入。Compose 预设会在目录准备好之后写入。配置和凭证能影响 root 网关执行的内容，请将 Dashboard 访问权限限定给可信管理员。

每次容器启动时，脚本也为 `profiles/` 下使用主网关的有效账号准备配置、凭证、备份目录和会话库。新建账号在下一次容器启动时生效。独立网关、已删除账号、临时空目录、链接目录和单独挂载的 Profile 不参与迁移。脚本保留各账号自己的配置和凭证，Dashboard 服务用户因此能访问这些账号的私有数据。只在账号同属可信管理员时使用此模式。

`state.db` 和 `shared-state.db` 保留原路径。启动时按需创建缺失的数据库和 WAL 辅助文件，保留已有文件内容。配置快照目录继承 `hermes` 组，旧版 root 写入的标准 `config.yaml.good.<时间>` 快照允许该组读取。需要回滚时，停止新容器，恢复升级前的数据卷备份，再用原镜像启动。恢复备份前单独保存切换后的新增数据。

在 Linux Docker 主机上用 root 执行 `python3 docker/cloud/check_root_restart.py <镜像名>`。测试使用独立的临时目录、关闭外网的容器和回环模拟模型。首次启动和两次重启都会检查真实 CLI、Dashboard 静态资源与接口、配置与凭证写入、历史会话以及读写和只读挂载的属主与权限。测试不启用私有批处理网页和隧道。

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

`cloud-zh` 以镜像所固定的官方版本为翻译来源。身份介绍沿用中性称呼，各项操作要求、工具名、文档地址、注入位置与触发条件跟随该版本。比如 v1.0.8 的记忆说明优先把任务专属知识存进技能，两个记忆目标共用容量和写入原则。只有直接提供 `session_search` 的会话才有专门的历史搜索说明。旧候选额外添加的 `history.deferred` 已撤销。旧自定义模板中的 `{self_help}` 和 `{profile_note}` 仍可读取，现展开为空。

### 合并上游后检查中文提示词

启用 `cloud-zh` 时，只有当前英文原文命中该段已审核的 SHA-256 指纹，才会应用预设译文。原文有变化或出现未审核的键时，该段使用当前英文，日志按键限频提示。其他已审核的段落照常使用中文。原文为空或已删除时不会补回旧内容。路径、工作区、探测结果、委派上下文等动态值在核对模板后才填入。显式 `overrides` 仍优先，维护者自定义的文字需要自行复核。

GitHub Actions 的 Cloud image smoke 和手工构建都会在日志打印 `cloud-zh` 报告，镜像内保留一份 `/opt/hermes/docker/cloud/prompt-review.txt`。报告包括三部分。

- `merged sources` 和 `pinned image` 分别对比合并后的源码和 Dockerfile 固定的官方基础镜像。按文件、常量或函数列出新增、删除和变化。扫描范围见 [prompt_inventory.py](prompt_inventory.py) 的 `MODULES` 和 `SKIP`。对尚未接入翻译的新增文案，这是提醒人工检查的线索，可能包含无关代码中的文字。全新的提示词来源需要加入扫描范围。
- `slots` 使用临时配置实际调用构建后镜像的渲染逻辑，按配置键列出变化、未翻译、消失或未覆盖的段落。记忆、技能和编程提示有多种工具组合。每种原文分别审核。动态输入使用固定样例。
- 原有 CI 另用未覆盖的官方镜像检查身份与帮助、记忆、历史搜索及技能四组英文输出。这四组有变化时该检查仍会失败，提醒维护者复核 [check_prompt_sources.py](check_prompt_sources.py)。

在具备 Hermes 依赖的仓库根目录可以运行以下命令。`--official` 指向同一版本的纯官方源码目录。省略它只检查本地合并结果。`--strict` 在有待复核项时返回非零。

```sh
python docker/cloud/prompt_inventory.py --official /path/to/upstream --strict
python docker/cloud/review_translations.py --strict
python docker/cloud/review_translations.py --show task.parallel
```

升级时同时合并官方代码并更新基础镜像版本及摘要。单改镜像标签会让 fork 的 COPY 继续覆盖部分上游模块。对照 `--show` 的原文修订译文后，只更新 [cloud_prompt_zh.py](../../agent/cloud_prompt_zh.py) 中该键的 `REVIEWED` 指纹，删除已失效的版本。新增段落按需接入渲染入口并补充样例。确认源码差异后，用 `python docker/cloud/prompt_inventory.py --official /path/to/upstream --candidate` 输出候选清单，逐项核对再更新 `prompt_sources.json`。构建和运行不会自动批准新文案。

全部中文模板与占位符见 [agent/cloud_prompt_zh.py](../../agent/cloud_prompt_zh.py)。更换上游版本时，可对照同一请求在官方镜像、无配置候选和已启用预设候选中的出站系统段。

候选 Compose 启动时会检查挂载的当前 profile。若缺少 `agent.prompt_replacements`，它会在原配置中补入 `preset: cloud-zh`。已有的设置会保留，包括显式关闭替换的 `prompt_replacements: {}`。直接运行镜像仍按 profile 自身的配置取值。
