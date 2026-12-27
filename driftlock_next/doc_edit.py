"""Compare-and-swap editing of existing Markdown indexes, separate from verify."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from urllib.parse import unquote, urlsplit

from .common import fail, sha, unique_keys, within
from .locks import exclusive, pinned_directory

LIMIT = 4 * 1024 * 1024
INDEX_ROLES = {"project_entry", "module_index", "submodule_index"}
CONFLICT = re.compile(r"^(?:<{7}|={7}|>{7}|\|{7})(?:\s|$)", re.M)
RESERVED = re.compile(r"^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)", re.I)


def configure(subs):
    actions = subs.add_parser("doc").add_subparsers(dest="action", required=True)
    for action in ("snapshot", "apply"):
        cmd = actions.add_parser(action, allow_abbrev=False)
        cmd.add_argument("project_root")
        cmd.add_argument("--path", required=True)
        cmd.add_argument("--format", choices=("text", "json"), default="text")
        cmd.add_argument("--expected-sha", required=action == "apply")
        if action == "apply":
            cmd.add_argument("--approve", action="store_true")


def _file(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        fail("UNSAFE_FILE", "Expected a single-link regular file")


def _target(root, rel, writing):
    if not root.is_dir() or not rel or re.search(r'[\x00-\x1f\\:*?"<>|]', rel):
        fail("INVALID_PATH", "Supply a project directory and a relative POSIX path")
    parts = rel.split("/")
    if any(not p or p.startswith(".") or p.endswith((" ", ".")) or
           RESERVED.match(p) or "~" in p for p in parts):
        fail("INVALID_PATH", "Invalid or reserved component in index path")
    name = parts[-1].casefold()
    if name == "agents.md" and writing:
        fail("PROTECTED_DOCUMENT", "Instruction files are read-only")
    if (name not in {"agents.md", "index.md", "readme.md", "project_map.md"} and
            not name.endswith(("_index.md", "-index.md", "索引.md"))):
        fail("PROTECTED_DOCUMENT", "Only existing Markdown indexes are editable")
    current = root
    for part in parts:
        current = current / part
        info = current.lstat()
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            fail("UNSAFE_FILE", "Links and reparse points are forbidden")
    _file(info)
    if current.resolve() != current:
        fail("INVALID_PATH", "Unexpected canonical path")
    return current


def _read(name, parent):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    _file(info)
    if info.st_size > LIMIT:
        fail("FILE_TOO_LARGE", "Index exceeds 4 MiB")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as handle:
        opened = os.fstat(handle.fileno())
        _file(opened)
        if not os.path.samestat(info, opened):
            fail("VERSION_CONFLICT", "File changed while opening the index")
        data = handle.read(LIMIT + 1)
    if len(data) > LIMIT:
        fail("FILE_TOO_LARGE", "Index exceeds 4 MiB")
    return data, opened


def _metadata(text, rel):
    from scripts.driftlock import _index_issues, extract_index_blocks
    blocks = extract_index_blocks(text)
    if not blocks:
        if "driftlock-index" in text or Path(rel).name.casefold() == "readme.md":
            fail("INVALID_INDEX", "Expected an existing complete DriftLock index")
        return None
    if len(blocks) != 1 or text.count("driftlock-index") != 1:
        fail("INVALID_INDEX", "Index must have exactly one machine block")
    try:
        meta = json.loads(blocks[0], object_pairs_hook=unique_keys)
        if _index_issues(meta, rel) or meta["lifecycle_status"] != "active":
            fail("INVALID_INDEX", "Expected a valid active schema-v2 index")
        if (meta["role"] not in INDEX_ROLES or not meta.get("authority_key") or
                (meta["role"] == "project_entry") != (meta["level"] == 0) or
                (Path(rel).name.casefold() == "readme.md" and meta["level"] != 0)):
            fail("INVALID_INDEX", "README requires L0. Other governed files must be indexes")
    except (ValueError, TypeError, RecursionError):
        fail("INVALID_INDEX", "Malformed index metadata")
    return blocks[0]


def _validate(root, rel, old, new):
    from scripts.driftlock import markdown_link_destinations
    if not new.lstrip("\ufeff").strip() or "\0" in new or CONFLICT.search(new):
        fail("INVALID_DOCUMENT", "Empty, binary or conflicted Markdown")
    if old.startswith("\ufeff") != new.startswith("\ufeff"):
        fail("INVALID_DOCUMENT", "Keep the existing UTF-8 BOM convention")
    if _metadata(old, rel) != _metadata(new, rel):
        fail("INDEX_CHANGED", "Migrate machine metadata separately")
    if re.search(r"^#\s+\S", old.lstrip("\ufeff"), re.M) and not re.search(
            r"^#\s+\S", new.lstrip("\ufeff"), re.M):
        fail("INVALID_DOCUMENT", "Lost the index title")
    before = Counter(markdown_link_destinations(old))
    after = Counter(markdown_link_destinations(new))
    if before - after:
        fail("LINK_REMOVED", "This operation must retain existing inline link destinations")
    for dest in after - before:
        parsed = urlsplit(dest)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            continue  # No network checks.
        path = unquote(parsed.path, errors="strict")
        if parsed.scheme or parsed.netloc or path.startswith("/") or "\\" in path or ":" in path:
            fail("INVALID_LINK", "Only relative project links, anchors and HTTP(S) are allowed")
        if path:
            if any(p not in {".", ".."} and (p.endswith((" ", ".")) or RESERVED.match(p))
                   for p in path.split("/")):
                fail("INVALID_LINK", "Invalid local link component")
            candidate = os.path.normpath(Path(rel).parent / path)
            destination = within(root, Path(candidate).as_posix())
            if not (destination.is_file() or destination.is_dir()):
                fail("INVALID_LINK", "Expected a regular file or directory")


def _write(root, rel, target, parent, name, raw, info, replacement):
    temp = target.with_name(".driftlock-doc-" + secrets.token_hex(12))
    scratch = temp.name if parent is not None else temp
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(scratch, flags, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(replacement)
            if parent is not None:
                os.fchmod(stream.fileno(), info.st_mode & 0o777)
            stream.flush()
            os.fsync(stream.fileno())
            staged = os.fstat(stream.fileno())
        _target(root, rel, True)
        current, latest = _read(name, parent)
        actual = os.stat(scratch, dir_fd=parent, follow_symlinks=False)
        _file(actual)
        if (current != raw or not os.path.samestat(info, latest) or
                not os.path.samestat(staged, actual)):
            fail("VERSION_CONFLICT", "Index or staged file changed before replacement")
        os.replace(scratch, name, src_dir_fd=parent, dst_dir_fd=parent)
        if parent is not None:
            os.fsync(parent)
    finally:
        try:
            os.unlink(scratch, dir_fd=parent)
        except FileNotFoundError:
            pass


def _run(args):
    writing = args.action == "apply"
    if writing and not args.approve:
        fail("APPROVAL_REQUIRED", "Explicit --approve is required")
    expected = args.expected_sha
    if writing and not expected:
        fail("INVALID_SHA", "Apply requires a snapshot digest")
    if expected is not None and not re.fullmatch(r"[0-9a-f]{64}", expected):
        fail("INVALID_SHA", "Supply the SHA-256 from doc snapshot")
    root = Path(args.project_root).resolve(strict=True)
    rel = args.path
    target = _target(root, rel, writing)
    with pinned_directory(target.parent, root) as parent:
        name = target.name if parent is not None else target
        raw, info = _read(name, parent)
        digest = sha(raw)
        if expected is not None and expected != digest:
            fail("VERSION_CONFLICT", f"Index changed. Re-read snapshot and merge. Current SHA {digest}")
        old = raw.decode("utf-8")
        result = dict(path=rel, sha256=digest, bytes=len(raw), changed=False)
        if not writing:
            return dict(result, text=old)
        # Consume stdin and validate outside the critical section.
        source = getattr(sys.stdin, "buffer", sys.stdin)
        data = source.read(LIMIT + 1)
        if isinstance(data, str):
            data = data.encode("utf-8")
        if len(data) > LIMIT:
            fail("FILE_TOO_LARGE", "Replacement exceeds 4 MiB")
        _validate(root, rel, old, data.decode("utf-8"))
        guard = target.with_name("." + target.name + ".driftlock-write.lock")
        if os.path.lexists(guard):
            _file(guard.lstat())
        with exclusive(guard, dir_fd=parent):
            current, latest = _read(name, parent)
            if current != raw or not os.path.samestat(info, latest):
                fail("VERSION_CONFLICT", "Index changed while waiting. Re-read and merge")
            if current == data:
                return result
            _write(root, rel, target, parent, name, raw, info, data)
            return dict(path=rel, sha256=sha(data), bytes=len(data), changed=True)


def run(args):
    try:
        return _run(args)
    except UnicodeError:
        fail("INVALID_ENCODING", "Expected UTF-8 Markdown")
    except (OSError, ValueError, RuntimeError, OverflowError) as exc:
        fail("DOC_IO_ERROR", str(exc))
