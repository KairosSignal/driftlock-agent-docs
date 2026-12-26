"""End-to-end opt-in diagnostics on real, temporary repositories."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CLI = ROOT / "scripts/driftlock.py"


class FocusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "dev")
        (self.repo / "worker.py").write_text("def act(): pass\n")
        (self.repo / "reader.py").write_text("from worker import act as run\nrun()\n")
        self.commit()
        self.base = self.git("rev-parse", "HEAD")
        (self.root / ".driftlock").mkdir()
        (self.root / "tasks").mkdir()
        self.projects = [{"id": name, "task_prefix": name.upper(), "remote_policy": "local_only",
                          "active_task": "tasks/old.md"} for name in ("lab7", "ops")]
        (self.root / ".driftlock/projects.json").write_text(json.dumps(
            {"schema_version": 1, "projects": self.projects}))
        (self.root / "CURRENT_HANDOFF.md").write_text("---\ntask_path: tasks/old.md\n---\n")
        self.request = dict(project="lab7", task="LAB7-TASK-00001", task_path="tasks/new.md",
                            phase="develop", generation=1, order="d"*64, actions=["develop", "test"],
                            repositories=[dict(path=str(self.repo), common_dir=str(self.repo/".git"),
                                               branch="dev", base_commit=self.base, candidate_commit=None)])
        self.task = self.root / "tasks/new.md"
        self.task.write_text(f"""---
task_id: LAB7-TASK-00001
current_project: lab7
task_contract_version: 2
repository_path: {self.repo}
branch: dev
base_commit: {self.base}
status: in_progress
review_status: not_started
merge_allowed: false
deploy_allowed: false
---
""")
        (self.root / "tasks/old.md").write_text(self.task.read_text().replace("00001", "00002"))

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "fixture")

    def invoke(self, request=None):
        proc = subprocess.run([sys.executable, "-B", str(CLI), "doctor", "check", str(self.root),
                               "--project", "lab7", "--focus", "-", "--format", "json"],
                              input=json.dumps(request or self.request), text=True, capture_output=True)
        self.assertIn(proc.returncode, [0, 1, 2], proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("focus", data, str(data)[:300])
        return data["focus"]

    def test_checks_are_planned_but_never_executed_by_focus(self):
        repo=self.request["repositories"][0]
        repo["checks"]={"project":{"tools":{"pytest":{"mode":"required","min_risk":1},
                                           "tlc":{"mode":"advisory","min_risk":4}}}}
        result=self.invoke()["repositories"][0]["check_plan"]
        self.assertEqual(result["tools"]["pytest"]["reason"],"")
        self.assertEqual(result["tools"]["tlc"]["reason"],"risk")
        self.assertNotIn("results",result)
        repo["checks"]["task"]={"parallel":0}
        self.assertEqual(self.invoke()["state"],"blocked")

    def test_two_wrong_pointers_and_local_denial(self):
        result = self.invoke()
        self.assertEqual(result["context"]["task_id"], self.request["task"])
        self.assertEqual(result["actions"]["test"]["state"], "pass")
        self.assertEqual(result["actions"]["deploy"]["state"], "blocked")
        self.assertEqual(len(result["navigation"]), 2)
        self.assertFalse(result["authorization_granted"])

    def test_package_initializers_propagate_to_consumers(self):
        for path in ("pkg/__init__.py", "pkg/sub/__init__.py", "pkg/sub/worker.py"):
            file = self.repo / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("# module\n")
        (self.repo/"consumer.py").write_text("import pkg.sub.worker as impl\n")
        (self.repo/"reader.py").write_text("from pkg.sub import worker\n")
        (self.repo/"pkg/relative.py").write_text("from .sub.worker import run\n")
        self.commit()
        base = self.git("rev-parse", "HEAD")
        self.task.write_text(self.task.read_text().replace(self.base,base))
        self.request["repositories"][0]["base_commit"] = base
        for path in ("pkg/__init__.py","pkg/sub/__init__.py"):
            with self.subTest(path=path):
                (self.repo/path).write_text("version = 2\n")
                graph = self.invoke()["repositories"][0]["impact"]
                self.assertTrue({"consumer.py","reader.py","pkg/relative.py"} <= graph["affected"].keys())
                self.assertFalse(graph["unknown"])
                (self.repo/path).write_text("# module\n")

    def test_aliased_dynamic_import_is_unknown(self):
        for source in ("from importlib import import_module as load\nload('pkg.sub')",
                       "import importlib as lib\nlib.import_module(name)",
                       "import importlib as lib\nload = lib.import_module\nload(name)",
                       "from importlib import import_module as load\nrun = load\nrun(name)",
                       "from builtins import __import__ as load\nload(name)"):
            with self.subTest(source=source):
                (self.repo/"plugin.py").write_text(source+"\n")
                repo = self.invoke()["repositories"][0]
                self.assertTrue(any(u["reason"]=="dynamic dispatch" for u in repo["impact"]["unknown"]))
                self.assertTrue(repo["validation"]["investigate"])
                self.assertEqual(repo["validation"]["tests"], "regression")

    def test_dynamic_loader_callbacks_and_exports_prevent_narrowing(self):
        package = self.repo/"pkg"
        package.mkdir()
        init = package/"__init__.py"
        (self.repo/"tests").mkdir()
        cases = [
            ("", "from importlib import import_module as load\nlist(map(load, ['pkg']))"),
            ("", "import importlib as lib\nlist(map(lib.import_module, ['pkg']))"),
            ("", "def build(): return __import__"),
            ("from importlib import import_module as load", "from bridge import load\nload('pkg')"),
            ("from builtins import __import__ as resolve", "import bridge\nbridge.resolve('pkg')"),
            ("import importlib as lib\nload = lib.import_module", "from bridge import load as get\nget('pkg')"),
            ("def load(x): return x", "from bridge import load\nlist(map(load, ['pkg']))"),
        ]
        for bridge, consumer in cases:
            with self.subTest(bridge=bridge, consumer=consumer):
                init.write_text("version = 1\n")
                (self.repo/"bridge.py").write_text(bridge+"\n")
                (self.repo/"tests/test_user.py").write_text(consumer+"\n")
                self.commit()
                head = self.git("rev-parse","HEAD")
                self.task.write_text(self.task.read_text().replace(self.base,head))
                self.base = head
                self.request["repositories"][0].update(base_commit=head, risk=1)
                init.write_text("version = 2\n")
                view = self.invoke()["repositories"][0]
                self.assertEqual(set(view["impact"]["changes"]), {"pkg/__init__.py"})
                validation = view["validation"]
                if bridge.startswith("def load"):
                    self.assertEqual(validation["tests"], "targeted")
                    self.assertFalse(view["impact"]["unknown"])
                else:
                    self.assertTrue(view["impact"]["unknown"])
                    self.assertTrue(validation["investigate"])
                    self.assertEqual(validation["tests"], "regression")

    def test_wrong_binding(self):
        for k, v in [("branch","other"), ("base_commit","0"*40), ("common_dir",str(self.root)),
                     ("candidate_commit",self.base)]:
            with self.subTest(k):
                req = dict(self.request, repositories=[dict(self.request["repositories"][0], **{k:v})])
                self.assertEqual(self.invoke(req)["state"], "blocked")
        self.task.write_text(self.task.read_text().replace("lab7", "ops"))
        self.assertEqual(self.invoke()["state"], "blocked")

    def test_duplicate_and_rework(self):
        duplicate = self.task.with_name("duplicate.md")
        shutil.copyfile(self.task, duplicate)
        self.assertEqual(self.invoke()["state"], "blocked")
        duplicate.unlink()
        self.task.write_text(self.task.read_text().replace("00001", "00001-R1\nrework_of: LAB7-TASK-00001"))
        self.request["task"] += "-R1"
        self.assertEqual(self.invoke()["state"], "blocked")

    def test_example_is_not_a_project_map(self):
        shutil.copytree(ROOT/"examples/demo-project",self.repo/"examples/demo")
        result = self.invoke()
        self.assertEqual(result["repositories"][0]["reading"]["required"], [])

    def test_dirty_graph(self):
        (self.repo/"worker.py").unlink()
        (self.repo/"plugin.py").write_text("getattr(module, name)()\n")
        result = self.invoke()
        self.assertEqual(result["actions"]["develop"]["state"], "pass")
        impact = result["repositories"][0]["impact"]
        self.assertIn("reader.py", impact["affected"])
        self.assertTrue(impact["unknown"])

    def test_dependency_is_local_to_actions(self):
        extra = self.task.with_name("other.md")
        extra.write_text(self.task.read_text().replace("00001", "00003").replace("lab7", "ops"))
        self.assertEqual(self.invoke()["actions"]["test"]["state"], "pass")
        self.task.write_text(self.task.read_text().replace("branch: dev", "depends_on: LAB7-TASK-00003\nbranch: dev"))
        data = self.invoke(dict(self.request, requires={"test":["LAB7-TASK-00003"]}))
        self.assertEqual(data["dependency_chains"]["LAB7-TASK-00003"]["chain"],
                         ["LAB7-TASK-00001","LAB7-TASK-00003"])
        self.assertEqual(data["actions"]["test"]["state"], "blocked")
        self.assertEqual(data["actions"]["develop"]["state"], "pass")

    def test_unknown_edges_and_duplicate_consumers(self):
        (self.repo/"client.ts").write_text("import worker from './worker'")
        self.commit()
        self.request["repositories"][0]["base_commit"] = self.git("rev-parse","HEAD")
        self.task.write_text(self.task.read_text().replace(self.base,self.git("rev-parse","HEAD")))
        (self.repo/"worker_copy.py").write_bytes((self.repo/"worker.py").read_bytes())
        data = self.invoke()
        self.assertFalse(data["maintenance"][0]["safe_to_remove"])
        self.assertTrue(data["repositories"][0]["validation"]["investigate"])

    def test_structural_identity_blocks_review_not_navigation(self):
        self.task.write_text(self.task.read_text().replace("in_progress","ready_for_review"))
        self.assertIn("ready_review_verdict_conflict",self.invoke()["actions"]["review"]["reasons"])

    def test_runtime_scripts_and_unknown_extension(self):
        from driftlock_next.skill_install import status
        target = self.root / "skill"
        shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns(".git"))
        self.assertTrue(status(ROOT, target)["installed_matches_source"])
        (target/"scripts/review_session.py").unlink()
        (target/"scripts/addon.bin").write_bytes(b"?")
        report = status(ROOT, target)
        self.assertIn("scripts/review_session.py", report["missing"])
        self.assertIn("scripts/addon.bin", report["unexpected"])


class DecisionTests(unittest.TestCase):
    def test_policy_caps_precedence_and_scope(self):
        from driftlock_next.policy import resolve, decisions, risks
        cfg = resolve([("global", {"review":"risk"}), ("project", {"review":"required"}),
                       ("task", {"parallel":3, "release":"typo"})], {"parallel":2})
        self.assertEqual(cfg["values"]["parallel"], 2)
        self.assertTrue(risks(0, cfg["values"])["review_required"])
        self.assertEqual(risks(1, cfg["values"], True)["tests"], "regression")
        d = decisions({"actions":["test", "deploy"]}, cfg, {}, {"deploy_allowed": True})
        self.assertEqual(d["test"]["state"], "pass")
        self.assertIn("invalid_release", d["deploy"]["reasons"])

    def test_evidence(self):
        from driftlock_next.impact import INPUTS, reuse
        from driftlock_next.policy import fingerprint, sha
        inputs = dict.fromkeys(INPUTS, "fixed")
        record = dict(kind="test", inputs=inputs, inputs_sha256=fingerprint(inputs),
                      candidate="1"*40, sha256=sha(b"ok"), executor="runner", independent=True,
                      passed=1, failed=0, skipped=0, exit=0, valid=True)
        def check(expected=inputs, original=b"ok", **change):
            return reuse(expected, dict(record, **change), original, "2"*40)["reusable"]
        self.assertTrue(check())
        for field in INPUTS:
            self.assertFalse(check(dict(inputs, **{field:"changed"})))
        self.assertFalse(check(original=b"changed"))
        for change in ({"kind":"review"}, {"skipped":1}, {"passed":0}, {"exit":1}, {"independent":False}):
            self.assertFalse(check(**change))

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires POSIX locks")
    def test_ancestor_lock_and_partial_release(self):
        from driftlock_next.locks import resources
        from driftlock_next.common import GovernanceError
        with tempfile.TemporaryDirectory() as tmp:
            key = ("db", "one", "schema")
            with resources(tmp, [(key,"write")], "owner-a"):
                with self.assertRaisesRegex(GovernanceError, "owner-a"):
                    with resources(tmp, [(key+("table",),"read"), (("a",),"write")], "b", 0):
                        self.fail()
                with resources(tmp, [(("a",),"write"), (("db","two"),"write")], "c", 0):
                    pass

    def test_session_cas(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"task.md"
            path.write_bytes(b"---\ntask_id: TASK-1\n---\n")
            initial = hashlib.sha256(path.read_bytes()).hexdigest()
            args = [sys.executable, "-B", str(ROOT/"scripts/review_session.py"), "set", tmp,
                    "--task", "task.md", "--approve", "--expected-sha256", initial, "--provider", "codex"]
            jobs = [subprocess.Popen(args+["--session-id", "abcdefgh"+i], stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE) for i in "12"]
            for job in jobs:
                job.communicate()
            self.assertEqual(sorted(job.returncode for job in jobs), [0,2])
