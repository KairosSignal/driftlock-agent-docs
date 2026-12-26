"""Static evidence from a checkout. Never import the inspected project."""
import ast
from collections import defaultdict, deque
import fnmatch
from pathlib import Path
import re

from .common import GovernanceError, fail, git, sha, text_file, within
from .policy import fingerprint


def changes(repo, base, head):
    sources = defaultdict(list)
    for label, refs in (("committed", [base, head]), ("staged", ["--cached", head]),
                        ("working", []), ("untracked", None)):
        cmd = (["ls-files", "--others", "--exclude-standard", "-z"] if refs is None else
               ["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", *refs, "--"])
        for path in git(repo, *cmd).stdout.split("\0"):
            if path:
                sources[path].append(label)
    return dict(sources)


def imports(source, name, modules, version, unknown):
    def issue(node, reason):
        unknown.append(dict(path=name, version=version, line=node.lineno, reason=reason))

    initializers = set()

    def edge(node, module, kind):
        # Importing a child also executes each enclosing package initializer.
        # Keep those edges even when the leaf is external or has been removed.
        if kind in ("import", "from"):
            parent = module.rpartition(".")[0]
            while parent:
                path = modules.get(parent, "")
                if (path.endswith("/__init__.py") and path != name
                        and (node, parent) not in initializers):
                    initializers.add((node, parent))
                    yield dict(source=name, target=path, line=node.lineno, kind="package_init",
                               version=version, basis=parent)
                parent = parent.rpartition(".")[0]
        if module in modules:
            yield dict(source=name, target=modules[module], line=node.lineno, kind=kind,
                       version=version, basis=module)

    tree = ast.parse(source)
    aliases = {}
    dynamic = {"exec", "eval", "__import__", "getattr", "import_module", "load_plugin"}
    loaders = {"import_module", "__import__"}
    forwards = defaultdict(set)
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.Try)) and any(
                isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(node)):
            issue(node, "conditional import")
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name] = alias.name
                yield from edge(node, alias.name, "import")
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                package = name.split("/")[:-node.level]
                module = ".".join(package + ([module] if module else []))
            yield from edge(node, module, "from")
            for alias in node.names:
                if alias.name == "*":
                    issue(node, "wildcard")
                child = (module + "." + alias.name).strip(".")
                local = alias.asname or alias.name
                aliases[local] = child if child in modules else module
                if child in ("importlib.import_module", "builtins.__import__"):
                    dynamic.add(local)
                    loaders.add(local)
                    # This binding may be exported without a call in this module.
                    issue(node, "dynamic loader binding")
                yield from edge(node, child, "import")
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(node.value, (ast.Name, ast.Attribute)):
                source_name = node.value.id if isinstance(node.value, ast.Name) else node.value.attr
                forwards[source_name].update(t.id for t in targets if isinstance(t, ast.Name))
    # Treat possible aliases conservatively even across conditional assignments.
    pending = list(dynamic)
    while pending:
        for local in forwards.get(pending.pop(), ()):
            if local not in dynamic:
                dynamic.add(local)
                pending.append(local)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            # A loader can escape as a callback, return value or module attribute.
            ref = node.id if isinstance(node, ast.Name) else node.attr
            if ref in loaders:
                issue(node, "dynamic dispatch")
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        short = getattr(func, "id", getattr(func, "attr", ""))
        if short in dynamic and short not in loaders:
            issue(node, "dynamic dispatch")
        if short in {"execute", "executemany", "executescript"}:
            issue(node, "verify SQL ownership and write effects")
        root = func.value if isinstance(func, ast.Attribute) else func
        if isinstance(root, ast.Name) and root.id in aliases:
            yield from edge(node, aliases[root.id], "call:" + short)


def analyze(view):
    repo, base, head = Path(view["path"]), view["base_commit"], view["head"]
    changed = changes(repo, base, head)
    paths = set(git(repo, "ls-files", "-z").stdout.split("\0")) | set(changed)
    modules, unknown, edges, hashes = {}, [], [], {}
    for path in sorted(paths):
        if path.endswith(".py"):
            module = path[:-3].replace("/", ".").removesuffix(".__init__")
            if module in modules:
                unknown.append(dict(path=path, reason="ambiguous module"))
            modules[module] = path
        elif path in changed and not path.endswith((".md", ".css", ".txt")):
            unknown.append(dict(path=path, reason="non-Python boundary"))
    if len(modules) > 3000:
        unknown.append(dict(reason="module limit"))
    unsupported = [p for p in sorted(paths) if p.endswith((".js",".ts",".tsx",".java",".go",".rs",".sql"))]
    if unsupported and any(p.endswith(".py") for p in changed):
        unknown.append(dict(reason="cross-language consumers not inferred", count=len(unsupported),
                            samples=unsupported[:8]))
    for name in sorted(modules.values())[:3000] if changed else ():
        for version in (["base", "current"] if name in changed else ["current"]):
            try:
                if version == "base":
                    size = git(repo, "cat-file", "-s", base + ":" + name, check=False)
                    if size.returncode:
                        continue
                    if int(size.stdout) > 1048576:
                        raise ValueError("size limit")
                    source = git(repo, "cat-file", "blob", base + ":" + name).stdout
                else:
                    path = within(repo, name, allow_missing=True)
                    if not path.exists():
                        continue
                    source = text_file(path, limit=1048576)
                hashes[version+":"+name] = sha(source)
                edges.extend(imports(source, name, modules, version, unknown))
            except (GovernanceError, SyntaxError, ValueError, RecursionError, UnicodeError) as exc:
                unknown.append(dict(path=name, version=version, reason=type(exc).__name__))
    for contract, group in view.get("contracts", {}).items():
        if not isinstance(group, list) or not group:
            fail("INVALID_CONTRACT", contract)
        for name in group:
            for target in group:
                if name != target:
                    edges.append(dict(source=name, target=target, basis=contract, kind="declared"))
    incoming = defaultdict(set)
    for e in edges:
        incoming[e["target"]].add(e["source"])
    queue = deque(sorted(changed))
    chain = dict.fromkeys(changed)
    while queue:
        target = queue.popleft()
        for caller in sorted(incoming[target]):
            if caller not in chain:
                chain[caller] = target
                queue.append(caller)
    relevant = [e for e in edges if e["source"] in chain]
    if (changes(repo, base, head) != changed or git(repo, "rev-parse", "HEAD").stdout.strip() != head
            or any(sha(text_file(within(repo, k[8:]))) != v
                   for k, v in hashes.items() if k.startswith("current:"))):
        fail("INPUTS_CHANGED", "recompute impact")
    return dict(changes=changed, affected=chain, edges=relevant,
                modules={k[8:]: v for k,v in hashes.items() if k.startswith("current:")},
                tests=sorted(x for x in chain if x.startswith("tests/")),
                unknown=unknown, completeness="static lower bound", sources_sha256=fingerprint(hashes))


def reading(project, paths, phase, required=()):
    """The optional display budget never discards a mandatory input."""
    root = project.root
    selected, optional = {}, {}
    def local(doc):
        path = Path(doc.relpath)
        return (path.parts[0] not in ("examples", "fixtures", "tests", "archive")
                and not any((root / parent / ".git").exists() for parent in path.parents if parent.parts))

    entries = [d for d in project.document_list if local(d) and d.level == 0
               and d.role == "project_entry" and d.lifecycle == "active"]
    if len(entries) > 1:
        fail("AMBIGUOUS_ENTRY", str(root))
    entry = entries[0] if entries else None
    if entry:
        for name in [entry.relpath, *entry.startup]:
            selected[name] = "startup"
    elif (root / "AGENTS.md").is_file():
        selected["AGENTS.md"] = "local rules"
    startup_chars = sum(len(text_file(within(root, path))) for path in selected)
    if entry:
        for edge in entry.meta.get("children", []):
            status = project.documents.get(edge.get("id"))
            if (edge.get("propagation") == "status_only" and status and status.lifecycle == "active"
                    and status.role == "status"):
                selected.setdefault(status.relpath, "check applicable status and open gates")
    for name in required:
        selected[name] = "task or phase requirement"
    for doc in project.document_list if entry else ():
        if doc.lifecycle != "active" or not local(doc):
            continue
        hints = doc.meta.get("read_when", {}).get("any", [])
        if any(fnmatch.fnmatchcase(path, pattern) or Path(path).match(pattern)
               for path in paths for pattern in doc.watch_paths):
            selected[doc.relpath] = "watch_paths"
        elif any(h == phase or h in paths for h in hints):
            selected[doc.relpath] = "read_when"
        elif hints:
            optional[doc.relpath] = hints
    queue = deque(d for d in project.document_list if d.relpath in selected)
    while queue:
        for dep in queue.popleft().depends_on:
            target = project.documents.get(dep.get("id"))
            if target and target.relpath not in selected and dep.get("propagation") != "link_only":
                selected[target.relpath] = "dependency"
                queue.append(target)
    refs, total = [], 0
    for name, why in selected.items():
        body = text_file(within(root, name))
        total += len(body)
        refs.append(dict(path=name, reason=why, sha256=sha(body), characters=len(body)))
    budget = entry.startup_budget if entry else {}
    return dict(required=refs, startup_characters=startup_chars, optional={k:v for k,v in optional.items() if k not in selected},
                characters=total, expand=total > budget.get("max_characters", total)
                or len(refs) > budget.get("max_files", len(refs)))


INPUTS = {"project", "task", "repository", "target", "command", "selection", "test_body",
          "dependencies", "tools", "platform", "rules", "fixtures", "configuration", "database"}


def reuse(expected, evidence, original, candidate, *, unknown=False):
    """Caller provides authenticated original bytes and current inputs for one suite."""
    prior = evidence.get("inputs", {})
    reasons = [key for key in sorted(INPUTS | set(expected) | set(prior))
               if not expected.get(key) or expected[key] != prior.get(key)]
    if (not original or sha(original) != evidence.get("sha256") or
            evidence.get("inputs_sha256") != fingerprint(prior)):
        reasons.append("original_or_manifest")
    if (evidence.get("kind") not in ("test", "build") or not evidence.get("executor")
            or type(evidence.get("exit")) is not int or evidence["exit"] != 0
            or type(evidence.get("passed")) is not int or evidence["passed"] <= 0
            or evidence.get("failed") != 0 or evidence.get("skipped") != 0
            or evidence.get("valid") is not True):
        reasons.append("incomplete_or_invalid_result")
    source = evidence.get("candidate", "")
    if not re.fullmatch("[0-9a-f]{40}", source) or not re.fullmatch("[0-9a-f]{40}", candidate or ""):
        reasons.append("candidate")
    if unknown or (source != candidate and evidence.get("independent") is not True):
        reasons.append("dependency_scope_unproven")
    return dict(reusable=not reasons, reasons=reasons, source=source, inputs_sha256=fingerprint(expected))


def duplicates(views):
    """Flag identical changed modules, including known users, without inferring removability."""
    hits = defaultdict(list)
    for view in views:
        graph = view["impact"]
        for path,digest in graph["modules"].items():
            if digest == sha(b""):
                continue
            hits[digest].append(dict(root=view["path"],path=path,changed=path in graph["changes"],
                                    known_users=sorted({e["source"] for e in graph["edges"]
                                                       if e["target"] == path})))
    return [dict(sha256=digest,locations=locations,
                 recommendation="check entry points and ownership before consolidating",safe_to_remove=False)
            for digest,locations in sorted(hits.items())
            if len(locations)>1 and any(x["changed"] for x in locations)]
