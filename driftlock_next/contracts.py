"""Explicit, read-only version pins between independently governed projects."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from .common import fail, read_json
from .registry import load

MAX_FILE = 16 * 1024 * 1024
MAX_LINKS = 128
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
DOC_SUFFIXES = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".rst"}


def _require(condition, message):
    if not condition:
        fail("LINK_CONFIG", message)


def _link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _relative(rel):
    _require(isinstance(rel, str) and 0 < len(rel) <= 1024, "Expected a document path")
    parts = rel.split("/")
    _require(not re.search(r'[:\\*?"<>|\x00-\x1f]', rel)
             and all(p and not p.startswith(".") and not p.endswith((" ", "."))
                     and not re.match(r"(?i)^(?:con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³]) *(?:\.|$)", p)
                     for p in parts)
             and Path(rel).suffix.lower() in DOC_SUFFIXES,
             "Use a non-hidden, root-relative document path without aliases")
    return rel


def _fingerprint(root, rel):
    """Hash one explicitly selected regular document. Never follow redirected paths."""
    try:
        path = root
        for part in rel.split("/"):
            path = path / part
            if _link(path):
                fail("LINK_UNSAFE_PATH", "Linked paths cannot be dependency inputs")
        initial = path.lstat()
        if (not stat.S_ISREG(initial.st_mode) or initial.st_nlink != 1
                or initial.st_size > MAX_FILE or path.resolve() != path):
            fail("LINK_UNSAFE_FILE", "Expected one bounded regular document")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(str(path), flags), "rb") as stream:
            if not os.path.samestat(initial, os.fstat(stream.fileno())):
                fail("LINK_CHANGED", "File replaced during read")
            raw = stream.read(MAX_FILE + 1)
            after = os.fstat(stream.fileno())
        if (len(raw) != initial.st_size or initial.st_mtime_ns != after.st_mtime_ns
                or not os.path.samestat(after, path.lstat())):
            fail("LINK_CHANGED", "File changed during read")
        return hashlib.sha256(raw).hexdigest()
    except FileNotFoundError:
        return None
    except OSError as exc:
        fail("LINK_UNREADABLE", f"Cannot inspect dependency ({type(exc).__name__})")


def _versions(root, row):
    """Notice new siblings without following them, opening them or choosing a winner."""
    rule = row.get("versions")
    if rule is None:
        return None
    rel = Path(row["path"])
    folder = root / rel.parent
    try:
        current = root
        for part in rel.parent.parts:
            current /= part
            if _link(current):
                fail("LINK_UNSAFE_PATH", "Do not follow redirected version folders")
        names = []
        with os.scandir(folder) as entries:
            for count, item in enumerate(entries, 1):
                if count > 4096:
                    fail("LINK_TOO_LARGE", "Use a dedicated version folder")
                if (item.name.casefold().startswith(rule["prefix"].casefold())
                        and item.name.casefold().endswith(rel.suffix.lower())):
                    _relative(item.name)
                    if not item.is_file(follow_symlinks=False) or _link(Path(item.path)):
                        fail("LINK_UNSAFE_FILE", "Expected regular version files")
                    names.append(item.name)
        return sorted(names)
    except FileNotFoundError:
        return []
    except OSError:
        fail("LINK_UNREADABLE", "Cannot inspect version directory")


def _catalog(directory):
    """The operator passes a trusted registry explicitly, never infer one from a repo."""
    folder = Path(directory).resolve()
    spec = load(folder)
    _require(spec["mode"] == "registry", "Pass a registry directory with .driftlock/projects.json")
    roots = {}
    for item in spec["projects"]:
        root = Path(item["_resolved_root"])
        _require(root != Path(root.anchor) and folder != root and root not in folder.parents,
                 "Keep the trusted registry outside the participating repositories")
        _require(all(root != other and root not in other.parents and other not in root.parents
                     for other in roots.values()), "Project roots must be distinct and non-nested")
        roots[item["id"]] = root
    path = folder / ".driftlock" / "contracts.json"
    try:
        if _link(path.parent) or _link(path):
            fail("LINK_UNSAFE_PATH", "Do not redirect the registry")
    except OSError:
        fail("LINK_CONFIG", "Missing .driftlock/contracts.json")
    manifest = read_json(path)
    rows = manifest.get("contracts")
    _require(set(manifest) == {"schema_version", "contracts"}
             and type(manifest.get("schema_version")) is int and manifest["schema_version"] == 1
             and isinstance(rows, list) and 0 < len(rows) <= MAX_LINKS,
             "Expected contracts schema 1 with 1 to 128 links")
    ids, mirrors = set(), set()
    for row in rows:
        keys = {"id", "source", "path", "consumer", "copy", "document", "reviewed_sha256"}
        _require(isinstance(row, dict) and set(row) - {"versions"} == keys
                 and all(isinstance(row[k], str) for k in keys), "Invalid contract fields")
        _require(ID.fullmatch(row["id"]) and row["id"] not in ids and ID.fullmatch(row["document"]),
                 "Expected unique link ID and valid consumer document ID")
        ids.add(row["id"])
        _require(row["source"] in roots and row["consumer"] in roots
                 and row["source"] != row["consumer"], "Expected distinct registered projects")
        _relative(row["path"])
        if "versions" in row:
            rule = row["versions"]
            file = Path(row["path"])
            _require(isinstance(rule, dict) and set(rule) == {"prefix", "known"}
                     and isinstance(rule["prefix"], str) and 2 <= len(rule["prefix"]) <= 128
                     and isinstance(rule["known"], list) and 1 <= len(rule["known"]) <= 256
                     and file.name in rule["known"], "Expected known version names including the pin")
            for name in rule["known"]:
                _relative(name)
                _require("/" not in name and name.startswith(rule["prefix"])
                         and name.endswith(file.suffix), "Invalid version name")
            _require(len(set(rule["known"])) == len(rule["known"]), "Duplicate version name")
        mirror = (row["consumer"], _relative(row["copy"]).casefold())
        _require(mirror not in mirrors, "Duplicate consumer copy")
        mirrors.add(mirror)
        _require(re.fullmatch("[a-f0-9]{64}", row["reviewed_sha256"]), "Invalid pinned SHA-256")
    return roots, rows


def inspect(directory, project=None):
    roots, rows = _catalog(directory)
    selected = None
    if project is not None:
        selected = next((key for key, root in roots.items() if root == project.root), None)
        _require(selected, "Current project is not in this registry")
    results = []
    for row in rows:
        owner, target, doc = row["source"], row["consumer"], row["document"]
        if selected is not None and selected not in (owner, target):
            continue
        if selected == target:
            local = project.documents.get(doc)
            _require(local is not None and local.lifecycle == "active",
                     "Missing active consumer document " + doc)
        original = _fingerprint(roots[owner], row["path"])
        replica = _fingerprint(roots[target], row["copy"])
        reasons = []
        for side, digest in (("source", original), ("copy", replica)):
            if digest is None:
                reasons.append(side + "_missing")
            elif digest != row["reviewed_sha256"]:
                reasons.append(side + "_changed")
        names = _versions(roots[owner], row)
        delta = {}
        if names is not None:
            known = set(row["versions"]["known"])
            if set(names) != known:
                reasons.append("source_versions_changed")
                delta = {"added_names": sorted(set(names) - known)[:16],
                         "removed_names": sorted(known - set(names))[:16]}
        if original is None or replica is None:
            state = "UNVERIFIED"
        else:
            state = "REVIEW_REQUIRED" if reasons else "CURRENT"
        results.append({**row, **delta, "source_sha256": original, "copy_sha256": replica,
                        "state": state, "reasons": reasons, "local_consumer": selected == target})
    _require(results, "No declared dependency for the selected project")
    return results


def registry_for(project, explicit=None):
    """Select an opt-in host mapping only for this exact approved working directory."""
    if explicit:
        return explicit
    home = os.environ.get("CODEX_HOME")
    if not home or not Path(home).is_absolute():
        return None
    config = Path(home) / "driftlock-links.json"
    if not os.path.lexists(config):
        return None
    if _link(config):
        fail("LINK_UNSAFE_PATH", "Host routing file must not be a link")
    routes = read_json(config)
    _require(routes.get("schema_version") == 1 and isinstance(routes.get("roots"), dict),
             "Invalid host routing file")
    # Nothing inside the repository gets to choose the registry.
    registry = routes["roots"].get(str(project.root))
    if registry is None:
        return None
    _require(isinstance(registry, str) and Path(registry).is_absolute(),
             "Use an absolute trusted registry folder")
    return registry


def configure(subs):
    group = subs.add_parser("links", help="Check explicitly registered contract copies")
    cmd = group.add_subparsers(dest="action", required=True).add_parser("check")
    cmd.add_argument("registry", help="Directory containing the trusted .driftlock registry")
    cmd.add_argument("--format", choices=("json", "text"), default="text")


def run(args):
    rows = inspect(args.registry)
    return {"links": rows, "write_performed": False,
            "review_required": any(row["state"] != "CURRENT" for row in rows)}
