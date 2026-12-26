"""One read-only explicit task view, independent of navigation pointers."""
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

from . import audit, impact, portfolio, policy
from .common import GovernanceError, fail, frontmatter, git, sha, text_file, unique_keys, within
from .ownership import TASK_ID, owner
from .registry import select


def require(condition, code, detail):
    if not condition:
        fail(code, str(detail))


def repository(item, phase, blockers):
    path = item["path"]
    repo = Path(path)
    require(str(repo.resolve(strict=True)) == path, "NONCANONICAL_TREE", path)
    require(git(repo, "rev-parse", "--show-toplevel").stdout.strip() == path,
            "WRONG_TREE", path)
    common = git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    require(str((repo / common).resolve()) == item["common_dir"], "WRONG_REPOSITORY", common)
    worktrees = git(repo, "worktree", "list", "--porcelain", "-z").stdout.split("\0")
    require("worktree " + path in worktrees, "UNREGISTERED_TREE", path)
    branch = git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    require(branch == item["branch"], "WRONG_BRANCH", branch)
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    base = item["base_commit"]
    require(re.fullmatch("[a-f0-9]{40}", base) and
            git(repo, "cat-file", "-t", base).stdout.strip() == "commit", "INVALID_BASE", base)
    behind, ahead = map(int, git(repo, "rev-list", "--left-right", "--count", base+"..."+head).stdout.split())
    require(not behind, "BASE_DIVERGED", dict(base=base, head=head, ahead=ahead, behind=behind))
    candidate = item["candidate_commit"]
    require(candidate is None or candidate == head, "CANDIDATE_MISMATCH", head)
    dirty = bool(git(repo, "status", "--porcelain", "-uall").stdout)
    if phase not in ("develop", "test", "rework"):
        require(candidate == head and not dirty, "FREEZE_REQUIRED", path)
    if dirty:
        for action in ("review", "merge", "deploy"):
            blockers[action].append("dirty_worktree")
    return dict(item, head=head, ahead=ahead, behind=behind, dirty=dirty)


def check(root, project, request, global_result):
    from .cli import recall
    p = select(root, project)
    pr = Path(p["_resolved_root"])
    ident = request["task"]
    require(request["project"] == p["id"] and TASK_ID.fullmatch(ident), "WRONG_IDENTITY", ident)
    require(re.fullmatch("[0-9a-f]{64}", request["order"]) and type(request["generation"]) is int
            and request["generation"] > 0, "ORDER_BINDING", ident)
    phase = request["phase"]
    require(phase in policy.ACTIONS and isinstance(request["actions"], list)
            and set(request["actions"]) <= set(policy.ACTIONS), "INVALID_ACTIONS", phase)
    rel = request["task_path"]
    task = within(pr, rel)
    body = text_file(task)
    require(body.startswith("---\n"), "UNSTRUCTURED_TASK", rel)
    keys = re.findall(r"^([\w-]+):", body.split("\n---", 1)[0], re.M)
    require(len(keys) == len(set(keys)), "DUPLICATE_TASK_KEY", rel)
    meta = frontmatter(body)
    _, records, _, warnings = portfolio.inventory(root, project)
    record = records.get(ident)
    require(record and record["kind"] == "task" and record["path"] == str(task)
            and record["project"] == project and owner(meta, "task", p) == project
            and meta.get("task_id") == ident, "TASK_NOT_UNIQUE_OR_WRONG_OWNER", ident)
    require(not any(w["code"] == "UNREADABLE_RECORD" and Path(w["path"]).parent == task.parent
                    for w in warnings), "TASK_INDEX_INCOMPLETE", rel)
    repos = request["repositories"]
    main = repos[0]
    for key, field in (("path", "repository_path"), ("branch", "branch"),
                       ("base_commit", "base_commit"), ("candidate_commit", "candidate_commit")):
        require(main[key] == meta.get(field), "TASK_BINDING_MISMATCH",
                {"field": field, "expected": main[key], "actual": meta.get(field)})
    require(len({r["path"] for r in repos}) == len(repos), "DUPLICATE_CHECKOUT", ident)
    blockers = defaultdict(list)
    views = [repository(r, phase, blockers) for r in repos]
    context = audit.context_check(root, project, selected=rel)
    recall(root, project, context)
    blockers["*"].extend(context["governance_blocking"])
    blockers["*"].extend(x for x in context["git"]["blocking"] if x != "dirty_worktree")
    if meta.get("status") == "ready_for_review" and meta.get("review_status") not in (
            "pending", "pass_with_conditions"):
        blockers["*"].append("invalid_review_state")
    if meta.get("status") in ("closed", "deferred", "blocked", "deployed"):
        blockers["*"].append("inactive_task")
    deps = portfolio.dependencies(root, project)
    row = next((r for r in deps["tasks"] if r["id"] == ident), {})
    for action in ("merge", "deploy"):
        blockers[action].extend(row.get("unresolved", []))
    conflicts = [c for c in deps["resource_conflicts"] if any(r["id"] == ident for r in c["tasks"])]
    card = within(pr, p["handoff"], allow_missing=True)
    pointers = {"registry": p.get("active_task"),
                "card": frontmatter(text_file(card)).get("task_path") if card.exists() else None}
    navigation = [{"source": k, "actual": v, "expected": rel, "severity": "notice"}
                  for k, v in pointers.items() if v != rel]
    effective = policy.resolve([(k, request.get("settings", {}).get(k, {}))
                                for k in ("global", "project", "task")], request.get("limits"))
    from scripts.driftlock import Project
    required = [rel]
    if meta.get("rework_of") in records:
        required.append(Path(records[meta["rework_of"]]["path"]).relative_to(pr).as_posix())
    reading = impact.reading(Project.load(pr), [rel], phase, required)
    for view in views:
        analysis = view["impact"] = impact.analyze(view)
        view["reading"] = impact.reading(Project.load(view["path"]),
            list(analysis["affected"]) or view.get("scope", []), phase, view.get("required", []))
        view["validation"] = policy.risks(view.get("risk", 2), effective["values"], bool(analysis["unknown"]))
        view["evidence"] = [impact.reuse(suite["inputs"], suite["result"],
            within(view["path"], suite["original"]).read_bytes(), view["head"],
            unknown=bool(analysis["unknown"]) or view["dirty"]) for suite in view.get("suites", [])]
    if sha(text_file(task)) != sha(body):
        fail("TASK_CHANGED", rel)
    actions = policy.decisions(request, effective, blockers, meta)
    return dict(state=actions[phase]["state"], phase=phase, generation=request["generation"],
                order=request["order"], task_sha256=sha(body), navigation=navigation,
                context=context, reading=reading, repositories=views, policy=effective, actions=actions,
                dependencies=row, conflicts=conflicts, global_state=global_result["state"],
                next_step=actions[phase]["next_step"])


def diagnose(root, project, script):
    try:
        report = audit.doctor(root, project, script)
    except GovernanceError as exc:
        report = dict(command="doctor", schema_version=1, state="blocked", error=exc.code, detail=str(exc))
    token = portfolio._window.set({})
    try:
        data = sys.stdin.read(1048577)
        require(len(data) <= 1048576, "FOCUS_TOO_LARGE", "max 1 MiB")
        request = json.loads(data, object_pairs_hook=unique_keys)
        view = check(root, project, request, report)
        view["indexes_built"] = len(portfolio._window.get())
    except (GovernanceError, KeyError, TypeError, ValueError, OSError, IndexError, AttributeError) as exc:
        view = dict(state="blocked", code=getattr(exc, "code", "INVALID_FOCUS"), detail=str(exc),
                    next_step="reconcile explicit order, project, task and checkout")
    finally:
        portfolio._window.reset(token)
    view.update(authorization_granted=False, observed_at=datetime.now(timezone.utc).isoformat())
    return {"focus": view, **report}
