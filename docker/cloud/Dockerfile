FROM nousresearch/hermes-agent:v0.23.5@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854
COPY --chmod=0755 docker/main-wrapper.sh /opt/hermes/docker/main-wrapper.sh
COPY --chmod=0644 plugins/model-providers/google/__init__.py plugins/model-providers/google/relay.py /opt/hermes/plugins/model-providers/google/
COPY --chmod=0644 hermes_cli/runtime_provider_custom.py /opt/hermes/hermes_cli/
COPY --chmod=0644 gateway/outbound/send.py /opt/hermes/gateway/outbound/
COPY --chmod=0644 agent/status_output.py /opt/hermes/agent/
RUN apt-get update && apt-get install -y --no-install-recommends 7zip gh git-lfs jq poppler-utils rsync unzip zip libmagic1 && rm -rf /var/lib/apt/lists/*
RUN set -eu; ln -s /opt/hermes/tools/uv-*-linux-x64/uv /usr/local/bin/uv; \
    uv python install 3.11 --install-dir /opt/cloud-python && \
    uv venv --python "$(find /opt/cloud-python -name python3.11 -type f | head -1)" /opt/cloud-tools && \
    uv pip install --python /opt/cloud-tools/bin/python pip ddgs beautifulsoup4 pyquery loguru natsort exifread patool python-magic send2trash argon2-cffi requirements-parser uvicorn && \
    ln -s /opt/cloud-tools/bin/python /usr/local/bin/python3.11
ENV UV_CACHE_DIR=/opt/data/cache/uv UV_PYTHON_INSTALL_DIR=/opt/data/cache/uv-python
COPY --chmod=0644 agent/system_prompt.py agent/prompt_builder.py agent/prompt_replacements.py agent/cloud_prompt_zh.py agent/agent_init.py agent/surface_switch.py agent/coding_context.py /opt/hermes/agent/
COPY --chmod=0644 tools/delegate_tool.py tools/delegate_tool_progress.py tools/delegate_tool_child_run.py /opt/hermes/tools/
COPY --chmod=0644 hermes_cli/config_defaults.py /opt/hermes/hermes_cli/
COPY --chmod=0644 docker/cloud/smoke.py /opt/hermes/docker/cloud/smoke.py
RUN --mount=type=tmpfs,target=/opt/data /opt/hermes/.venv/bin/python /opt/hermes/docker/cloud/smoke.py
COPY --chmod=0644 agent/image_routing.py /opt/hermes/agent/
# Keep the tool interpreter in its virtual environment when invoked by its public command.
RUN printf '#!/bin/sh\nexec /opt/cloud-tools/bin/python "$@"\n' >/usr/local/bin/cloud-python && chmod 0755 /usr/local/bin/cloud-python && ln -sf cloud-python /usr/local/bin/python3.11
