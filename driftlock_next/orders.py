"""Compare owner policy revisions. The protected controller authenticates the writer."""
import html
import re
from typing import Optional
import unicodedata

from .policy import fingerprint


def accepts(dispatched: str, current: str, receipt: str) -> bool:
    """A review of a superseded order can only be historical evidence."""
    return bool(dispatched) and dispatched == current and receipt == "incorporated"


def executor_receipt(digest: str, token: object, text: str) -> str:
    """Match the native first line to a trusted dispatch of this revision."""
    if (not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or not isinstance(token, str) or not re.fullmatch(digest + r"\.[0-9a-f]{32}", token)
            or not isinstance(text, str)):
        return "missing_receipt"
    marker, _, body = text.partition("\n")
    if any(line.startswith(("INCORPORATED ", "REJECTED ")) for line in body.splitlines()):
        return "missing_receipt"
    for verb in ("INCORPORATED", "REJECTED"):
        if marker.removesuffix("\r") == verb + " " + token:
            return verb.lower()
    return "missing_receipt"


def delivery_fields(text: str, names: tuple[str, ...]) -> Optional[dict[str, str]]:
    """Read a complete field list or table. Only unstructured prose returns None."""
    # Normalize for detection only. Never normalize identities or candidate paths.
    visible = unicodedata.normalize("NFKC", html.unescape(text)).casefold()
    compact = "".join(c for c in visible if c.isalnum())
    if not any(name.casefold().replace("_", "") in compact for name in names):
        return None

    def cell(raw: str) -> str:
        value = raw.strip()
        for mark in ("**", "__", "`", "*", "_"):
            if len(value) > 2*len(mark) and value.startswith(mark) and value.endswith(mark):
                return value[len(mark):-len(mark)]
        return value

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    pairs = []
    if lines[0].startswith("|"):
        rows = []
        for line in lines:
            if not (line.startswith("|") and line.endswith("|")):
                raise ValueError("mixed delivery table")
            rows.append([cell(part) for part in line[1:-1].split("|")])
        if len(rows) >= 2 and len(rows[0]) == len(rows[1]) and all(
                re.fullmatch(r":?-{3,}:?", part) for part in rows[1]):
            header, rows = rows[0], rows[2:]
            if header != ["Field", "Value"]:
                if len(rows) != 1 or len(rows[0]) != len(header):
                    raise ValueError("ambiguous delivery table")
                rows = [[k,v] for k,v in zip(header, rows[0])]
        for key, value in rows:
            pairs.append((key,value))
    else:
        for line in lines:
            line = re.sub(r"^[-*+]\s+", "", line)
            key, sep, value = line.partition(":")
            if not sep:
                raise ValueError("mixed delivery fields")
            pairs.append((cell(key),cell(value)))
    fields = dict(pairs)
    if len(fields) != len(pairs) or fields.keys() != set(names) or not all(fields.values()):
        raise ValueError("ambiguous or incomplete delivery")
    return fields


def prose_commits(text: str) -> set[str]:
    """Collect distinct full Git SHA-1 IDs in a legacy prose delivery."""
    ids = re.findall(r"(?<![0-9a-fA-F])[0-9a-fA-F]{40}(?![0-9a-fA-F])", text)
    return {value.lower() for value in ids}


def revision(previous: str, version: int, body: str, immediate: bool, at: str) -> dict:
    if (not isinstance(body,str) or not body.strip() or len(body.encode()) > 100000
            or type(immediate) is not bool or not isinstance(at,str) or not at):
        raise ValueError("invalid owner instruction")
    data = dict(previous=previous, version=version, body=body, immediate=immediate, at=at, actor="owner")
    return dict(data, digest=fingerprint(data))


def verify(base: str, log: list) -> str:
    if not re.fullmatch("[0-9a-f]{64}",base):
        raise ValueError("invalid initial digest")
    head = base
    for i, item in enumerate(log, 1):
        expected = revision(head, i, item["body"], item["immediate"], item["at"])
        if item != expected or type(item["version"]) is not int:
            raise ValueError("broken instruction chain")
        head = expected["digest"]
    return head


def append(log: list, base: str, expect: str, body: str, immediate: bool, at: str) -> str:
    if verify(base,log) != expect:
        raise ValueError("stale instruction")
    item = revision(expect,len(log)+1,body,immediate,at)
    log.append(item)
    return item["digest"]
