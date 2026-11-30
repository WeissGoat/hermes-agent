"""Run inside an isolated candidate with its own profile and a writable workspace."""
import argparse
from pathlib import Path
import secrets
import site
import sys
from tempfile import TemporaryDirectory

root = Path("/opt/hermes")
for packages in (root / ".venv/lib").glob("python*/site-packages"):
    site.addsitedir(str(packages))
sys.path.insert(0, str(root))

from hermes_cli.config import get_env_value, load_config
from run_agent import AIAgent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["cpa-gemini", "cpa-anthropic"])
    parser.add_argument("model")
    parser.add_argument("--workspace", type=Path, default=Path("/workspace"))
    args = parser.parse_args()
    route = load_config()["providers"][args.provider]
    agent = AIAgent(
        model=args.model, provider=args.provider, base_url=route["base_url"],
        api_key=get_env_value(route["key_env"]), api_mode=route["api_mode"],
        max_iterations=3, quiet_mode=True, enabled_toolsets=["file"],
        skip_context_files=True, skip_memory=True, stream_delta_callback=lambda *a, **kw: None,
    )
    count = 6 if args.provider == "cpa-gemini" else 1
    try:
        agent.tools = [tool for tool in agent.tools if tool["function"]["name"] == "read_file"]
        if len(agent.tools) != 1:
            raise RuntimeError("read_file unavailable in candidate profile")
        with TemporaryDirectory(dir=args.workspace) as tmp:
            paths = [Path(tmp) / f"file{i}.txt" for i in range(1, count + 1)]
            tokens = [secrets.token_hex(12) for _ in paths]
            for path, token in zip(paths, tokens):
                path.write_text(token)
            result = agent.run_conversation(
                "In your next single turn use read_file once for each of these paths, all in one parallel tool batch. Then return their exact contents. Paths: "
                + ", ".join(map(str, paths)),
                system_message="Read the requested files with read_file and return their contents.",
            )
            batches = [[call["function"]["name"] for call in msg.get("tool_calls") or []]
                       for msg in result["messages"] if msg.get("tool_calls")]
            matched = all(token in (result.get("final_response") or "") for token in tokens)
            print(f"{args.provider} {args.model}: batches={batches}, matched={matched}")
            return 0 if matched and ["read_file"] * count in batches else 1
    finally:
        agent.close()


if __name__ == "__main__":
    raise SystemExit(main())
