"""Doctor must distinguish an external review signal from a broken check."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_review_r2_hardening as fixtures
from driftlock_next import audit


class LinkDiagnostics(unittest.TestCase):
    def setUp(self):
        fixtures.IsolatedR2.setUp(self)
        self.write("tasks/task.md", "---\ntask_id: TASK-200\ncurrent_project: governance\n"
                   "status: in_progress\nreview_status: not_started\n---\n")
        self.git("commit", "-qam", "Use an active task without a frozen candidate")
    tearDown = fixtures.IsolatedR2.tearDown
    git = fixtures.IsolatedR2.git
    write = fixtures.IsolatedR2.write

    def report(self, links, code, local="CURRENT", errors=None, duplicate_key=False):
        script = Path(__file__).resolve().parents[1] / "scripts/driftlock.py"
        payload = dict(schema_version=2, command="check", results=[] if local is None else [dict(state=local)],
                       links=links, blocking_errors=errors or [])
        output = json.dumps(payload)
        if duplicate_key:
            output = '{"links":[],' + output[1:]
        original = audit.subprocess.run
        def call(args, *a, **kw):
            if args[:2] == [sys.executable, str(script)]:
                return SimpleNamespace(stdout=output, stderr="", returncode=code)
            return original(args, *a, **kw)
        with patch.object(audit.subprocess, "run", side_effect=call):
            return audit.doctor(self.root, "governance", script)

    @staticmethod
    def link(state="REVIEW_REQUIRED", reasons=None):
        reasons = ["copy_changed"] if reasons is None else reasons
        row = dict(id="pin", source="a", consumer="b", document="api",
                   path="spec.md", copy="replica.md", local_consumer=False,
                   reviewed_sha256="a"*64, source_sha256="a"*64, copy_sha256="a"*64,
                   state=state, reasons=reasons)
        if "copy_changed" in reasons:
            row["copy_sha256"] = "b"*64
        if "copy_missing" in reasons:
            row["copy_sha256"] = None
        if "source_versions_changed" in reasons:
            row.update(versions=dict(prefix="spec", known=["spec.md"]),
                       added_names=["spec-v2.md"], removed_names=[])
        return row

    def test_inconsistent_evidence_blocks_even_when_exit_matches(self):
        changed = self.link()
        current = self.link("CURRENT", [])
        for rows, code in (([dict(changed, state="UNVERIFIED")], 1),
                           ([changed, current], 1),
                           ([dict(changed, state="CURRENT", reasons=[])], 0),
                           ([dict(changed, reasons=["source_changed"])], 1),
                           ([dict(changed, copy_sha256=None)], 1),
                           ([dict(current, source_sha256="oops")], 0),
                           ([dict(current, added_names=["v2.md"])], 0),
                           ([{k:v for k,v in current.items() if k != "copy_sha256"}], 0)):
            with self.subTest(rows=rows, code=code):
                data = self.report(rows, code)
                self.assertTrue(data["checks"]["documents"]["blocking"])
                self.assertEqual(data["state"], "blocked")
        self.assertTrue(self.report([changed], 1, local=None)["checks"]["documents"]["blocking"])
        self.assertTrue(self.report([current], 0, duplicate_key=True)["checks"]["documents"]["blocking"])

    def test_only_downstream_changed(self):
        for row in (self.link(), self.link("UNVERIFIED", ["copy_missing"]),
                    self.link("REVIEW_REQUIRED", ["source_versions_changed"])):
            with self.subTest(row=row):
                result = self.report([self.link("CURRENT", []) | {"id":"other"}, row], 1)
                docs = result["checks"]["documents"]
                self.assertFalse(docs["blocking"])
                self.assertEqual(docs["results"], [])
                self.assertEqual(docs["links"], [row])
                self.assertEqual(result["state"], "review_required")

    def test_current_and_local_review(self):
        links = [self.link("CURRENT", [])]
        for local, code in (("CURRENT", 0), ("STALE", 1)):
            report = self.report(links, code, local)
            self.assertEqual(report["state"], "review_required" if code else "ok")
            docs = report["checks"]["documents"]
            self.assertFalse(docs["blocking"])
            self.assertNotIn("links", docs)
            self.assertEqual(bool(docs["results"]), bool(code))

    def test_structural_errors_still_block(self):
        for links, code in ((None, 0), ({}, 0), ([1], 1), ([{}], 0),
                            ([self.link("UNKNOWN")], 1), ([self.link("CURRENT")], 0),
                            ([self.link(reasons=[])], 1), ([self.link()], 0),
                            ([self.link("CURRENT", [])], 1), ([self.link()], 2)):
            with self.subTest(links=links, code=code):
                result = self.report(links, code)
                self.assertTrue(result["checks"]["documents"]["blocking"])
                self.assertEqual(result["state"], "blocked")
        self.assertTrue(self.report([self.link()], 1, errors=[{"code":"ERROR"}])
                        ["checks"]["documents"]["blocking"])
