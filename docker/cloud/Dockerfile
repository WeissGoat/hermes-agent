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
COPY --chmod=0644 plugins/platforms/telegram/adapter_hint.py /opt/hermes/plugins/platforms/telegram/
COPY --chmod=0755 docker/stage2-hook.sh /opt/hermes/docker/
COPY --chmod=0644 agent/system_prompt.py agent/prompt_builder.py agent/cloud_prompt_zh.py /opt/hermes/agent/
ENV HERMES_PROMPT_LOCALE=zh-CN
RUN mkdir -p docker/cloud && /opt/hermes/.venv/bin/python -c 'from agent.cloud_prompt_zh import DEFAULT_AGENT_IDENTITY; from pathlib import Path; Path("docker/cloud/SOUL.zh-CN.md").write_text(DEFAULT_AGENT_IDENTITY + "\n")'
COPY --chmod=0644 docker/cloud/smoke.py /opt/hermes/docker/cloud/smoke.py
RUN --mount=type=tmpfs,target=/opt/data /opt/hermes/.venv/bin/python /opt/hermes/docker/cloud/smoke.py
COPY --chmod=0644 agent/image_routing.py /opt/hermes/agent/
# Keep the tool interpreter in its virtual environment when invoked by its public command.
RUN printf '#!/bin/sh\nexec /opt/cloud-tools/bin/python "$@"\n' >/usr/local/bin/cloud-python && chmod 0755 /usr/local/bin/cloud-python && ln -sf cloud-python /usr/local/bin/python3.11
