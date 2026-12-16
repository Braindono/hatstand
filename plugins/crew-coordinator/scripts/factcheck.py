"""factcheck.py: finds the mechanically checkable claims in a message to the operator and checks them against disk and the ledger
(his order B, 12-11; spec harness-ops/projects/orchestration/specs/2026-12-11_presend-fact-check-SPEC.md rev 1, rows 1-7).
Rows:
1. absolute paths exist;
2. ids exist (m-, A-, D-, N-, C-, K-; superseded is flagged);
3. "<path> (N lines)" matches the file;
4. test counts against a (src: log) file's last "Ran N tests" line;
5. numbers tagged (src: path) appear in that file;
6. untagged computed-looking numbers are listed;
7. state words (delivered, rung, read, queued, held, published, live) are checked against the ledger.
NEVER starts a process (critic B1): it only reads files and the ledger view.
Row 7 checks a claim against what agents RECORDED (nudge.result is self-reported), not proof that delivery happened (critic H2).
A (src:) file is read only when its realpath is under ALLOWED_ROOTS, so the hook (which runs outside the sandbox) is no read oracle (critic H1). A marked item, followed by "(unchecked)", is never listed.
Interface: claims(text) -> [Claim]; check(claims, view, exists=os.path.exists, read=_read) -> [(row, line)]. Pure apart from the reads.
Depends on: stdlib; a ledger_view.View (or any object with the same methods)."""
import json
import os
import re
from collections import namedtuple

Claim = namedtuple("Claim", "row item extra")

CODE_BLOCK = re.compile(r"```.*?```", re.S)
CODE_SPAN = re.compile(r"`([^`\n]+)`")
MARK = re.compile(r"\A\s*\(unchecked\)")
SRC = re.compile(r"\(src:\s*([^)]+)\)")
TAGGED = re.compile(r"(\d[\d,]*(?:\.\d+)?%?)\s*\(src:\s*([^)]+)\)")
PATH = re.compile(r"(?<![\w:/.~-])(~/|/Users/|/private/|/tmp/|/var/|/Library/|/usr/|/opt/|/etc/)[^\s`'\"<>()\[\]{},;]*")
TMP = re.compile(r"^(/private/tmp/|/tmp/|/private/var/folders/|/var/folders/)")
FUTURE = re.compile(r"\b(will (?:write|create|make|save)|new (?:file|folder)|to be (?:written|created))\b", re.I)
IDS = re.compile(r"(?<![\w-])(m-[0-9a-f]{12}|[ADNCK]-[0-9a-f]{5})(?![\w])")
LINES = re.compile(r"\((\d[\d,]*) lines?\)|\b(\d[\d,]*) lines? (?:long|in)\b")
TESTS = re.compile(r"\bRan (\d+) tests?\b|\b(\d+) tests? (?:OK|pass(?:ed|ing)?)\b", re.I)
NUM = re.compile(r"(?<![\w.:/-])(\d[\d,]*\.\d+|\d+(?:\.\d+)?%|\d{1,3}(?:,\d{3})+|\d{3,})(?![\w.:/-]*\w)")
DATEISH = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}-\d{1,2}\b|\b\d{1,2}:\d{2}\b|\bv?\d+\.\d+\.\d+\b|\b(?:19|20)\d{2}\b")
STATE = {"delivered": "delivered", "rung": "delivered", "pinged": "delivered", "sent to": "delivered", "read": "read", "queued": "held", "held": "held"}
STATE_RX = re.compile(r"\b(delivered|rung|pinged|sent to|read|queued|held|published|live)\b", re.I)
ALLOWED_ROOTS = tuple(os.path.realpath(p) for p in (os.environ.get("TMPDIR") or "/private/tmp", "/private/tmp"))   # the plugin hook adds the workspace root from the harness home
NEG = re.compile(r"\b(not|never|no|nothing|none|without|un\w*|isn't|wasn't|hasn't)\W+(?:\w+\W+){0,2}$", re.I)   # critic N1
RELEASE = re.compile(r"\b([a-z][a-z0-9-]{2,})\s+v?(\d+\.\d+\.\d+)\b")
SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
NUMBER_LIST_MAX = 5


def src_allowed(path, roots=None):
    rp = os.path.realpath(os.path.expanduser(path))
    return any(rp == r or rp.startswith(r.rstrip("/") + "/") for r in (roots or ALLOWED_ROOTS))


def _read(path, limit=4 * 1024 * 1024):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(limit)


def _marked(text, end):
    return bool(MARK.match(text[end:end + 16]))


def _clean_path(p):
    p = p.rstrip(".:!?")
    return os.path.expanduser(p)


def _paths(text):
    """[(start, end, path)] from backtick spans (whole span, so spaces in paths work) and from bare text."""
    out, spans = [], []
    for m in CODE_SPAN.finditer(text):
        s = m.group(1).strip()
        if PATH.match(s) and " " in s and not any(c in s for c in "*?<>$|"):
            out.append((m.start(1), m.end(1), s))
            spans.append((m.start(), m.end()))
    for m in PATH.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.append((m.start(), m.end(), m.group(0)))
    return out


def _sentence_of(text, pos):
    """The sentence around pos; it ends only at ". ", "! ", "? " or a newline, so a "." inside a file name or version never splits it."""
    a = max([text.rfind(x, 0, pos) + 2 for x in (". ", "! ", "? ") if text.rfind(x, 0, pos) >= 0] + [text.rfind("\n", 0, pos) + 1, 0])
    ends = [x for x in (text.find(". ", pos), text.find("\n", pos)) if x >= 0]
    return text[a:min(ends) if ends else len(text)]


def claims(text):
    """Every checkable claim in text, in reading order, rows 1-7. Code blocks are scanned for paths and ids only."""
    text = str(text or "")
    out, prose = [], CODE_BLOCK.sub(lambda m: " " * len(m.group(0)), text)
    for s, e, p in _paths(text):
        if _marked(text, e) or any(c in p for c in "*?<>$|") or FUTURE.search(_sentence_of(text, s)):
            continue
        out.append(Claim(1, _clean_path(p), None))
    for m in IDS.finditer(text):
        if not _marked(text, m.end()):
            out.append(Claim(2, m.group(1), None))
    for m in LINES.finditer(prose):
        sent = _sentence_of(prose, m.start())
        ps = [p for _, _, p in _paths(sent)]
        if ps and not _marked(prose, m.end()):
            out.append(Claim(3, _clean_path(ps[-1]), int((m.group(1) or m.group(2)).replace(",", ""))))
    for m in TESTS.finditer(prose):
        if _marked(prose, m.end()):
            continue
        src = SRC.search(_sentence_of(prose, m.start()))
        out.append(Claim(4, int(m.group(1) or m.group(2)), _clean_path(src.group(1).strip()) if src else None))
    tagged = {m.start(1) for m in TAGGED.finditer(prose)}
    for m in TAGGED.finditer(prose):
        if not TESTS.search(prose[max(0, m.start() - 12):m.end()]):
            out.append(Claim(5, m.group(1), m.group(2).strip()))
    masked = DATEISH.sub(lambda m: " " * len(m.group(0)), CODE_SPAN.sub(lambda m: " " * len(m.group(0)), prose))
    masked = PATH.sub(lambda m: " " * len(m.group(0)), IDS.sub(lambda m: " " * len(m.group(0)), masked))
    masked = re.sub(r"https?://\S+", lambda m: " " * len(m.group(0)), masked)
    for m in NUM.finditer(masked):
        nxt = masked[m.end():m.end() + 24]
        if m.start() in tagged or _marked(masked, m.end()) or TESTS.match(masked[m.start():m.start() + 24]) \
                or re.match(r"\s*(?:lines?|tests?)\b", nxt) or (re.search(r"\bper\s+$", masked[max(0, m.start() - 6):m.start()])
                                                                 and m.group(0).replace(",", "") in ("100", "1000", "10000", "1000000")):
            continue
        out.append(Claim(6, m.group(0), None))
    for m in STATE_RX.finditer(prose):
        word, sent = m.group(1).lower(), _sentence_of(prose, m.start())
        if NEG.search(prose[max(0, m.start() - 30):m.start()]) or _marked(prose, m.end()):
            continue
        if word in STATE:
            for i in IDS.findall(sent):
                if i.startswith("m-"):
                    out.append(Claim(7, i, word))
        else:
            for name, ver in RELEASE.findall(sent):
                out.append(Claim(7, "%s %s" % (name, ver), word))
    return out


def _last_ran(text):
    ms = re.findall(r"\bRan (\d+) tests?\b", text)
    return int(ms[-1]) if ms else None


def _in_file(number, text):
    n = number.rstrip("%")
    plain = n.replace(",", "")
    if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(n), text) or re.search(r"(?<![\d.])%s(?![\d])" % re.escape(plain), text):
        return True
    try:
        want = float(plain)
    except ValueError:
        return False
    try:
        vals = []
        def walk(o):
            if isinstance(o, dict):
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
            elif isinstance(o, (int, float)) and not isinstance(o, bool):
                vals.append(float(o))
        walk(json.loads(text))
        return any(abs(v - want) < 1e-9 for v in vals)
    except ValueError:
        return False


def check(cl, view, exists=os.path.exists, read=_read):
    """-> [(row, line)] one line per failing claim; row 6 lines are capped at NUMBER_LIST_MAX plus a count line."""
    out, nums, seen = [], [], set()
    for c in cl:
        key = (c.row, c.item, c.extra)
        if key in seen:
            continue
        seen.add(key)
        if c.row == 1:
            if not TMP.match(c.item) and not exists(c.item):
                out.append((1, "path not found: %s" % c.item))
        elif c.row == 2:
            i = c.item
            known = view.message(i) if i.startswith("m-") else view.approval(i) if i.startswith("A-") else view.corpus(i)
            if not known:
                out.append((2, "id not found: %s" % i))
            elif not i.startswith(("m-", "A-")) and view.superseded(i):
                out.append((2, "id superseded: %s (cite its successor)" % i))
        elif c.row == 3:
            try:
                n = read(c.item).count("\n")
                if n != c.extra:
                    out.append((3, "line count: %s has %d, message says %d" % (c.item, n, c.extra)))
            except OSError:
                out.append((3, "line count: cannot read %s" % c.item))
        elif c.row == 4:
            if c.extra is None:
                nums.append("%d tests (tag the log with (src: path))" % c.item)
                continue
            if not src_allowed(c.extra):
                out.append((4, "src outside the allowed roots: not checked"))
                continue
            try:
                got = _last_ran(read(c.extra))
            except OSError:
                got = None
            if got != c.item:
                out.append((4, "tests: %s says %s, message says %d" % (c.extra, got if got is not None else "no 'Ran N tests' line", c.item)))
        elif c.row == 5:
            src = c.extra
            if not (src.startswith("/") or src.startswith("~")):
                out.append((5, "src command not rechecked: %s" % c.item))
                continue
            if not src_allowed(src):
                out.append((5, "src outside the allowed roots: not checked"))
                continue
            try:
                if not _in_file(c.item, read(os.path.expanduser(src))):
                    out.append((5, "src mismatch: %s not in %s" % (c.item, src)))
            except OSError:
                out.append((5, "src mismatch: cannot read %s" % src))
        elif c.row == 6:
            nums.append(c.item)
        elif c.row == 7:
            if c.extra in STATE:
                want, i = STATE[c.extra], c.item
                if want == "read":
                    if not view.read(i):
                        out.append((7, "state: %s is not read in the ledger" % i))
                elif view.outcome(i) != want:
                    out.append((7, "state: %s is not %s in the ledger (it is %s)" % (i, c.extra, view.outcome(i) or "unreported")))
            else:
                name, ver = c.item.rsplit(" ", 1)
                if not view.release(name, ver):
                    out.append((7, "state: %s %s has no release record" % (name, ver)))
    for n in nums[:NUMBER_LIST_MAX]:
        out.append((6, "unverified number: %s (tag a src or mark it (unchecked))" % n))
    if len(nums) > NUMBER_LIST_MAX:
        out.append((6, "unverified numbers: %d more" % (len(nums) - NUMBER_LIST_MAX)))
    return out
