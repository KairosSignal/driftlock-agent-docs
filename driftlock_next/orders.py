"""Compare owner policy revisions. The protected controller authenticates the writer."""
import re

from .policy import fingerprint


def accepts(dispatched: str, current: str, receipt: str) -> bool:
    """A review of a superseded order can only be historical evidence."""
    return bool(dispatched) and dispatched == current and receipt == "incorporated"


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
