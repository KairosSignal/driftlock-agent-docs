"""Read-only comparison of a complete, installable Skill runtime manifest."""
from __future__ import annotations
from pathlib import Path
from .common import fail, git, response, sha

def _manifest(root):
    files = set()
    for name in ("SKILL.md", "scripts", "agents", "references", "driftlock_next"):
        path = root / name
        if path.is_symlink():
            fail("SKILL_SOURCE_UNSAFE", f"Symlink in runtime: {name}")
        for f in path.rglob("*") if path.is_dir() else [path]:
            if f.is_symlink():
                fail("SKILL_SOURCE_UNSAFE", f"Symlink in runtime: {f.name}")
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                files.add(f.relative_to(root).as_posix())
    return sorted(files)


def status(source, installed):
    source=Path(source).resolve()
    installed=Path(installed).resolve()
    required=_manifest(source)
    for name in ("SKILL.md", "scripts/driftlock.py"):
        if name not in required:
            fail("SKILL_SOURCE_MISSING", f"Missing {name}")
    extra = sorted(set(_manifest(installed)) - set(required))
    files=[]
    for name in required:
        a=source/name
        b=installed/name
        if a.is_symlink():
            fail("SKILL_SOURCE_UNSAFE",f"Symlink in source: {name}")
        digest=sha(a.read_bytes())
        actual=sha(b.read_bytes()) if b.is_file() and not b.is_symlink() else None
        files.append({"name":name,"source_sha256":digest,"installed_sha256":actual,
                      "matches":actual==digest})
    src_commit=git(source,"rev-parse","--short","HEAD",check=False)
    dst_commit=git(installed,"rev-parse","--short","HEAD",check=False)
    return response("skill.status",source=str(source),installed=str(installed),
        files=files,required_count=len(required),
        missing=[x["name"] for x in files if x["installed_sha256"] is None],
        mismatched=[x["name"] for x in files if x["installed_sha256"] is not None and not x["matches"]],
        unexpected=extra,
        installed_matches_source=all(x["matches"] for x in files) and not extra,
        source_commit=src_commit.stdout.strip() if src_commit.returncode==0 else None,
        installed_commit=dst_commit.stdout.strip() if dst_commit.returncode==0 else None,
        installation_changed=False,
        note="Full runtime/modules/contracts manifest; no installation, pushing or cleanup.")
