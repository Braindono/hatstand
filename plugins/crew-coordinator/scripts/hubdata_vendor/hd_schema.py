# VENDORED (0.27.6) from the harness-ops Hub data tool hd_schema.py, source sha256 2d9944f954a65bde859a7fd408c3ef67534d1c48fe65fd0e310c8eec133350fa. Reviewed with the plugin release; never loaded from Exchange. Change it only through a release.
"""hd_schema: checks one row's data against a small JSON-Schema subset and the Hub data limits (spec rule 2).
Subset: type, required, properties, enum, maxLength, pattern, items, additionalProperties (false only).
Limits (same as hub-renderer mirror_write): depth 6, keys [A-Za-z0-9_.-]{1,64}, strings up to 8000 characters with no control, bidi
or zero-width characters, 64 KB per row. Interface: check(data, schema) -> [reasons]; limits(data) -> [reasons]. Depends on: stdlib."""
import json, re

KEY = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
BAD_CH = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩﻿]")
MAX_DEPTH, MAX_STR, MAX_ROW = 6, 8000, 64 * 1024
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def limits(data):
    why = []

    def walk(v, d, at):
        if d > MAX_DEPTH:
            why.append("%s: deeper than %d levels" % (at, MAX_DEPTH)); return
        if isinstance(v, dict):
            for k, x in v.items():
                if not isinstance(k, str) or not KEY.match(k):
                    why.append("%s: bad key %r" % (at, str(k)[:40]))
                walk(x, d + 1, "%s.%s" % (at, k))
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, d + 1, "%s[%d]" % (at, i))
        elif isinstance(v, str):
            if len(v) > MAX_STR:
                why.append("%s: string over %d characters" % (at, MAX_STR))
            if BAD_CH.search(v):
                why.append("%s: control, bidi or zero-width character" % at)
        elif not isinstance(v, (int, float, bool, type(None))):
            why.append("%s: not plain JSON" % at)
    walk(data, 0, "data")
    if not isinstance(data, dict):
        why.append("data must be an object")
    elif len(json.dumps(data, ensure_ascii=False).encode()) > MAX_ROW:
        why.append("row over %d bytes" % MAX_ROW)
    return why


def _type_ok(v, t):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, TYPES.get(t, object))


def check(data, schema, at="data"):
    if not schema:
        return []
    why = []
    t = schema.get("type")
    if t and not any(_type_ok(data, x) for x in (t if isinstance(t, list) else [t])):
        return ["%s: must be %s" % (at, t)]
    if "enum" in schema and data not in schema["enum"]:
        why.append("%s: not one of %s" % (at, schema["enum"]))
    if isinstance(data, str):
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            why.append("%s: longer than %d" % (at, schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], data):
            why.append("%s: does not match %s" % (at, schema["pattern"]))
    if isinstance(data, dict):
        props = schema.get("properties") or {}
        why += ["%s.%s: required" % (at, k) for k in schema.get("required", []) if k not in data]
        if schema.get("additionalProperties") is False:
            why += ["%s.%s: not allowed" % (at, k) for k in data if k not in props]
        for k, sub in props.items():
            if k in data:
                why += check(data[k], sub, "%s.%s" % (at, k))
    if isinstance(data, list) and isinstance(schema.get("items"), dict):
        for i, x in enumerate(data):
            why += check(x, schema["items"], "%s[%d]" % (at, i))
    return why
