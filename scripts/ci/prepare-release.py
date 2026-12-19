#!/usr/bin/env python3
"""Check or prepare one local release step above an existing upstream ref."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

FILES = (
    ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
    ".codex-plugin/plugin.json", "package.json", "pyproject.toml", "ui_clone/__init__.py",
)
LOCKS = ("package-lock.json", "uv.lock")
SKILL_METADATA = tuple(
    f"skills/{skill}/SKILL.md" for skill in ("ui-capture", "visual-debug", "ui-reverse-engineering")
)


def version(text: object) -> tuple[int, int, int]:
    if not isinstance(text, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", text):
        raise ValueError("Versions must use plain X.Y.Z")
    a, b, c = map(int, text.split("."))
    return a, b, c


def read_version(name: str, text: str) -> str:
    if name.endswith("marketplace.json"):
        plugins = json.loads(text)["plugins"]
        if len(plugins) != 1 or plugins[0].get("name") != "ui-clone-skills":
            raise ValueError("Expected one ui-clone-skills marketplace entry")
        result = plugins[0]["version"]
    elif name.endswith(".json"):
        result = json.loads(text)["version"]
    elif name.endswith(".toml"):
        result = tomllib.loads(text)["project"]["version"]
    else:
        matches = re.findall(r'^__version__\s*=\s*[\'"]([^\'"]+)[\'"]\s*$', text, re.M)
        if len(matches) != 1:
            raise ValueError("Expected one Python package version")
        result = matches[0]
    version(result)
    return str(result)


def common_version(files: dict[str, str]) -> str:
    values = {read_version(name, files[name]) for name in FILES}
    if len(values) != 1:
        raise ValueError("The six release versions differ")
    return values.pop()


def replace_one(text: str, pattern: str, old: str, new: str) -> str:
    matches = list(re.finditer(pattern, text, re.M))
    if len(matches) != 1 or matches[0].group("value") != old:
        raise ValueError("Version location is ambiguous or out of sync")
    start, end = matches[0].span("value")
    return text[:start] + new + text[end:]


def update(name: str, text: str, old: str, new: str) -> str:
    scalar = r'(?P<value>[^"\n]+)'
    if name in SKILL_METADATA:
        header, separator, body = text.partition("\n---\n")
        if not header.startswith("---\n") or not separator:
            raise ValueError(f"Missing skill frontmatter in {name}")
        pattern = r'^metadata:\n(?:  [^ \n]+: [^\n]*\n)*?  version: "' + scalar + '"$'
        if header.count("\n  version:") != 1 or header.count("\nmetadata:") != 1:
            raise ValueError(f"Expected one metadata version in {name}")
        return replace_one(header, pattern, old, new) + separator + body
    if name == "uv.lock":
        packages = tomllib.loads(text).get("package", [])
        matches = [p for p in packages if p.get("name") == "ui-clone-skills"]
        if len(matches) != 1 or matches[0].get("version") != old or matches[0].get("source") != {"virtual": "."}:
            raise ValueError("The uv root package is missing or out of sync")
        pattern = r'^\[\[package\]\]\s*\nname = "ui-clone-skills"\s*\nversion = "' + scalar + '"'
    elif name == "package-lock.json":
        lock = json.loads(text)
        if lock.get("version") != old or lock["packages"][""].get("version") != old:
            raise ValueError("The npm root versions are out of sync")
        text = replace_one(text, r'^  "version"\s*:\s*"' + scalar + '"', old, new)
        pattern = r'"packages"\s*:\s*\{\s*""\s*:\s*\{[^{}]*?"version"\s*:\s*"' + scalar + '"'
    elif name.endswith(".json"):
        pattern = r'"version"\s*:\s*"' + scalar + '"'
    elif name == "pyproject.toml":
        pattern = r'^\[project\]\s*\n(?:(?!^\[)[^\n]*\n)*?version\s*=\s*"' + scalar + '"'
    else:
        pattern = r'^__version__\s*=\s*[\'"](?P<value>[^\'"\n]+)[\'"]'
    return replace_one(text, pattern, old, new)


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise ValueError("Cannot resolve local upstream evidence. Fetch the intended remote separately.")
    return result.stdout.rstrip("\n")


def write_updates(root: Path, old: dict[str, str], new: dict[str, str]) -> None:
    """Validate all inputs and stage replacements before updating any file."""
    staged: dict[str, Path] = {}
    written: list[str] = []
    try:
        for name, text in new.items():
            path = root / name
            if path.resolve() != path or path.read_bytes() != old[name].encode():
                raise ValueError("A release input changed before writing")
            descriptor, temporary = tempfile.mkstemp(prefix=".release-", dir=path.parent)
            staged[name] = Path(temporary)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(text)
            staged[name].chmod(path.stat().st_mode & 0o777)
        for name, temporary_path in staged.items():
            os.replace(temporary_path, root / name)
            written.append(name)
    except BaseException:
        for name in written:
            (root / name).write_text(old[name], encoding="utf-8", newline="")
        raise
    finally:
        for path in staged.values():
            path.unlink(missing_ok=True)


def prepare(root: Path, base: str, step: str | None, apply: bool) -> dict[str, Any]:
    root = root.resolve()
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("The root must be the Git checkout root")
    commit = git(root, "rev-parse", "--verify", "--end-of-options", base + "^{commit}")
    upstream = common_version({name: git(root, "show", f"{commit}:{name}") for name in FILES})
    paths = {name: root / name for name in (*FILES, *LOCKS, *SKILL_METADATA)}
    if any(p.resolve() != p or not p.is_file() for p in paths.values()):
        raise ValueError("Release inputs must be regular files")
    texts = {name: p.read_bytes().decode("utf-8") for name, p in paths.items()}
    current = common_version(texts)
    a, b, c = version(upstream)
    choices = {"patch": f"{a}.{b}.{c + 1}", "minor": f"{a}.{b + 1}.0", "major": f"{a + 1}.0.0"}
    # Check derived copies even on a read-only or already prepared checkout.
    for name in (*LOCKS, *SKILL_METADATA):
        update(name, texts[name], current, current)
    if current == upstream:
        target = choices[step or "patch"]
        status = "needs-bump"
        modified = {name: update(name, text, current, target) for name, text in texts.items()}
        if common_version(modified) != target:
            raise ValueError("Prepared release versions differ")
        for name in (*LOCKS, *SKILL_METADATA):
            update(name, modified[name], target, target)
        if apply:
            write_updates(root, texts, modified)
            status = "applied"
    elif current in choices.values():
        if step is not None and choices[step] != current:
            raise ValueError("The requested step conflicts with the already prepared release")
        target, status = current, "ready"
    else:
        raise ValueError("Current version must equal upstream or its next patch, minor or major")
    return {"status": status, "base": base, "baseCommit": commit, "upstream": upstream,
            "current": current, "target": target, "changed": list(texts) if status == "applied" else []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--base", default="origin/main", help="Existing local ref. No fetch is performed.")
    parser.add_argument("--step", choices=("patch", "minor", "major"))
    parser.add_argument("--apply", action="store_true", help="Apply one step only when versions equal upstream.")
    args = parser.parse_args()
    try:
        result = prepare(args.root, args.base, args.step, args.apply)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "error", "error": str(error)}))
        return 2
    print(json.dumps(result))
    return 1 if result["status"] == "needs-bump" else 0


if __name__ == "__main__":
    raise SystemExit(main())
