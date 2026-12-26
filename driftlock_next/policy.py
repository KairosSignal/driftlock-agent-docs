"""Pure policy comparison. Callers authenticate inputs and serialize decisions."""
import datetime as dt
import json
import re

from .common import sha

CHOICES = {
    "review": ("risk", "required"),
    "auto_rework": ("off", "same_scope"),
    "release": ("ask", "preapproved", "off"),
    "tests": ("risk", "basic", "targeted", "regression"),
    "backup": ("risk", "reuse", "scoped", "full"),
    "resume": ("manual", "transient"),
}
DEFAULTS = {k: v[0] for k, v in CHOICES.items()}
NUMBERS = {"parallel": 1, "token_budget": 1, "tolerance_raw": 0}
ACTIONS = ("develop", "test", "review", "rework", "merge", "deploy", "migrate", "restore")
AFFECTS = {"release": ["deploy"], "backup": ["deploy", "migrate", "restore"],
           "tests": ["test"], "review": ["review", "merge", "deploy"],
           "auto_rework": ["rework"], "resume": ["resume"]}


def fingerprint(record):
    return sha(json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":")))


def timestamp(value):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timezone required")
    return stamp.timestamp()


def validate(key, value):
    if key in CHOICES and value in CHOICES[key]:
        return
    if key in NUMBERS and type(value) is int and value >= NUMBERS[key]:
        return
    if key in ("model", "reasoning") and isinstance(value, str) and value.strip():
        return
    raise ValueError(f"invalid setting {key}")


def resolve(layers, limits=None):
    """Each named layer is unique. Explicit prohibitions are accumulated separately."""
    values, sources, conflicts = {}, {}, {}
    for name, settings in [("default", DEFAULTS), *layers]:
        for key, value in settings.items():
            sources.setdefault(key, []).append({"source": name, "value": value})
            try:
                validate(key, value)
            except ValueError:
                conflicts[key] = AFFECTS.get(key, list(ACTIONS))
                continue
            values[key] = value
    for key, limit in (limits or {}).items():
        if key not in NUMBERS:
            raise ValueError("unknown cap")
        validate(key, limit)
        sources.setdefault(key, []).append({"source": "ceiling", "value": limit})
        if key in values:
            values[key] = min(values[key], limit)
    return dict(values=values, sources=sources, conflicts=conflicts)


def waiver(grant, binding, action, now):
    """Return a usable decision ID. This does not consume the decision."""
    if not grant or action not in ("review", "test", "backup"):
        return None
    keys = ("project", "task", "order", "generation", "phase", "candidate")
    if any(not binding.get(k) or grant.get(k) != binding[k] for k in keys):
        return None
    if (not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", binding["candidate"])
            or grant.get("action") != action or grant.get("state") != "available"
            or not grant.get("actor") or not grant.get("reason")
            or not timestamp(grant["start"]) <= now < timestamp(grant["until"])):
        return None
    return grant["id"]


def risks(level, values, unknown=False):
    if type(level) is not int or level not in range(5):
        raise ValueError("risk level must be 0..4")
    tests = ("basic", "targeted", "regression")
    minimum = (0, 1, 1, 2, 2)[level]
    requested = values["tests"]
    depth = max(minimum, 2 if unknown else 0, tests.index(requested) if requested in tests else 0)
    return {"level": level, "tests": tests[depth], "review_required": (
        level >= 2 or unknown or values["review"] == "required"),
        "investigate": unknown, "explicit_authority": level == 4,
        "backup": values["backup"]}


def decisions(request, policy, blockers, task):
    results = {}
    for action in ACTIONS:
        reasons = list(blockers.get("*", [])) + list(blockers.get(action, []))
        if action not in request.get("actions", []):
            reasons.append("outside_order")
        if action in request.get("deny", []) or request.get("stopped"):
            reasons.append("explicit_denial")
        if action in ("merge", "deploy") and task.get(action + "_allowed") is not True:
            reasons.append("task_permission_missing")
        if action == "deploy" and policy["values"]["release"] == "off":
            reasons.append("release_off")
        if action == "rework" and policy["values"]["auto_rework"] == "off":
            reasons.append("auto_rework_off")
        reasons.extend("invalid_" + k for k, affected in policy["conflicts"].items() if action in affected)
        results[action] = dict(state="blocked" if reasons else "pass", reasons=sorted(set(reasons)),
                               next_step=f"resolve listed {action} restrictions with their owner" if reasons
                               else "recheck live authority and acquire resources at execution")
    return results
