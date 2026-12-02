"""correction_cues: item 1 of the 0.27.1 hotfix. Decides whether the operator's message corrects the agent. Pure, no model. Depends on: stdlib.
Interface: match(text) -> {"cue": name, "quote": <the matching sentence, at most 300 characters>} or None.
Cue list and praise rule: the guru's (see CUES). Only his own words count: unclosed or closed system reminders, pasted content, relayed session messages and quoted lines (starting with >) are removed
first (find-based, linear); text in quotation marks is ignored; a message over 200 KB or a slash command never matches; each SENTENCE over 1500 characters
is skipped. A sentence is also skipped when it thanks or praises ("I said thanks", "why did you do that so fast, great"), is a request ("can you", "please")
or an aside ("as I said earlier"). "..., but you forgot X" is split so the praise before the "but" does not hide the correction. A hit only files a CANDIDATE."""
import re

# The cues were chosen and checked on sample correction messages.
CUES = [(k, re.compile(v, re.I)) for k, v in (
    ("why_agent_did", r"\bwhy (did|didn'?t|did not|was|wasn'?t|were|weren'?t|is|isn'?t|does|doesn'?t) (you|it|the|this|that|they|only|my|a|an)\b"),
    ("did_you_ask", r"\bdid you (ask|check|verify|test|read)\b"),
    ("not_as_asked", r"\bnot (updated |done |built |set up )?(as how|as|how|what) I (had )?(asked|requested|instructed|said|wanted)"),
    ("i_instructed", r"\bI (instructed|told|asked) you\b|(?<!as )\bI said\b"),
    ("supposed_to", r"\b(were|was|is|are) supposed to\b"),
    ("should_not", r"\bshould(n'?t| not) (be|have)\b"),
    ("still_wrong", r"\bstill (does ?n[o']t|is ?n[o']t|not|showing|see|feels|has|looks|above|below)\b"),
    ("i_dont_see", r"\bI (don'?t|do not|can'?t|cannot) see\b"),
    ("looks_bad", r"\b(looks|is|seems|feels) (a little |quite |still )?(stale|off|wrong|broken|messy|cluttered)\b"),
    ("wrong", r"(?<!if I'm )(?<!if I am )\bwrong\b(?! to\b)"),
    ("unnecessary", r"\b(unnecessary|redundant|meaningless|unacceptable|abnormally)\b"),
    ("removed_broke", r"\byou (have |'ve )?(completely )?(removed|broke|broken|deleted|purged|overwrote)\b|\bpurged?\b"),
    ("roll_back", r"\broll ?back\b|\brevert\b"),
    ("dont_understand", r"\bI (don'?t|do not) understand (the|why|how)\b"),
    ("unchanged", r"\b(is|was|are) unchanged\b|\bdoes ?n[o']t appear\b|\bdid ?n[o']t (work|change|update)\b"),
)]
KEEP_ON_PRAISE = ("why_agent_did", "not_as_asked", "supposed_to")
PRAISE = re.compile(r"\b(congratulations|congrats|great job|well done|thank(s| you))\b", re.I)      # a praise message is dropped unless it also asks why or what was wanted
SENT_PRAISE = re.compile(r"\b(great|nice|perfect|awesome|excellent|brilliant|love (it|this)|good job|cool)\b", re.I)    # "why did you do that so fast, great": the sentence itself praises
SKIP = re.compile(r"^(This session is being continued|Background \(from)", re.I)
REQUEST = re.compile(r"^\s*(can|could|would|will) you\b|^\s*please\b|^\s*as i (said|mentioned|told)\b", re.I)
QUOTED = re.compile(r"\"[^\"\n]{0,300}\"|“[^”\n]{0,300}”|'[^'\n]{3,300}'(?=\W|$)")
TAGS = [("<pasted_content", "</pasted_content"), ("<system-reminder", "</system-reminder"), ("<cross-session-message", "</cross-session-message")]
MAX_MSG, MAX_SENT = 200_000, 1500


def _strip_tag(t, open_, close):
    out, i = [], 0
    while True:
        a = t.find(open_, i)
        if a < 0:
            out.append(t[i:])
            return "".join(out)
        out.append(t[i:a])
        b = t.find(close, a)
        if b < 0:
            return "".join(out)                              # unclosed: drop to the end (linear, no regex backtracking)
        e = t.find(">", b)
        i = (e + 1) if e >= 0 else len(t)


def own_words(text):
    t = str(text or "")
    for o, c in TAGS:
        t = _strip_tag(t, o, c)
    return "\n".join(ln for ln in t.splitlines() if not ln.lstrip().startswith(">"))


def match(text):
    raw = str(text or "")
    if not raw.strip() or len(raw) > MAX_MSG or raw.lstrip().startswith("/") or SKIP.match(raw.strip()):
        return None
    t = own_words(raw).strip()
    hits = []
    for sent in re.split(r"(?<=[.!?])\s+|\n+", t):
        sent = sent.strip()
        if not sent or len(sent) > MAX_SENT or REQUEST.search(sent):
            continue
        low = QUOTED.sub(" ", sent)
        for name, rx in CUES:
            if rx.search(low):
                if name == "why_agent_did" and SENT_PRAISE.search(low):
                    continue
                hits.append((name, sent))
                break
    if not hits:
        return None
    if PRAISE.search(t) and not any(n in KEEP_ON_PRAISE for n, _ in hits):
        return None
    return {"cue": hits[0][0], "quote": hits[0][1][:300]}
