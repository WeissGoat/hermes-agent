"""Seed the Compose deployment's prompt preset before starting Hermes."""

import os
import sys


def seed_prompt_preset(preset):
    from hermes_cli.config import atomic_config_write, get_config_path, require_readable_config_before_write

    path = get_config_path()
    config = require_readable_config_before_write(path)
    agent = config.setdefault("agent", {})
    if "prompt_replacements" not in agent:
        agent["prompt_replacements"] = {"preset": preset}
        atomic_config_write(path, config)


if __name__ == "__main__":
    if sys.argv[1] == "--seed-only":
        seed_prompt_preset(sys.argv[2])
        sys.exit(0)
    if os.environ.get("HERMES_RUN_AS_ROOT") == "1" and os.getuid() == 0:
        # Wait for stage2 to validate the volume and prepare the Dashboard writer.
        os.environ["HERMES_CLOUD_PROMPT_PRESET"] = sys.argv[1]
    else:
        seed_prompt_preset(sys.argv[1])
    upstream = "/opt/hermes/docker/entrypoint-dispatch.sh"
    os.execv(upstream, [upstream, *sys.argv[2:]])
