"""Opt-in, bounded deterministic checks in disposable checkouts of a pinned commit."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

from . import impact, policy
from .common import GovernanceError, git, read_json, sha, within
from .locks import resources
from .policy import fingerprint

TOOLS = {"pytest":"pytest", "hypothesis":"pytest", "mypy":"mypy", "mutmut":"mutmut", "tlc":"java"}
DEFAULTS = dict(parallel=1, timeout=120, max_mb=2048, cpu=90, file_mb=16, intensity=50)
OPTIONS = {"mode", "args", "inputs", "resources", "after", "min_risk", "max_risk",
           "executable", "jar", "profile", "config", "cause", "workers"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value, low, high):
    require(type(value) is int and low <= value <= high, "invalid numeric limit")
    return value


def select(layers, risk, unknown=False):
    """Resolve authenticated deltas. Missing tools stay off. Validate the entire DAG."""
    level = policy.risks(risk, policy.DEFAULTS, unknown)
    defaults, tools = DEFAULTS.copy(), {}
    require(layers.keys() <= {"global","project","task"}, "unknown layer")
    for layer in ("global","project","task"):
        override = layers.get(layer, {})
        require(override.keys() <= DEFAULTS.keys() | {"tools"}, "unknown setting")
        for k in DEFAULTS.keys() & override.keys():
            defaults[k] = number(override[k],1,32 if k=="parallel" else 1000000)
        for name, opts in override.get("tools",{}).items():
            require(name in TOOLS and opts.keys() <= OPTIONS | (DEFAULTS.keys()-{"parallel"}),
                    "unknown tool option")
            tools.setdefault(name,{}).update(opts)
    for name, opts in tools.items():
        for k in DEFAULTS.keys()-{"parallel"}:
            number(opts.setdefault(k,defaults[k]),1,1000000)
        for k in ("args","inputs","resources","after"):
            seq = opts.setdefault(k,[])
            require(isinstance(seq,list) and all(isinstance(x,str) and x for x in seq), k)
        mode = opts.setdefault("mode","off")
        require(mode in ("required","advisory","off"), "invalid mode")
        lo = number(opts.get("min_risk",0),0,4)
        hi = number(opts.get("max_risk",4),lo,4)
        number(opts.setdefault("workers",1),1,defaults["parallel"])
        opts["reason"] = "off" if mode=="off" else "" if lo <= risk <= hi else "risk"
    selected = {k for k,v in tools.items() if not v["reason"]}
    done = set()
    while done != selected:
        ready = {k for k in selected-done if set(tools[k]["after"]) <= done}
        require(ready, "missing, disabled or cyclic prerequisite")
        done.update(ready)
    return dict(tools=tools, parallel=defaults["parallel"], risk=level)


def command(name, opts):
    binary = shutil.which(opts.get("executable", TOOLS[name]))
    if not binary:
        raise FileNotFoundError(TOOLS[name])
    argv = [os.path.abspath(binary)]
    versions = [sha(Path(binary).read_bytes())]
    if name in ("pytest","hypothesis"):
        argv += ["-q","--disable-warnings","-ra","--color=no"]
        if name=="hypothesis":
            argv += ["--hypothesis-show-statistics","--hypothesis-profile="+opts.get("profile","default")]
    elif name=="tlc":
        jar = Path(opts["jar"])
        require(jar.is_absolute(), "absolute TLA tools jar required")
        versions.append(sha(jar.read_bytes()))
        argv += ["-XX:+UseParallelGC","-Xmx512m","-cp",str(jar),"tlc2.TLC",
                 "-workers",str(opts["workers"]),"-metadir","states"]
    elif name=="mutmut":
        argv += ["run","--max-children",str(opts["workers"])]
    return argv + opts["args"], versions


def execute(argv, cwd, opts, logfile):
    """No shell, inherited credentials or parent database. Bound each POSIX test process."""
    env = dict(PATH=os.environ["PATH"], HOME=str(cwd.parent), TMPDIR=str(cwd.parent),
               LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
               DRIFTLOCK_INTENSITY=str(opts["intensity"]), DRIFTLOCK_ISOLATED_ROOT=str(cwd.parent))
    limits = ["/usr/bin/prlimit", "--as="+str(opts["max_mb"]<<20), "--cpu="+str(opts["cpu"]),
              "--fsize="+str(opts["file_mb"]<<20), "--core=0", "--"]
    with logfile.open("xb") as out:
        proc = subprocess.Popen(limits+argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=out,
                                stderr=subprocess.STDOUT,start_new_session=True)
        try:
            return proc.wait(timeout=opts["timeout"])
        except subprocess.TimeoutExpired:
            return None
        finally:
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()


def property_count(text):
    """Count completed property nodes, excluding plain tests in a mixed pytest run."""
    sections = re.split(r"(?m)^=+ Hypothesis Statistics =+[ \t]*$", text)
    if len(sections) != 2:
        return 0
    nodes = set()
    current = None
    phase = passed = False
    for line in sections[1].splitlines():
        if re.fullmatch(r"\S.*::.+:", line):
            if current or line in nodes:
                return 0
            current = line
            phase = passed = False
        elif current and re.fullmatch(r"  - during (generate|reuse) phase \(.+\):", line):
            phase = True
        elif cases := re.fullmatch(r"    - (\d+) passing, (\d+) failing, and \d+ invalid test cases", line):
            if not phase or int(cases[2]):
                return 0
            passed |= int(cases[1]) > 0
            phase = False
        elif line.startswith("  - Stopped because "):
            if not current or not passed or phase:
                return 0
            nodes.add(current)
            current = None
        elif re.match(r"^(?:=+ )?\d+ passed\b", line):
            return len(nodes) if not current else 0
    return 0


def result(name, text, code):
    if code is None:
        return "timeout", 0
    if code:
        return "failed", 0
    if name in ("pytest","hypothesis"):
        count = re.search(r"\b(\d+) passed\b",text)
        if not count or int(count[1])==0 or re.search(r"\b\d+ (skipped|deselected|xfailed|xpassed|errors?|failed)\b",text):
            return "incomplete", 0
        if name == "hypothesis":
            verified = property_count(text)
            if not 0 < verified <= int(count[1]):
                return "incomplete", 0
            return "passed", verified
        return "passed", int(count[1])
    if name=="mypy" and not re.search(r"Success: no issues found in [1-9]\d* source files?",text):
        return "incomplete", 0
    if name=="tlc" and "Model checking completed. No error has been found" not in text:
        return "incomplete", 0
    if name=="mutmut":
        clean = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", text)
        scores = [line for line in clean.splitlines() if "🎉" in line and "🙁" in line]
        if not scores:
            return "incomplete", 0
        totals = re.findall(r"([🎉🫥⏰🤔🙁🔇🧙])\s*(\d+)",scores[-1])
        killed = int(dict(totals).get("🎉",0))
        if not killed or any(int(n) for emoji,n in totals if emoji!="🎉"):
            return "incomplete", 0
        return "passed", killed
    return "passed", 1


def one(name, opts, context, parents):
    root, conf, out, head, analysis = context
    start = time.monotonic()
    log = out/(name+"-"+uuid.uuid4().hex+".log")
    try:
        argv, versions = command(name,opts)
        # Only an explicitly complete input set can survive a commit change.
        inputs = sorted(set(opts["inputs"]))
        if inputs:
            # Shared fixture and runner settings always participate in the key.
            files = git(root,"ls-files","-z").stdout.split("\0")
            inputs = sorted(set(inputs) | {x for x in files if Path(x).name in
                {"conftest.py","pyproject.toml","setup.cfg","pytest.ini","tox.ini","mypy.ini","uv.lock"}})
        for path in inputs:
            require(within(root,path).is_file(), "expected file input")
        listing = git(root,"--literal-pathspecs","ls-tree","-r","-z",head,"--",*inputs).stdout
        require(not inputs or len(listing.rstrip("\0").split("\0"))==len(set(inputs)),
                "expected tracked inputs")
        closure = sha(listing)
        expected = dict(project=conf["project"],task=conf["task"],repository=str(root),
            target=conf.get("target","isolated"),command=argv,selection=name,test_body=closure,
            dependencies=fingerprint([closure,parents]),tools=versions,
            platform=[platform.platform(),sys.version,conf["environment"]],
            rules=fingerprint([sha(Path(module.__file__).read_bytes()) for module in (impact,policy,sys.modules[__name__])]),
            fixtures=conf.get("fixtures","disposable"),database=conf.get("database","private-only"),
            configuration=fingerprint([conf["risk"],opts]))
        key = fingerprint(expected)
        manifest = out/(key+".json")
        if manifest.is_file() and not manifest.is_symlink():
            try:
                old = read_json(manifest)
                original = within(out,old["file"])
                body = original.read_bytes()
                uncertain = bool(analysis["unknown"])
                if old.get("candidate")!=head and inputs:
                    # Evaluate against the actual evidence source even if the caller moved its base.
                    prior = old["candidate"]
                    require(re.fullmatch("[0-9a-f]{40}",prior),"invalid evidence commit")
                    delta = impact.analyze(dict(path=root,base_commit=prior,head=head))
                    uncertain |= bool(delta["unknown"] or set(inputs).intersection(delta["affected"]))
                reuse = impact.reuse(expected,old,body,head,unknown=uncertain)
                if (reuse["reusable"] and old["executor"] == name and
                        result(name,body.decode(errors="replace"),old["exit"]) == ("passed",old["passed"])):
                    return dict(state="reused",source=old["candidate"],passed=old["passed"],log=str(original),
                                sha256=old["sha256"],inputs=key,seconds=time.monotonic()-start)
            except (OSError,ValueError,KeyError,TypeError,GovernanceError):
                pass  # Incomplete or damaged evidence is a cache miss.
        with tempfile.TemporaryDirectory(prefix="check-",dir=out) as tmp:
            work = Path(tmp)/"work"
            git(root,"clone","--quiet","--no-hardlinks","--no-checkout","--",str(root),str(work))
            git(work,"checkout","--quiet","--detach",head)
            require(git(work,"rev-parse","HEAD").stdout.strip()==head,"wrong clone")
            if name=="mutmut" and opts.get("config"):
                require(not (work/"setup.cfg").exists(), "existing mutation configuration")
                (work/"setup.cfg").write_text(opts["config"],encoding="utf-8")
            code = execute(argv,work,opts,log)
        body = log.read_bytes()
        text = body.decode(errors="replace")
        state, count = result(name,text,code)
        record = dict(kind="test",inputs=expected,inputs_sha256=key,candidate=head,independent=bool(inputs),
                      executor=name,exit=code,passed=count,failed=int(state!="passed"),skipped=0,
                      valid=state=="passed",file=log.name,sha256=sha(body))
        target = manifest if record["valid"] else log.with_suffix(".json")
        temp = log.with_suffix(".tmp")
        temp.write_text(json.dumps(record,sort_keys=True))
        os.replace(temp,target)
        lines = [x.strip() for x in text.splitlines() if x.strip()]
        cause = next((x for x in lines if re.search(r"(^E[: ]|error:|Error:|FAILED )",x)),None)
        return dict(state=state,exit=code,passed=count,inputs=key,sha256=record["sha256"],
                    log=str(log),seconds=time.monotonic()-start,
                    cause=opts.get("cause") or cause or (lines[-1][:300] if lines else state))
    except (OSError,ValueError,KeyError,GovernanceError) as exc:
        return dict(state="unavailable",cause=str(exc),seconds=time.monotonic()-start)


def run(root, conf, out):
    """Run trusted project tests only. The caller supplies private evidence and resource roots."""
    root, out = Path(root).resolve(), Path(out).resolve()
    require(sys.platform.startswith("linux") and not out.is_relative_to(root), "use a separate Linux evidence root")
    require(conf["environment"] and conf["project"] and conf["task"], "missing binding")
    require(git(root,"rev-parse","--show-toplevel").stdout.strip()==str(root),"wrong root")
    head = git(root,"rev-parse","HEAD").stdout.strip()
    def stable():
        require(not git(root,"status","--porcelain","--untracked-files=all").stdout
                and git(root,"rev-parse","HEAD").stdout.strip()==head,"candidate moved or dirty")
    stable()
    base = conf.get("base",head)
    require(re.fullmatch("[0-9a-f]{40}",base),"expected full base commit")
    analysis = impact.analyze(dict(path=root,base_commit=base,head=head))
    plan = select(conf["layers"],conf["risk"],bool(analysis["unknown"]))
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    tools = plan["tools"]
    results = {k:dict(state="skipped",reason=v["reason"]) for k,v in tools.items() if v["reason"]}
    todo = set(tools)-results.keys()
    running, busy, peak = {}, set(), 0
    success = {"passed","reused"}
    def invoke(k, opt, deps):
        claims = [(("check",x),"write") for x in opt["resources"]]
        try:
            with resources(conf.get("locks",out),claims,dict(task=conf["task"],tool=k),timeout=0):
                return one(k,opt,(root,conf,out,head,analysis),deps)
        except GovernanceError as exc:
            return dict(state="blocked",cause=str(exc))
    with ThreadPoolExecutor(max_workers=plan["parallel"]) as pool:
        while todo or running:
            for k in sorted(todo):
                opts = tools[k]
                after = opts["after"]
                if not set(after) <= results.keys() or busy.intersection(opts["resources"]):
                    continue
                if any(results[p]["state"] not in success for p in after):
                    results[k] = dict(state="blocked",cause="prerequisite "+str(after))
                else:
                    if opts["workers"]+sum(tools[p]["workers"] for p in running.values()) > plan["parallel"]:
                        continue
                    busy.update(opts["resources"])
                    deps = [(results[p]["inputs"],results[p]["sha256"]) for p in after]
                    running[pool.submit(invoke,k,opts,deps)] = k
                    peak = max(peak,len(running))
                todo.remove(k)
            if running:
                for future in wait(running,return_when=FIRST_COMPLETED)[0]:
                    k = running.pop(future)
                    busy.difference_update(tools[k]["resources"])
                    results[k] = future.result()
    stable()
    causes = {}
    ok = True
    for k,row in sorted(results.items()):
        if row["state"] not in success and not tools[k]["reason"]:
            causes.setdefault(row["cause"],[]).append(k)
            if tools[k]["mode"]=="required":
                ok = False
    return dict(ok=ok,candidate=head,results=results,causes=causes,peak=peak,risk=plan["risk"],
                affected=analysis["tests"],unknown=analysis["unknown"])
