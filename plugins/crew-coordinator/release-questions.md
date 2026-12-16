# Release questions

One question per change against the installed release. Answer every one; the gate fails on a blank answer.

## Q-e8a35681 gate: hooks/hooks.json
Gate file changed: hooks/hooks.json. How does the installed simulator still catch a bad tree with this change?
Answer: hooks/hooks.json gains the order A gate entries: SessionStart restore_gate.py start, PreToolUse '*' restore_gate.py pre and cap_gate.py gate, PostToolUse '*' restore_gate.py post (timeout 5 each); no existing entry is changed. The installed simulator is not a hooks entry and does not run from hooks.json, so it still catches a bad tree through its own invariants I1 to I9 and the critic's I7 file; the candidate's hooks are proven to run by tools/hook_cases.py and the I6 matrix row.

## Q-2fdafb4f hook: PostToolUse::*::python3 "${CLAUDE_PLUGIN_ROOT}/scripts/restore_gate.py" post
Hook changed: PostToolUse matcher '*'. Which tool calls does it now see, and what if it fails?
Answer: Every tool call's result. It acts only for a session with a restore-gate record that is still closed: it notes a start-up file read or a register or restore banner. On any error it prints nothing and exits 0, so the tool is not affected; the worst case is a step not counted.

## Q-6d4a4fd9 hook: PreToolUse::*::python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cap_gate.py" gate
Hook changed: PreToolUse matcher '*'. Which tool calls does it now see, and what if it fails?
Answer: Every tool call, before it runs. It reads one small state file and refuses only when this session or worker has a token cap at 100% or more and the mode is enforce (observe for the first 3 days); harness_send and a few hand-back calls stay open. Any error exits 0 with no output, so the call proceeds (fails open).

## Q-6ff8950d hook: PreToolUse::*::python3 "${CLAUDE_PLUGIN_ROOT}/scripts/restore_gate.py" pre
Hook changed: PreToolUse matcher '*'. Which tool calls does it now see, and what if it fails?
Answer: Every tool call, before it runs. It acts only for a freshly started role session in a harness project whose start-up steps are not done: it refuses edits, harness_send to anyone but the envoy, and harness_record other than a mistake note; everything else passes. Observe for the first 3 days, then enforce. Any error exits 0 with no output (fails open, logged as no gate state on the next call).

## Q-73f2899a hook: SessionStart::None::python3 "${CLAUDE_PLUGIN_ROOT}/scripts/restore_gate.py" start
Hook changed: SessionStart matcher None. Which tool calls does it now see, and what if it fails?
Answer: SessionStart (every source), no tool calls. It writes one state record: armed for startup or clear, marked skip for resume and compact, nothing for subagents or other projects. If it fails, the session is not gated and pre logs 'no gate state' once.

## Q-a725611c write: scripts/attach_hook.py::ok_log#5a5777df
File write changed in scripts/attach_hook.py::ok_log (2 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: <home>/_harness/attach_ok.jsonl, append only (mode 0600, O_NOFOLLOW). The file is new with this release and owned by the package; an existing file is appended to, never truncated, and a link at that path is refused.

## Q-322e2327 write: scripts/cap_gate.py::gate#944cc09b
File write changed in scripts/cap_gate.py::gate (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: <home>/_harness/cap_gate/deny_log.jsonl, append only (0600, O_NOFOLLOW), in the package's own folder; a link as the folder or the file is refused and nothing is truncated.

## Q-63ec9309 write: scripts/cap_gate.py::post#944cc09b
File write changed in scripts/cap_gate.py::post (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: <home>/_harness/cap_gate/deny_log.jsonl (and the cap_gate log), append only (0600, O_NOFOLLOW) in the package's own folder; existing lines are kept and a link is refused.

## Q-445f5d04 write: scripts/restore_gate.py::attached#9aad85b7
File write changed in scripts/restore_gate.py::attached (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: Reads only: attach_ok.jsonl is opened for reading (the last part of the file) and nothing is written.

## Q-d462ce60 write: scripts/restore_gate.py::folder#4f984e42
File write changed in scripts/restore_gate.py::folder (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: Creates <home>/_harness/restore_gate/ (0700) if absent; an existing folder is left as it is and a link at that path raises, so nothing is written through it.

## Q-87c0cfcc write: scripts/restore_gate.py::log#944cc09b
File write changed in scripts/restore_gate.py::log (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: <home>/_harness/restore_gate/log.jsonl, append only (0600, O_NOFOLLOW); existing lines are kept and a link is refused.

## Q-3ad465ac write: scripts/restore_gate.py::pre#e9abd7ea
File write changed in scripts/restore_gate.py::pre (1 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: An empty marker <home>/_harness/restore_gate/<session>.json.nolog, created once when an in-project session has no record. The name carries a checked session id inside the package's own folder; if the marker exists it is not opened again.

## Q-62449258 write: scripts/restore_gate.py::save#5208da4f
File write changed in scripts/restore_gate.py::save (2 line(s)). Which path does it write, and what if that path already holds local data the package does not own?
Answer: <home>/_harness/restore_gate/<session>.json, written through a temp file (0600, O_NOFOLLOW) and os.replace. Only this package writes there; the session id is shape-checked, and replacing a link replaces the link itself, not its target.

## Q-af2d5b23 event: scripts/harness.py::_release_gate#256717b7
store.append( call, or a function that holds one, changed in scripts/harness.py::_release_gate (4 line(s)): a new field or changed payload on an event type. Who reads it, and is docs/EVENTS.md current?
Answer: The release.sim event payload has the same fields as before (ok, checks, failed, questions, open_questions, seconds, fence_log); only the failed list can now also hold 'G simulator ran no checks: <reason>'. Readers: the state fold (sim_pass_codes counts a run only when ok is true) and nothing new, so docs/EVENTS.md needs no change and is left alone (it is pinned by sha in hatstand_guard.py).

## Q-bbcdacb4 gate: scripts/harness.py::_release_gate
Gate function changed: scripts/harness.py::_release_gate. How does the installed simulator still catch a bad tree?
Answer: _release_gate only got stricter: it adds a failure when the report has an error or no checks, and its outer time limit is now 2400 s. The installed simulator does not depend on this function, so it still judges a bad tree by its own invariants; the new test in tests/test_c220_gate.py fails when the two new lines are removed (critic mutation run).

## Q-dee56b66 gate: scripts/release_sim.py
Gate file changed: scripts/release_sim.py. How does the installed simulator still catch a bad tree with this change?
Answer: The only change to release_sim.py is the default child limit, 300 s to 900 s. No check, fence rule or question rule changed, so the installed simulator catches the same bad trees; a child that still runs over now ends in a refusal instead of a silent pass.
