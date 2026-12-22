"""Spot new, removed and changed English prompt sources even before they get a translation key."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path

BASELINE = Path(__file__).with_name("prompt_sources.json")
# Also watch new prompt modules and platform hints. Exclude translation data and the selector itself.
MODULES = (
    "agent/*prompt*.py", "agent/coding_context.py", "agent/oneshot_footprint.py",
    "agent/subagents/progress.py", "agent/environment_probe.py", "plugins/platforms/*/adapter_hint.py",
)
SKIP = {"cloud_prompt_zh.py", "prompt_replacements.py", "prompt_refresh.py", "local_prompt_progress.py"}


def source_units(source: str) -> dict[str, str]:
    """Track prose by declaration, independent of comments, line numbers, wrapping and docstrings."""
    result = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
            for child in ast.walk(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(child) is not None:
                    child.body = child.body[1:]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if not isinstance(target, ast.Name):
                continue
            name = target.id
        else:
            continue
        texts = [part.value for part in ast.walk(node) if isinstance(part, ast.Constant) and isinstance(part.value, str)]
        if not any(text.strip() and (" " in text.strip() or "\n" in text) for text in texts) and not (
            texts and name.endswith(("PROMPT", "HINT", "GUIDANCE", "INSTRUCTIONS", "NOTE", "HEADER", "END"))
        ):
            continue
        result[name] = sha256(json.dumps(texts, ensure_ascii=False).encode()).hexdigest()
    return result


def inventory(root: Path) -> dict[str, str]:
    files = {path for pattern in MODULES for path in root.glob(pattern)
             if path.name not in SKIP and not path.name.startswith(("prompt_cache", "prompt_caching"))}
    return {
        f"{path.relative_to(root).as_posix()}:{symbol}": digest
        for path in sorted(files)
        for symbol, digest in source_units(path.read_text(encoding="utf-8-sig")).items()
    }


def changes(old, new):
    for name in sorted(old.keys() | new.keys()):
        if old.get(name) != new.get(name):
            yield name, "added" if name not in old else "removed" if name not in new else "changed"


def snapshot(official, checkout):
    return {"official": official, "fork": {key: checkout.get(key) for key, _ in changes(official, checkout)}}


def report(label, expected, current):
    pending = dict(changes(expected, current))
    print(f"cloud-zh {label}: {len(current)} declarations, {len(pending)} pending review")
    for name, status in pending.items():
        print(f"  {status} {name}")
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path, help="pristine upstream checkout or image root")
    parser.add_argument("--checkout", type=Path, default=BASELINE.parents[2])
    parser.add_argument("--candidate", action="store_true", help="print proposed inventory JSON for manual review")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    current = inventory(args.checkout)
    upstream = inventory(args.official) if args.official else None
    if args.candidate:
        if not upstream or not current:
            parser.error("--candidate needs both --official and a checkout")
        print(json.dumps(snapshot(upstream, current), indent=2, sort_keys=True))
        return
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    expected = {key: value for key, value in (data["official"] | data["fork"]).items() if value is not None}
    pending = report("merged sources", expected, current)
    if upstream is not None:
        old = report("pinned image", data["official"], upstream)
        pending.update(old)
    if pending and args.strict:
        raise SystemExit("Review upstream prompt declarations and any new translation slots.")


if __name__ == "__main__":
    main()
