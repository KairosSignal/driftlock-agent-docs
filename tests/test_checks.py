"""Deterministic adapter checks using isolated local repositories and tools."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


STATS = """================ Hypothesis Statistics ================
tests/properties.py::TestHistory::runTest:

  - during generate phase (0.11 seconds):
    - Typical runtimes: ~ 0-1 ms
    - 70 passing, 0 failing, and 4 invalid test cases

  - Stopped because settings.max_examples=70

"""


class CheckTests(unittest.TestCase):
    def test_incomplete_evidence(self):
        from driftlock_next import checks
        for name,body in [("mutmut","🎉 3 🫥 1 ⏰ 0 🤔 0 🙁 0"),
                          ("pytest","0 passed"),("mypy",""),("tlc","No errors"),
                          ("hypothesis","1 passed, 1 skipped")]:
            with self.subTest(name=name):
                self.assertNotEqual(checks.result(name,body,0)[0],"passed")

    def test_property_statistics_required(self):
        from driftlock_next import checks
        summary="1 passed in 0.1s"
        for body in [summary, "================ Hypothesis Statistics ================\n"+summary,
                     STATS.replace("70 passing","0 passing")+summary,
                     STATS.replace("0 failing","2 failing")+summary,
                     STATS.split("Stopped because")[0]+summary,
                     STATS+STATS+summary,STATS+"1 passed, 1 skipped in 0.2s"]:
            with self.subTest(body=body):
                self.assertEqual(checks.result("hypothesis",body,0),("incomplete",0))
        self.assertEqual(checks.result("hypothesis",STATS+summary,0),("passed",1))
        self.assertEqual(checks.result("hypothesis",STATS+"5 passed in 0.3s",0),("passed",1))
        self.assertEqual(checks.result("pytest",summary,0),("passed",1))

    def test_layers_and_dependencies(self):
        from driftlock_next import checks
        tools = {"pytest": {"mode":"required","args":["tests"]},
                 "mypy":{"mode":"advisory","after":["pytest"],"min_risk":2},
                 "tlc":{"mode":"off"}}
        layers = {"global":{"tools":tools, "timeout":30},
                  "project":{"parallel":3}, "task":{"tools":{"pytest":{"timeout":4}}}}
        plan = checks.select(layers, 1)
        self.assertEqual(plan["parallel"],3)
        self.assertEqual(plan["tools"]["pytest"]["timeout"],4)
        self.assertEqual(plan["tools"]["mypy"]["reason"],"risk")
        self.assertEqual(plan["tools"]["tlc"]["reason"],"off")
        tools["pytest"]["after"]=["mypy"]
        with self.assertRaises(ValueError):
            checks.select(layers,2)
        tools["pytest"]["after"]=[]
        for changes in ({"timeout":0},{"mode":"PASS"},{"max_mb":False},{"after":["no"]},
                        {"after":["tlc"]},{"unknown":1}):
            layers["task"]["tools"]["pytest"]=changes
            with self.assertRaises(ValueError):
                checks.select(layers,2)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux isolated execution")
    def test_runner(self):
        from driftlock_next import checks
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            repo = root/"source"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git","-C",repo,*args],text=True).strip()
            git("init","-q")
            def commit():
                git("add",".")
                git("-c","user.name=Lab","-c","user.email=test@example.org","commit","-qm","test")
                return git("rev-parse","HEAD")
            (repo/"tests").mkdir()
            (repo/"tests/unit.py").write_text("import shared")
            (repo/"shared.py").write_text("assert True")
            (repo/"other.py").write_text("pass")
            head=commit()
            # A protocol fixture to force concurrency, conflicts, skips and timeouts.
            binary=root/"checker"
            binary.write_text(f"""#!{sys.executable}
import os,resource,sys,time
from pathlib import Path
assert 'DATABASE_URL' not in os.environ
assert resource.getrlimit(resource.RLIMIT_AS)[0]==256*1024*1024
assert not Path('local').exists()
Path('local').touch()
if 'slow' in sys.argv: time.sleep(9)
if 'error' in sys.argv: print('E: same failure');sys.exit(1)
if 'skip' in sys.argv: print('1 passed, 1 skipped in 0.1s');sys.exit()
if 'pair' in sys.argv:
 p=Path({str(root)!r})
 (p/Path(sys.argv[0]).name).with_suffix('.ready').touch()
 for _ in range(100):
  if len(list(p.glob('*.ready')))==2: break
  time.sleep(.02)
 else: sys.exit(3)
if "--hypothesis-show-statistics" in sys.argv: print({STATS!r})
print("1 passed in 0.1s")
""")
            binary.chmod(0o700)
            import shutil
            other=root/"second"
            shutil.copy(binary,other)
            opts=dict(mode="required",args=["pair"],inputs=["tests/unit.py"])
            conf=dict(project="p",task="T",risk=2,base=head,environment="fixture-1",
                layers={"global":dict(parallel=2,max_mb=256,timeout=4,tools={
                    "pytest":dict(opts,executable=str(binary)),
                    "hypothesis":dict(opts,executable=str(other))})})
            out=root/"logs"
            def run():
                return checks.run(repo,conf,out)
            a=run()
            self.assertTrue(a["ok"],a)
            self.assertEqual(a["peak"],2)
            self.assertEqual(git("status","--porcelain"),"")
            self.assertTrue(all(x["state"]=="reused" for x in run()["results"].values()))
            # A valid hash and ordinary pytest output cannot corroborate a property run.
            prop=a["results"]["hypothesis"]
            manifest=out/(prop["inputs"]+".json")
            saved=json.loads(manifest.read_text())
            body=Path(a["results"]["pytest"]["log"]).read_bytes()
            Path(prop["log"]).write_bytes(body)
            saved["sha256"]=hashlib.sha256(body).hexdigest()
            manifest.write_text(json.dumps(saved))
            self.assertEqual(run()["results"]["hypothesis"]["state"],"passed")
            saved=json.loads(manifest.read_text())
            saved["passed"]+=1
            manifest.write_text(json.dumps(saved))
            self.assertEqual(run()["results"]["hypothesis"]["state"],"passed")
            (repo/"other.py").write_text("x=2")
            commit()
            self.assertTrue(all(x["state"]=="reused" for x in run()["results"].values()))
            Path(a["results"]["pytest"]["log"]).write_text("tampered")
            b=run()["results"]
            self.assertEqual([b[k]["state"] for k in ("pytest","hypothesis")],["passed","reused"])
            (repo/"shared.py").write_text("assert False")
            commit()
            self.assertTrue(all(x["state"]=="passed" for x in run()["results"].values()))
            tools=conf["layers"]["global"]["tools"]
            for v in tools.values():
                v.update(args=["error"],resources=["db"])
            result=run()
            self.assertFalse(result["ok"])
            self.assertEqual(result["peak"],1)
            self.assertEqual(len(result["causes"]),1)
            tools["pytest"].update(args=["skip"])
            tools["hypothesis"].update(after=["pytest"])
            result=run()
            self.assertFalse(result["ok"])
            self.assertEqual(result["results"]["hypothesis"]["state"],"blocked")
            tools["pytest"].update(args=["slow"],timeout=1,mode="advisory")
            tools["hypothesis"].update(mode="off")
            result=run()
            self.assertTrue(result["ok"])
            self.assertEqual(result["results"]["pytest"]["state"],"timeout")
            tools["pytest"].update(executable="/missing-tool",mode="required")
            self.assertFalse(run()["ok"])
