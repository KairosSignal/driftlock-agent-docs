"""Cross-repository checks use disposable local fixtures only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from driftlock_next import contracts
from driftlock_next.common import GovernanceError
from scripts import driftlock as core

CLI = Path(core.__file__)


class ContractChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.registry = self.root / "登记"
        self.cfg = self.registry / ".driftlock"
        self.cfg.mkdir(parents=True)
        self.source, self.consumer = self.root / "服务", self.root / "手机"
        self.source.mkdir()
        self.consumer.mkdir()
        self.upstream = self.source / "协议.md"
        self.replica = self.consumer / "副本.md"
        self.payload = b"approved\n"
        for file in (self.upstream, self.replica):
            file.write_bytes(self.payload)
        self.entry = dict(schema_version=2, id="root", level=0, role="project_entry",
                          lifecycle_status="active", authority_key="device.root",
                          children=[dict(id="api", path="api.md", propagation="summary")])
        self.index("README.md", self.entry)
        self.index("api.md", dict(schema_version=2, id="api", level=1, role="contract",
                                  lifecycle_status="active", authority_key="device.api"))
        self.projects = [{"id":"home","root":"../服务"}, {"id":"device","root":"../手机"}]
        self.row = dict(id="upload", source="home", path="协议.md", consumer="device",
                        copy="副本.md", document="api",
                        reviewed_sha256=hashlib.sha256(self.payload).hexdigest())
        self.save()

    def index(self, name, meta):
        content = "# Index\n\n" + chr(96)*3 + "driftlock-index\n" + json.dumps(meta) + "\n" + chr(96)*3 + "\n"
        (self.consumer / name).write_bytes(content.encode())

    def save(self):
        for name, data in (("projects", self.projects), ("contracts", [self.row])):
            (self.cfg / (name+".json")).write_text(
                json.dumps({"schema_version":1, name:data}), encoding="utf8")

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable,"-B","-X","utf8",str(CLI),*map(str,args),"--format","json"],
                           capture_output=True,encoding="utf8")
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(code, p.returncode, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_pin_survives_matching_unreviewed_copies(self):
        self.assertEqual("CURRENT", self.cli("links","check",self.registry)["links"][0]["state"])
        self.upstream.write_bytes(b"new")
        row = self.cli("links","check",self.registry,code=1)["links"][0]
        self.assertEqual(["source_changed"], row["reasons"])
        self.assertEqual(self.payload,self.replica.read_bytes())
        self.replica.write_bytes(b"new")
        self.assertEqual(["source_changed","copy_changed"],contracts.inspect(self.registry)[0]["reasons"])
        self.replica.unlink()
        self.assertEqual("UNVERIFIED",contracts.inspect(self.registry)[0]["state"])

    def test_new_protocol_file_marks_review_even_when_old_copy_is_preserved(self):
        self.row["versions"] = {"prefix":"协议","known":["协议.md"]}
        self.save()
        self.assertEqual("CURRENT", contracts.inspect(self.registry)[0]["state"])
        (self.source / "其他.md").write_text("not part of this series")
        self.assertEqual("CURRENT", contracts.inspect(self.registry)[0]["state"])
        (self.source / "协议-v2.md").write_bytes(b"new version")
        result = contracts.inspect(self.registry)[0]
        self.assertEqual("REVIEW_REQUIRED", result["state"])
        self.assertEqual(["协议-v2.md"], result["added_names"])
        self.assertEqual(self.payload, self.replica.read_bytes())

    def test_host_routes_only_the_registered_working_directory(self):
        from unittest.mock import patch
        self.upstream.write_bytes(b"new version")
        cfg = self.root/"driftlock-links.json"
        cfg.write_text(json.dumps({"schema_version":1,
                       "roots":{str(self.consumer):str(self.registry)}}), encoding="utf8")
        with patch.dict(os.environ, {"CODEX_HOME":str(self.root)}):
            self.assertIsNone(contracts.registry_for(core.Project.load(self.source)))
            result=self.cli("check",self.consumer,code=1)
            self.assertEqual(["source_changed"],result["links"][0]["reasons"])
        self.assertFalse((self.consumer/".driftlock.lock.json").exists())

    def test_missing_source_is_not_current(self):
        self.upstream.unlink()
        self.assertEqual(["source_missing"],contracts.inspect(self.registry)[0]["reasons"])

    def test_default_check_and_opt_in_propagation(self):
        for doc in ("api","root"):
            self.cli("verify",self.consumer,"--doc",doc,"--status-effect","initial","--allow-hash-only")
        lock=self.consumer/".driftlock.lock.json"
        before=lock.read_bytes()
        self.upstream.write_bytes(b"new")
        self.assertNotIn("links",self.cli("check",self.consumer))
        impact=self.cli("impact",self.consumer,"--links",self.registry,code=1)
        self.assertEqual(["api","root"],impact["update_queue"])
        check=self.cli("check",self.consumer,"--links",self.registry,code=1)
        self.assertEqual({"REVIEW_REQUIRED"},{r["state"] for r in check["results"]})
        self.assertEqual(before,lock.read_bytes())

    def test_unmanaged_and_wrong_consumer_id(self):
        self.row["document"]="unrelated"
        self.save()
        p=self.cli("check",self.consumer,"--links",self.registry,code=2)
        self.assertEqual("LINK_CONFIG",p["error"]["code"])

    def test_unregistered_directory(self):
        with self.assertRaises(GovernanceError):
            contracts.inspect(self.registry,core.Project.load(self.registry))

    def test_invalid_settings_rejected(self):
        clean=self.row.copy()
        for k,v in [("path","../secrets.md"), ("path","/tmp/f.md"), ("path","notes.md:stream"),
                    ("path","C:\\hidden.md"), ("copy","dir/.hidden.md"), ("path",".git/config"),
                    ("path","*.md"), ("consumer","home"), ("consumer","unknown"),
                    ("reviewed_sha256","0"), ("document",None), ("path","CON.txt")]:
            with self.subTest(k=k,v=v):
                self.row=dict(clean,**{k:v})
                self.save()
                with self.assertRaises(GovernanceError):
                    contracts.inspect(self.registry)

    def test_duplicate_roots_or_links(self):
        cfg=self.cfg/"contracts.json"
        cfg.write_text(json.dumps(dict(schema_version=1,contracts=[self.row,self.row])),encoding="utf-8")
        with self.assertRaises(GovernanceError):
            contracts.inspect(self.registry)
        self.projects[0]["root"]=self.projects[1]["root"]
        self.save()
        with self.assertRaises(GovernanceError):
            contracts.inspect(self.registry)

    def test_redirected_file(self):
        try:
            os.link(self.upstream,self.source/"another.md")
        except OSError:
            self.skipTest("hard links unavailable")
        with self.assertRaises(GovernanceError):
            contracts.inspect(self.registry)

    def test_binary_eol_matches_raw_bytes(self):
        subprocess.run(["git","init","-q"],cwd=self.source,check=True)
        (self.source/".gitattributes").write_bytes(b"* text eol=lf\n*.png -text\n")
        image=self.source/"a.png"
        image.write_bytes(b"\x89PNG\r\nabc\r\n")
        self.assertEqual(hashlib.sha256(image.read_bytes()).hexdigest(),
                         core.Project.load(self.source)._file_sha256(image))
