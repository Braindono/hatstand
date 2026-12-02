# Call sites for the curator (0.27.1). Copy the modules (now seven: add mistake_verify.py) into the plugin's scripts/ folder; harness.py itself grows only by these call sites.
1. hooks/hooks.json, UserPromptSubmit: add `{"hooks": [{"type": "command", "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/correction_hook.py\"", "timeout": 5}]}`. The script never fails the prompt and takes no ledger lock.
2. scripts/mcp_server.py, harness_record branch, before `h.record(...)` (items 2 and 3, one block):
```
import mistake_prepare as MP          # top of file
...
if MP.mistake_schema.is_mistake(a.get("tags")):
    st_ = h.state(); ag_ = st_.agents.get(h.resolve(st_, a["agent"], follow=False)) or {}
    body_ = a.get("body", "")
    try:
        sids_ = [s for s in (ag_.get("session_id"), ag_.get("host_session_id")) if s]
        body_ = MP.prepare(a.get("tags"), body_, ag_.get("model"), next((s for s in sids_ if MP.mistake_pointer.find_transcript(s)), sids_[0] if sids_ else None))
    except MP.MistakeRefused as e:
        raise H.HarnessError(str(e))
    a = dict(a, body=body_)
```
Check first which of session_id and host_session_id is the transcript file's name (this seat: transcript file 00000000... is the Claude Code session id).
3. harness.py sync (beside the lesson spool ingest): `mistake_ingest.ingest(self.home, lambda sid: st.sessions.get(sid), lambda ag, t, b, tags: self._record(ag, "note", t, b, tags))`.
4. Tag ontology: add mistake, visible, hindsight, candidate, round7 (record warns today).
5. Tests: tests/test_mistake_capture.py (11 tests, 3.14 and 3.9.6) moves with the modules; add one integration test through the real harness_record once wired (refusal text, stamped Session/Line/Model).
