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
    require(Path(repo.resolve(strict=True)) == repo and repo.is_absolute() and str(repo) == path, "NONCANONICAL_TREE", path)
    require(Path(git(repo, "rev-parse", "--show-toplevel").stdout.strip()) == repo,
            "WRONG_TREE", path)
    common = git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    require(str((repo / common).resolve()) == item["common_dir"], "WRONG_REPOSITORY", common)
    worktrees = git(repo, "worktree", "list", "--porcelain", "-z").stdout.split("\0")
    require(any(Path(v[9:]) == repo for v in worktrees if v.startswith("worktree ")), "UNREGISTERED_TREE", path)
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
    observed = item.get("last_observed_commit")
    relation = "unknown"
    if observed and re.fullmatch("[0-9a-f]{40}", observed):
        result = git(repo, "rev-list", "--left-right", "--count", observed+"..."+head, check=False)
        if result.returncode == 0:
            left, right = map(int, result.stdout.split())
            relation = "diverged" if left and right else "ahead" if right else "behind" if left else "same"
    dirty = bool(git(repo, "status", "--porcelain", "-uall").stdout)
    if phase not in ("develop", "test", "rework"):
        require(candidate == head and not dirty, "FREEZE_REQUIRED", path)
    if dirty:
        for action in ("review", "merge", "deploy"):
            blockers[action].append("dirty_worktree")
    return dict(item, last_observation_relation=relation, head=head, ahead=ahead, behind=behind, dirty=dirty)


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
    blockers["*"].extend(audit.task_lifecycle_blockers(meta))
    docs = global_result.get("checks", {}).get("documents", {})
    if docs.get("blocking"):
        errors = docs.get("blocking_errors", [])
        if errors and all(e.get("code") == "UNMANAGED_PROJECT" for e in errors):
            for action in ("review", "merge", "deploy", "migrate", "restore"):
                blockers[action].append("unmanaged_authority")
        else:
            blockers["*"].append("document_structure_unverified")
    if context.get("engineering_memory",{}).get("state") == "review_required":
        blockers["*"].append("mandatory_rules_unconfirmed")
    if meta.get("status") not in ("in_progress", "ready_for_review", "rework_required",
                                  "accepted", "accepted_pending_integration", "integrated",
                                  "ready_for_deploy", "integrated_pending_deploy"):
        blockers["*"].append("inactive_task")
    if meta.get("status") != "in_progress":
        blockers["develop"].append("not_in_progress")
    if meta.get("status") != "ready_for_review" or meta.get("candidate_state") != "frozen":
        blockers["review"].append("review_requires_frozen_submission")
    if meta.get("review_status") != "pass":
        blockers["merge"].append("review_unconfirmed")
        blockers["deploy"].append("review_unconfirmed")
    for action in ("deploy","migrate","restore"):
        if not request.get("target"):
            blockers[action].append("target_unverified")
    deps = portfolio.dependencies(root, project)
    row = next((r for r in deps["tasks"] if r["id"] == ident), {})
    linked = {}
    queue = [(ident, [])]
    while queue:
        name, chain = queue.pop()
        if name in linked:
            continue
        node = records.get(name)
        linked[name] = dict(chain=chain+[name], path=node["path"] if node else None)
        if node:
            for dep in portfolio.metadata_links(node, "depends_on", warnings):
                queue.append((dep, chain+[name]))
    for action in ("merge", "deploy", "migrate", "restore"):
        blockers[action].extend(row.get("unresolved", []))
        for name in linked.keys() - {ident}:
            item = records.get(name)
            if not item or not item["project"] or (item["kind"] == "task" and not portfolio.verified_terminal(item)):
                blockers[action].append("dependency_unverified:"+name)
    for action, needs in request.get("requires", {}).items():
        require(action in policy.ACTIONS and isinstance(needs, list), "INVALID_DEPENDENCY", action)
        for name in needs:
            if name not in records or not portfolio.verified_terminal(records[name]):
                blockers[action].append("dependency_unverified:"+name)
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
    for name in sorted(linked.keys() - {ident}):
        path = linked[name]["path"]
        if path and Path(path).is_relative_to(pr):
            required.append(Path(path).relative_to(pr).as_posix())
    projects = {pr: Project.load(pr)}
    reading = impact.reading(projects[pr], [rel], phase, required)
    for view in views:
        analysis = view["impact"] = impact.analyze(view)
        checkout = Path(view["path"])
        if checkout not in projects:
            projects[checkout] = Project.load(checkout)
        view["reading"] = impact.reading(projects[checkout],
            list(analysis["affected"]) or view.get("scope", []), phase, view.get("required", []))
        view["validation"] = policy.risks(view.get("risk", 2), effective["values"], bool(analysis["unknown"]))
        if "checks" in view:
            from .checks import select as check_plan
            view["check_plan"] = check_plan(view["checks"], view.get("risk", 2), bool(analysis["unknown"]))
        view["evidence"] = []
        for suite in view.get("suites", []):
            expected = dict(suite["inputs"], project=project, task=ident, repository=view["common_dir"])
            source = within(view["path"], suite["original"], allow_missing=True)
            original = source.read_bytes() if source.is_file() and source.stat().st_size <= 16777216 else None
            view["evidence"].append(impact.reuse(expected, suite["result"], original, view["head"],
                unknown=bool(analysis["unknown"]) or view["dirty"]))
        if repository(view, phase, blockers)["head"] != view["head"]:
            fail("INPUTS_CHANGED", view["path"])
    for source, refs in [(pr, reading)] + [(Path(v["path"]), v["reading"]) for v in views]:
        for ref in refs["required"]:
            if sha(text_file(within(source, ref["path"]))) != ref["sha256"]:
                fail("READING_CHANGED", ref["path"])
    if sha(text_file(task)) != sha(body):
        fail("TASK_CHANGED", rel)
    actions = policy.decisions(request, effective, blockers, meta)
    binding = dict(request,candidate=main.get("candidate_commit"))
    waivers = []
    for grant in request.get("grants", []):
        action = grant["action"]
        decision = policy.waiver(grant, binding, action, datetime.now(timezone.utc).timestamp())
        waivers.append(dict(action=action, id=grant.get("id"),
                            applicable=bool(decision and action not in request.get("deny", [])
                                            and not request.get("stopped") and phase==action
                                            and action in request["actions"] and actions[action]["state"]=="pass"),
                            consumed=False, counts_as_pass=False))
    return dict(state=actions[phase]["state"], phase=phase, generation=request["generation"],
                order=request["order"], task_sha256=sha(body), navigation=navigation,
                context=context, reading=reading, repositories=views, policy=effective, actions=actions,
                dependencies=row, dependency_chains=linked, conflicts=conflicts, global_state=global_result["state"],
                observations=dict(task={"source":str(task),"status":meta.get("status"),
                    "review":meta.get("review_status"),"candidate_state":meta.get("candidate_state"),
                    "release_gates":meta.get("release_gates_open")},
                    review_original="not_verified", deployment="not_observed",
                    business="not_verified", closure="not_inferred"),
                waivers=waivers, maintenance=impact.duplicates(views),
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


def concise(report):
    """Keep the machine report expandable without printing every static edge."""
    focus = report["focus"]
    if "context" not in focus:
        return focus
    context = focus["context"]
    memory = context.get("engineering_memory", {})
    return dict(project=context["project_id"], task=context["task_id"], phase=focus["phase"],
                state=focus["state"], global_state=report["state"], navigation=focus["navigation"],
                task_path=context["task_path"], status=context["status"], review=context["review_status"],
                required_rules=memory.get("required_rules", []), checks=memory.get("checks", []),
                sources=focus["reading"]["required"], expand=focus["reading"]["expand"],
                repositories=[dict(path=v["path"], branch=v["branch"], head=v["head"], dirty=v["dirty"],
                    required=v["reading"]["required"], changes=list(v["impact"]["changes"]),
                    affected=len(v["impact"]["affected"]), unknown=len(v["impact"]["unknown"]),
                    validation=v["validation"], evidence=v["evidence"]) for v in focus["repositories"]],
                waivers=focus["waivers"], conflicts=focus["conflicts"], restrictions={k:r["reasons"] for k,r in focus["actions"].items()
                                                          if r["reasons"]},
                next_step=focus["next_step"], authorization_granted=False,
                details="--format json for full checks, provenance and unresolved edges")
