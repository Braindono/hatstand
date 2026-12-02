"""mistake_schema: item 3 of the 0.27.1 hotfix. Refuses a mistake record that lacks the fields the weekly verifier needs. Depends on: stdlib.
Interface: is_mistake(tags) -> bool; fields(body) -> dict; problems(tags, body, model) -> list of plain-words problems (empty = accepted).
A record is a mistake record when its tags include `mistake`. It must carry, as tag or body field lines:
  tag `visible` or `hindsight` (exactly one);  `Act:` one sentence quoting the act (10-400 characters, no line break);
  `Found by:` self | evaluator | peer (<role>) | operator | script;  `Kind:` claim | code;  a model (the harness passes the writer's registered model).
The pointer fields Session: and Line: are never accepted from the writer (mistake_pointer adds them)."""
import re

ACT_MIN, ACT_MAX = 10, 400
FOUND_RE = re.compile(r"^(self|evaluator|operator|script|peer\s*\([^)]{1,40}\))$", re.I)
KEYS = ("act", "found by", "kind", "session", "line", "model")
LINE_RE = re.compile(r"^\s*(Act|Found by|Kind|Session|Line|Model)\s*:\s*(.*\S)\s*$", re.I)


def _tags(tags):
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+", tags)
    return {str(t).strip().lower() for t in (tags or []) if str(t).strip()}


def is_mistake(tags):
    return "mistake" in _tags(tags)


def fields(body):
    out = {}
    for ln in str(body or "").splitlines():
        m = LINE_RE.match(ln)
        if m and m.group(1).lower() not in out:
            out[m.group(1).lower()] = m.group(2).strip()
    return out


def problems(tags, body, model):
    t, f, p = _tags(tags), fields(body), []
    if len(t & {"visible", "hindsight"}) != 1:
        p.append("tag exactly one of visible (the rule or fact was in front of the agent) or hindsight")
    act = f.get("act", "")
    if not (ACT_MIN <= len(act) <= ACT_MAX):
        p.append("add an 'Act:' line: one sentence quoting the act (%d-%d characters)" % (ACT_MIN, ACT_MAX))
    if not FOUND_RE.match(f.get("found by", "")):
        p.append("add 'Found by:' as self, evaluator, peer (role), operator or script")
    if f.get("kind", "").lower() not in ("claim", "code"):
        p.append("add 'Kind:' as claim or code")
    if not str(model or "").strip():
        p.append("the writing agent has no registered model; register with the exact model id first")
    return p
