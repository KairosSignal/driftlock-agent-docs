"""Synthetic, local-only tests for the host-projected recall command."""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from driftlock_next import recall
from driftlock_next.common import GovernanceError

PROJECT = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
THREAD = "00000000-0000-4000-8000-000000000003"


class RecallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = str(Path(tmp.name).resolve())
        self.parser = argparse.ArgumentParser()
        recall.configure(self.parser.add_subparsers(dest="command", required=True))
        self.command = ["recall", "search", self.root, "--project-id", PROJECT,
                        "--query", "归档 NAS", "--format", "json"]
        self.row = dict(projectId=PROJECT, cwd=self.root, threadId=THREAD, turnId="1",
                        role="user", text="本机 ＮＡＳ 归档说明")
        self.payload = dict(projectId=PROJECT, root=self.root, records=[self.row])

    def call(self, *options, raw=None):
        args = self.parser.parse_args(self.command + ["--authorized", *options])
        stream = raw if raw is not None else json.dumps(self.payload, ensure_ascii=False).encode()
        with patch.object(sys, "stdin", io.BytesIO(stream)):
            return recall.run(args)

    def reject(self, code, *options, raw=None):
        with self.assertRaises(GovernanceError) as ctx:
            self.call(*options, raw=raw)
        self.assertEqual(ctx.exception.code, code)
        self.assertNotIn("DO_NOT_ECHO", str(ctx.exception))

    def test_authorization_required_before_read(self):
        inp = io.StringIO("DO_NOT_ECHO")
        with patch.object(sys, "stdin", inp), self.assertRaises(GovernanceError) as ctx:
            recall.run(self.parser.parse_args(self.command))
        self.assertEqual(ctx.exception.code, "RECALL_AUTH_REQUIRED")
        self.assertEqual(inp.tell(), 0)

    def test_cross_thread_and_limited_excerpt_no_writes(self):
        second = dict(self.row, threadId=OTHER, role="assistant", turnId=PROJECT,
                      text="DO_NOT_ECHO" + "示" * 65 + "归档 nas")
        self.payload["records"] += [dict(self.row, turnId="2", text="只看归档"), second]
        result = self.call()
        self.assertEqual([m["threadId"] for m in result["matches"]], [THREAD, OTHER])
        self.assertEqual(result["matches"][1]["role"], "assistant")
        self.assertEqual(result["matches"][1]["turnId"], PROJECT)
        self.assertNotIn("DO_NOT_ECHO", json.dumps(result))
        self.assertNotIn(self.root, str(result))
        self.assertFalse(result["persisted"])
        self.assertEqual(list(Path(self.root).iterdir()), [])
        self.assertEqual(len(self.call("--limit", "1")["matches"]), 1)

    def test_mixed_batch_rejected_even_beyond_limit(self):
        for change in [dict(cwd=self.root + "/nested"), dict(projectId=OTHER)]:
            self.payload["records"] = [self.row, dict(self.row, **change)]
            self.reject("RECALL_SCOPE", "--limit", "1")

    def test_reject_unbound_batch_and_missing_root(self):
        self.reject("RECALL_SCOPE", "--project-id", OTHER)
        self.reject("RECALL_SCOPE", "--project-id", "opaque")
        self.payload["root"] = self.root + "/elsewhere"
        self.reject("RECALL_SCOPE")
        self.command[2] = str(Path(self.root) / "missing")
        self.reject("RECALL_SCOPE")

    def test_reject_tool_outputs_and_invalid_sources(self):
        for change in [dict(role="tool"), dict(role="developer"), dict(role="system"),
                       dict(tool_output="DO_NOT_ECHO"), dict(outputs=[]), dict(text={}),
                       dict(threadId="DO_NOT_ECHO"), dict(turnId="DO_NOT_ECHO")]:
            self.payload["records"] = [dict(self.row, **change)]
            self.reject("RECALL_RECORD")

    def test_filter_prior_to_snippet(self):
        for sensitive in ["密码是保密内容", "Bearer abc", "API_KEY=xyz", "x@example.com",
                          "12345678901", "-----BEGIN PRIVATE KEY-----", "\u202e",
                          "\x1b[31m", "https://example.com/?k=v", "sk-abcdef"]:
            self.row["text"] = "归档 nas" + "示" * 48 + sensitive
            self.assertEqual(self.call()["matches"], [])

    def test_limits_and_literal_matching(self):
        for bad in ["", "    ", "x" * 65, "q " * 9, "password"]:
            self.reject("RECALL_QUERY", "--query", bad)
        for bad in ("0", "11"):
            self.reject("RECALL_QUERY", "--limit", bad)
        self.assertEqual(self.call("--query", ".*", "--format", "text")["matches"], [])
        self.reject("RECALL_SIZE", raw=b" " * (recall.MAX_BYTES + 1))
        self.payload["records"] = [self.row] * (recall.MAX_RECORDS + 1)
        self.reject("RECALL_SIZE")
        self.payload["records"] = [dict(self.row, text="x" * (recall.MAX_TEXT + 1))]
        self.reject("RECALL_RECORD")

    def test_malformed_input_errors_are_sanitized(self):
        for bad in [b"", b"[", b"\xff", b"[]", b'{"DO_NOT_ECHO":1,"DO_NOT_ECHO":2}',
                    b"[" * 5000, b'{"DO_NOT_ECHO":true}']:
            self.reject("RECALL_INPUT", raw=bad)
        self.payload["records"] = []
        self.assertEqual(self.call()["matches"], [])


if __name__ == "__main__":
    unittest.main()
