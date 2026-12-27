"""Read-only recall over a bounded, host-authorized project transcript projection."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unicodedata

from .common import fail


MAX_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 500
MAX_TEXT = 16_384
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
TURN = re.compile(rf"(?:{UUID.pattern}|[0-9]{{1,10}})")
COLUMNS = {"projectId", "cwd", "threadId", "turnId", "role", "text"}

# Secondary filter only. The host must remove sensitive records before export.
SENSITIVE = re.compile(
    r"密码|口令|密钥|私钥|令牌|助记词|验证码|身份证|手机号|银行卡|凭证|"
    r"password|passwd|passphrase|api[\s_-]*key|private[\s_-]*key|"
    r"secret|token|authorization|bearer\s|cookie|credential|\bpwd\b|"
    r"-----BEGIN|(?:sk-|ghp_|github_pat_|AKIA|xox[baprs]-)[\w-]+|"
    r"[a-z0-9_+/=-]{28}|[^\s@]{1,64}@[^\s@]{1,128}|\d(?:[- ]?\d){9}|"
    r"https?://\S{0,1024}[?@]",
    re.IGNORECASE,
)


def configure(subs):
    group = subs.add_parser("recall", help="Search authorized same-project extracts from stdin")
    actions = group.add_subparsers(dest="action", required=True)
    cmd = actions.add_parser("search", allow_abbrev=False)
    cmd.set_defaults(project=None)
    cmd.add_argument("project_root")
    cmd.add_argument("--project-id", required=True, help="Codex project UUID from this host")
    cmd.add_argument("--query", required=True, help="One to eight literal search terms")
    cmd.add_argument("--authorized", action="store_true",
                     help="Host confirms explicit user permission for this scope")
    cmd.add_argument("--limit", type=int, default=5, help="1 to 10 results")
    cmd.add_argument("--format", choices=("json", "text"), default="text")


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _read():
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    try:
        if stream is None or stream.isatty():
            fail("RECALL_INPUT_REQUIRED", "Pipe a prefiltered UTF-8 JSON batch to stdin.")
        data = stream.read(MAX_BYTES + 1)
        if isinstance(data, str):
            data = data.encode("utf-8")
        if len(data) > MAX_BYTES:
            fail("RECALL_SIZE", "Split the batch into smaller inputs.")
        return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (ValueError, RecursionError, OSError):
        fail("RECALL_INPUT", "Expected a unique-key UTF-8 JSON object.")


def _clean(value):
    value = unicodedata.normalize("NFKC", value)
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\r\n\t"
           for c in value):
        return None
    value = " ".join(value.split())
    return None if SENSITIVE.search(value) else value


def _batch(payload, root, project_id):
    if not isinstance(payload, dict) or set(payload) != {"projectId", "root", "records"}:
        fail("RECALL_INPUT", "Expected projectId, root and records only.")
    if payload["projectId"] != project_id or payload["root"] != root:
        fail("RECALL_SCOPE", "Batch project ID or root does not match.")
    records = payload["records"]
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        fail("RECALL_SIZE", "Expected at most 500 message extracts.")
    # Validate every row before matching, even beyond the result limit.
    for row in records:
        if (not isinstance(row, dict) or set(row) != COLUMNS
                or not all(isinstance(v, str) for v in row.values())
                or row["role"] not in ("user", "assistant")
                or not UUID.fullmatch(row["threadId"])
                or not TURN.fullmatch(row["turnId"])
                or not 1 <= len(row["text"]) <= MAX_TEXT):
            fail("RECALL_RECORD", "Only bounded, attributed user/assistant extracts are accepted.")
        if row["projectId"] != project_id or row["cwd"] != root:
            fail("RECALL_SCOPE", "Record project ID or directory does not match.")
    return records


def run(args):
    if not args.authorized:
        fail("RECALL_AUTH_REQUIRED", "Explicit user permission is required before reading stdin.")
    if not UUID.fullmatch(args.project_id):
        fail("RECALL_SCOPE", "Use the selected Codex project UUID.")
    try:
        root = Path(args.project_root).resolve(strict=True)
        if not root.is_dir() or root == root.parent:
            fail("RECALL_SCOPE", "Use an existing project directory.")
    except (ValueError, OSError, RuntimeError):
        fail("RECALL_SCOPE", "Could not resolve the project directory.")
    query = _clean(args.query) if len(args.query) <= 64 else None
    if not query or len(query) > 64 or len(query.split()) > 8 or not 1 <= args.limit <= 10:
        fail("RECALL_QUERY", "Use 1–8 non-sensitive terms (up to 64 characters) and a limit of 1–10.")
    terms = [re.compile(re.escape(t), re.IGNORECASE) for t in query.split()]
    records = _batch(_read(), str(root), args.project_id)
    matches = []
    for row in records:
        text = _clean(row["text"])
        if not text:
            continue
        first = terms[0].search(text)
        if first and all(term.search(text) for term in terms[1:]):
            matches.append({
                "threadId": row["threadId"], "turnId": row["turnId"], "role": row["role"],
                "excerpt": text[max(0, first.start() - 16):first.end() + 16],
            })
            if len(matches) == args.limit:
                break
    return {"project_id": args.project_id, "matches": matches, "persisted": False}
