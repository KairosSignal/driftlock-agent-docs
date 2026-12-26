#!/usr/bin/env python3
"""Optional, replaceable task review-session pointer; not session resurrection.

Usage: python3 scripts/review_session.py show ROOT --task tasks/TASK-185.md
       python3 scripts/review_session.py set ROOT --task ... --provider codex
         --session-id UUID --expected-sha256 SHA --approve
       python3 scripts/review_session.py clear ROOT --task ...
         --expected-sha256 SHA --approve
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

IDENTITY = re.compile(r"^[A-Za-z0-9_:/.-]{8,512}$")
KEYS = ("review_session_provider", "review_session_id")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def task_file(root: str, relative: str) -> Path:
    directory = Path(root).resolve(strict=True)
    path = Path(relative)
    if path.is_absolute() or any(part in {"..", "."} for part in path.parts):
        raise ValueError("task path must be project-relative")
    target = directory / path
    if not target.resolve(strict=True).is_relative_to(directory):
        raise ValueError("task escapes project")
    current = directory
    for component in path.parts[:-1]:
        current = current / component
        if current.is_symlink():
            raise ValueError("symlinked task parent not supported")
    if target.is_symlink() or not target.is_file() or target.suffix != ".md":
        raise ValueError("expected a regular task Markdown file")
    return target


def fields_and_bounds(raw: bytes):
    if len(raw) > 1024 * 1024:
        raise ValueError("task file exceeds 1MB")
    text = raw.decode("utf-8")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("task must have YAML frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("frontmatter not terminated")
    values = {}
    for line in lines[1:end]:
        match = re.fullmatch(r"([a-z_]+):\s*(.*?)\s*\n?", line)
        if match and match[1] in KEYS:
            if match[1] in values:
                raise ValueError("duplicate review session key")
            values[match[1]] = match[2].strip("\"'")
    return lines, end, values


def execute(args):
    target = task_file(args.project_root, args.task)
    raw = target.read_bytes()
    lines, end, fields = fields_and_bounds(raw)
    before = digest(raw)
    if args.action == "show":
        return {"task": args.task, "sha256": before,
                "provider": fields.get(KEYS[0]), "session_id": fields.get(KEYS[1]),
                "configured": bool(fields.get(KEYS[1]))}
    if not args.approve or not args.expected_sha256:
        raise ValueError("writes require --approve and --expected-sha256")
    if args.expected_sha256.lower() != before:
        raise ValueError("task sha256 changed; refresh before editing")
    if args.action == "set":
        if args.provider not in {"codex", "chatgpt", "external"}:
            raise ValueError("invalid provider")
        if not IDENTITY.fullmatch(args.session_id or ""):
            raise ValueError("invalid session ID; do not include auth tokens")
    stripped = [line for line in lines[1:end]
                if not any(re.match(rf"^{key}\s*:", line) for key in KEYS)]
    if args.action == "set":
        stripped += [f"review_session_provider: {args.provider}\n",
                     f"review_session_id: {args.session_id}\n"]
    new_raw = "".join([lines[0], *stripped, *lines[end:]]).encode("utf-8")
    from driftlock_next.atomic import change
    change(args.project_root, args.task, before, new_raw.decode(), approve=args.approve)
    return {"task": args.task, "before_sha256": before, "after_sha256": digest(new_raw),
            "provider": args.provider if args.action == "set" else None,
            "session_id": args.session_id if args.action == "set" else None,
            "note": "reference only; resume must be verified separately"}


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from driftlock_next.common import GovernanceError
    parser = argparse.ArgumentParser(description="Set or inspect a mutable review session pointer")
    parser.add_argument("action", choices=("show", "set", "clear"))
    parser.add_argument("project_root")
    parser.add_argument("--task", required=True)
    parser.add_argument("--provider")
    parser.add_argument("--session-id")
    parser.add_argument("--expected-sha256")
    parser.add_argument("--approve", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(execute(args), ensure_ascii=False, indent=2))
    except (OSError, UnicodeError, ValueError, GovernanceError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
