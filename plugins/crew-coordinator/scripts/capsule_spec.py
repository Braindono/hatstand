"""capsule_spec: 0.27.4 restore fix B and C (D-36e28): a capsule's Next list (section 5) names the spec each item follows.
Pure functions, stdlib only, no harness import. Used by harness.py handoff (lint, item B) and restore (spec_paths, item C).
Interface: next_items(md) -> [{n, text, spec, why}] (None when there is no section 5); lint(md, home, ops_root=None) -> [error strings];
spec_paths(md, home, ops_root=None) -> [absolute paths that exist, item order, no repeats]; role_file(home, role) -> path | None.
Rules: section 5 is the heading that starts `## 5` (any title) and runs to the next `## ` heading. Each numbered item `N.` carries
`Spec: <path>` or `Spec: none` plus `Why none: <text>` (3+ characters) on its own line or its continuation lines, or the
template's one-line form `N. <action> | Spec: <path or none> | Why none: <text>` (a value ends at the next `|`).
Fix round 2: items are unindented `N.` lines only; a pipe cell `Spec:` wins, else the last capital `Spec:` on the line; the path must be
a regular file under the Exchange home or the ops root; fenced code is skipped and `## **5. ...**` counts as section 5. A path is absolute,
or relative to the Exchange home or HARNESS_OPS_ROOT; `~` expands; it must exist."""
import os, re

_ITEM = re.compile(r"^(\d+)[.)]\s+(.*)$")                  # fix round 2 (B1b): only unindented `N.` lines are items
_SPEC_CELL = re.compile(r"^Spec:\s*(.*)$", re.I)
_WHY_CELL = re.compile(r"^Why none:\s*(.*)$", re.I)
_SPEC = re.compile(r"\bSpec:\s*(.*)$")                       # prose form: capital S only, the LAST one on the line (B1a)
_WHY = re.compile(r"\bWhy none:\s*(.*)$", re.I)
_H5 = re.compile(r"^##\s+(?:\*\*|__)?\s*5\b")               # `## 5. Next` or `## **5. Next**` (N2)


def _cell(v):
    """0.27.4 fix round 1: the template's one-line form `N. <action> | Spec: <x> | Why none: <y>` -> a value ends at the next pipe."""
    return re.split(r"\s*\|", v, maxsplit=1)[0].strip()


def _fields(ln):
    """(spec, why) on one line, each None when absent. Pipe cells that start with `Spec:` / `Why none:` win (fix round 2, B1a);
    else the last capital `Spec:` on the line, so a lowercase "spec:" in the action text is never read as the field."""
    cells = [c.strip() for c in ln.split("|")]
    spec = why = None
    if len(cells) > 1:
        for c in cells[1:]:
            m, w = _SPEC_CELL.match(c), _WHY_CELL.match(c)
            if m and spec is None:
                spec = m.group(1).strip()
            if w and why is None:
                why = w.group(1).strip()
    if spec is None:
        hits = list(re.finditer(r"\bSpec:", ln))
        if hits:
            spec = _cell(re.split(r"\s+Why none:", ln[hits[-1].end():], flags=re.I)[0])
    if why is None:
        w = _WHY.search(ln)
        why = _cell(w.group(1)) if w else None
    if spec is not None:
        spec = spec.strip().strip("`").rstrip(".;,")
    return spec, why


def section5(md):
    """Lines of section 5, or None when the capsule has none. Lines inside ``` or ~~~ fences are skipped (N2)."""
    out, inside, fence = None, False, None
    for ln in (md or "").splitlines():
        f = re.match(r"^\s*(```|~~~)", ln)
        if f:
            fence = None if fence == f.group(1) else (fence or f.group(1))
            continue
        if fence:
            continue
        if re.match(r"^##\s", ln):
            if inside:
                break
            if _H5.match(ln):
                inside, out = True, []
            continue
        if inside:
            out.append(ln)
    return out


def next_items(md):
    lines = section5(md)
    if lines is None:
        return None
    items, cur = [], None
    for ln in lines:
        m = _ITEM.match(ln)
        if m:
            cur = {"n": int(m.group(1)), "text": m.group(2).strip(), "spec": None, "why": None}
            items.append(cur)
        elif cur is None or not ln.strip():
            continue
        else:
            cur["text"] += " " + ln.strip()
        spec, why = _fields(ln)
        if spec is not None and cur["spec"] is None:
            cur["spec"] = spec
        if why is not None and cur["why"] is None:
            cur["why"] = why
    return items


def _roots(home, ops_root):
    return [r for r in (home, ops_root or os.environ.get("HARNESS_OPS_ROOT")) if r]


def resolve(path, home, ops_root=None):
    """Absolute path of a regular file under the Exchange home or the ops root, or None (N1: never `/`, never ~/.zshrc).
    Checked by its real path (symlinks cannot leave the roots); returned as written, joined to the first root that holds it."""
    p = os.path.expanduser(path.strip())
    roots = _roots(home, ops_root)
    reals = [os.path.realpath(r).rstrip(os.sep) + os.sep for r in roots]
    for q in ([p] if os.path.isabs(p) else [os.path.join(r, p) for r in roots]):
        q, real = os.path.abspath(q), os.path.realpath(q)
        if os.path.isfile(real) and any(real.startswith(r) for r in reals):
            return q
    return None


def lint(md, home, ops_root=None):
    errs = []
    for it in next_items(md) or []:
        spec = it["spec"]
        if not spec:
            errs.append("Next item %d has no Spec: line (add `Spec: <path>`, or `Spec: none` with `Why none: <reason>`)" % it["n"])
        elif spec.lower() == "none":
            if len((it["why"] or "").strip()) < 3:
                errs.append("Next item %d says Spec: none without a `Why none:` reason (3+ characters)" % it["n"])
        elif not resolve(spec, home, ops_root):
            errs.append("Next item %d: Spec path does not exist on disk (a file under the Exchange home or the ops root): %s" % (it["n"], spec[:160]))
    return errs


def spec_paths(md, home, ops_root=None):
    out, seen = [], set()
    for it in next_items(md) or []:
        if it["spec"] and it["spec"].lower() != "none":
            p = resolve(it["spec"], home, ops_root)
            if p and os.path.realpath(p) not in seen:
                seen.add(os.path.realpath(p))
                out.append(p)
    return out


def role_file(home, role):
    for p in (os.path.join(home, "rules", "roles", role + ".md"), os.path.join(home, "roles", role + ".md")):
        if role and os.path.isfile(p):
            return p
    return None
