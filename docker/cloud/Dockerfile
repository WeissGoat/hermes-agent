FROM nousresearch/hermes-agent:v1.0.8@sha256:9e2becbb852d515be0261ae813bffbfc5bd0389446e90e7518f93b4d58be90a0
COPY --chmod=0755 docker/main-wrapper.sh /opt/hermes/docker/main-wrapper.sh
COPY plugins/model-providers/cpa-gemini/ /opt/hermes/plugins/model-providers/cpa-gemini/
COPY --chmod=0644 hermes_cli/web_server_session_relay.py hermes_cli/runtime_provider_custom.py /opt/hermes/hermes_cli/
COPY --chmod=0644 gateway/outbound/send.py /opt/hermes/gateway/outbound/
COPY --chmod=0644 pm/publication.py pm/filesystem.py /opt/hermes/pm/
COPY --chmod=0644 providers/plugin_reload.py /opt/hermes/providers/
COPY --chmod=0644 agent/status_output.py /opt/hermes/agent/
RUN apt-get update && apt-get install -y --no-install-recommends 7zip gh git-lfs jq poppler-utils rsync unzip zip libmagic1 xvfb xauth fonts-wqy-zenhei fonts-noto-color-emoji fonts-liberation libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 && rm -rf /var/lib/apt/lists/*
COPY docker/cloud/requirements-skills.txt /opt/hermes/docker/cloud/
RUN set -eu; ln -s /opt/hermes/tools/uv-*-linux-x64/uv /usr/local/bin/uv; \
    uv python install 3.11.15 --install-dir /opt/hermes/python && \
    python311="$(find /opt/hermes/python -name python3.11 -type f | head -1)" && \
    uv venv --python "$python311" /opt/cloud-tools && \
    uv pip install --no-cache --python /opt/cloud-tools/bin/python pip -r /opt/hermes/docker/cloud/requirements-skills.txt && \
    ln -s "$python311" /usr/bin/python3.11
# Older skills also invoke the Hermes interpreter by absolute path. Append their
# libraries after the pinned app packages, so the Hermes SDK stack stays first.
RUN set -eu; py=/opt/hermes/.venv/bin/python; \
    uv pip install --no-cache --python "$py" --target /opt/cloud-skill-libs -r /opt/hermes/docker/cloud/requirements-skills.txt && \
    purelib="$("$py" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" && \
    echo /opt/cloud-skill-libs > "$purelib/cloud-skills.pth"
ENV UV_CACHE_DIR=/opt/data/cache/uv UV_PYTHON_INSTALL_DIR=/opt/data/cache/uv-python UV_LINK_MODE=copy
# Check both inputs BEFORE replacing upstream modules. Keep a readable report even in manual builds.
RUN --network=none --mount=type=bind,source=docker/cloud,target=/review/docker/cloud \
    --mount=type=bind,source=agent,target=/review/agent \
    --mount=type=bind,source=tools,target=/review/tools \
    --mount=type=bind,source=plugins/platforms,target=/review/plugins/platforms \
    /opt/hermes/.venv/bin/python -B /review/docker/cloud/prompt_inventory.py --official /opt/hermes \
        > /opt/hermes/docker/cloud/prompt-review.txt && cat /opt/hermes/docker/cloud/prompt-review.txt
COPY --chmod=0644 agent/system_prompt.py agent/prompt_builder.py agent/prompt_replacements.py agent/cloud_prompt_zh.py agent/agent_init.py agent/surface_switch.py agent/coding_context.py /opt/hermes/agent/
COPY --chmod=0644 agent/subagents/spawn.py agent/subagents/config.py agent/subagents/progress.py agent/subagents/child_run.py /opt/hermes/agent/subagents/
COPY --chmod=0644 hermes_cli/config_defaults.py /opt/hermes/hermes_cli/
COPY --chmod=0644 docker/cloud/smoke.py docker/cloud/review_translations.py /opt/hermes/docker/cloud/
COPY --chmod=0644 agent/image_routing.py agent/vision_message_prep.py /opt/hermes/agent/
COPY --chmod=0644 tools/vision_tools.py /opt/hermes/tools/
COPY --chmod=0644 tui_gateway/prompt_turn.py /opt/hermes/tui_gateway/
COPY --chmod=0644 gateway/run_inbound.py /opt/hermes/gateway/
COPY --chmod=0644 hermes_cli/cli_chat_turn_mixin.py hermes_cli/cli_single_query.py /opt/hermes/hermes_cli/
# Keep the tool interpreter in its virtual environment when invoked by its public command.
RUN printf '#!/bin/sh\nexec /opt/cloud-tools/bin/python "$@"\n' >/usr/local/bin/cloud-python && chmod 0755 /usr/local/bin/cloud-python && ln -sf cloud-python /usr/local/bin/python3.11
COPY --chmod=0644 tools/send_message_tool.py /opt/hermes/tools/
COPY --chmod=0644 docker/cloud/compose-entrypoint.py /opt/hermes/docker/cloud/
COPY --chmod=0644 docker/cloud/root_home.py /opt/hermes/docker/cloud/
COPY --chmod=0644 hermes_constants.py /opt/hermes/
COPY --chmod=0755 docker/stage2-hook.sh /opt/hermes/docker/
COPY --chmod=0755 docker/hermes-exec-shim.sh /opt/hermes/bin/hermes
COPY --chmod=0755 docker/s6-rc.d/dashboard/run /etc/s6-overlay/s6-rc.d/dashboard/run
RUN sh -n /opt/hermes/docker/stage2-hook.sh && sh -n /etc/s6-overlay/s6-rc.d/dashboard/run
COPY --chmod=0644 gateway/slash_commands_model.py /opt/hermes/gateway/
COPY --chmod=0644 hermes_cli/model_switch_providers.py hermes_cli/models.py hermes_cli/models_validate.py /opt/hermes/hermes_cli/
COPY --chmod=0644 plugins/platforms/telegram/adapter.py /opt/hermes/plugins/platforms/telegram/
COPY --chmod=0644 locales/en.yaml locales/zh.yaml locales/zh-hant.yaml /opt/hermes/locales/
COPY --chmod=0644 agent/auxiliary_client.py /opt/hermes/agent/
# Keep the profile parser, engine factory, live reload and manual compression in sync.
COPY --chmod=0644 agent/context_compressor.py /opt/hermes/agent/
COPY --chmod=0644 agent/context_engine/host.py /opt/hermes/agent/context_engine/
COPY --chmod=0644 gateway/run.py gateway/session_mutation_compress.py /opt/hermes/gateway/
COPY --chmod=0644 tui_gateway/session_compression.py /opt/hermes/tui_gateway/
COPY --chmod=0644 hermes_cli/gateway_session_store.py hermes_cli/web_server_config.py /opt/hermes/hermes_cli/
RUN --network=none --mount=type=tmpfs,target=/opt/data \
    /opt/hermes/.venv/bin/python -B /opt/hermes/docker/cloud/review_translations.py \
        >> /opt/hermes/docker/cloud/prompt-review.txt && cat /opt/hermes/docker/cloud/prompt-review.txt && \
    /opt/hermes/.venv/bin/python /opt/hermes/docker/cloud/smoke.py
# Exercise both runtime identities without persisting locks in the image.
RUN --network=none --mount=type=tmpfs,target=/opt/data --mount=type=tmpfs,target=/root \
    --mount=type=bind,source=docker/cloud/check_gateway_locks.py,target=/opt/hermes/check_gateway_locks.py \
    chown hermes:hermes /opt/data && \
    HERMES_RUN_AS_ROOT=1 /opt/hermes/docker/main-wrapper.sh /opt/hermes/.venv/bin/python /opt/hermes/check_gateway_locks.py
