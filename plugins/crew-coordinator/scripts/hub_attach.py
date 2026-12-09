"""hub_attach: the "attach the Hub" Do line at restore and register, and the agent's report of it. Depends on: stdlib.
Interface: do_lines(slug, surface, role, capsule_txt) -> [line, ...] ('' set when nothing applies); report(home, agent, status) -> dict.
The Hub's artifact id is the operator's own setting (operator.json key "hub_artifact"), never part of the shipped code; unset or malformed means no line.
Only chats a person looks at get the line. A report is one line in <home>/_harness/attach_reports.jsonl; it is the agent's own say-so, not proof."""
import datetime, json, os, re

SURFACES = ("cowork", "claude-desktop", "mcp")   # local Code sessions are covered by their own start hook
SKIP_ROLES = ("steward",)                         # unattended
SLUG_RE = re.compile(r"^[A-Za-z0-9-]{16,40}$")
LINK_RE = re.compile(r"https://claude\.ai/(?:code/)?artifact/([A-Za-z0-9-]{16,40})(?![A-Za-z0-9-])")
MAX_LINKS = 5


def capsule_links(capsule_txt, slug):
    """Artifact links the capsule lists, in order, without repeats and without the Hub itself."""
    out = []
    for m in LINK_RE.finditer(capsule_txt or ""):
        if m.group(1) != slug and m.group(0) not in out:
            out.append(m.group(0))
    return out[:MAX_LINKS]


def do_lines(slug, surface, role, capsule_txt=None):
    if not (isinstance(slug, str) and SLUG_RE.match(slug)):
        return []
    if not role or role in SKIP_ROLES or surface not in SURFACES:
        return []
    out = ["Do: attach the Hub: get_artifact slug %s; list_files; then publish_files slug=%s base_version=<the version get_artifact returned>. "
           "If attach-noop.txt is not listed, add it: write a one-line file in your scratch folder and pass files=[{as: \"attach-noop.txt\", path: <its absolute path>}]. "
           "If it is listed, remove it: files=[] remove=[\"attach-noop.txt\"]. A result with unchanged:true is a failure. "
           "Then report: harness_admin op=hub_attached args={status:done|failed}." % (slug, slug)]
    links = capsule_links(capsule_txt, slug)
    if links:
        out.append("Do: also attach the capsule's artifacts the same way (skip one that get_artifact shows as shared with others or public): %s" % " ".join(links))
    return out


def report(home, agent, status):
    if status not in ("done", "failed"):
        raise ValueError("status must be done or failed")
    path = os.path.join(home, "_harness", "attach_reports.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "agent": agent, "status": status}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return {"recorded": status}
