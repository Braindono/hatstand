**SUPERSEDED 11/22 (envoy): the plugin tree (crew-coordinator 0.27.1, curator commit 545fa45, passed at 9f6f96f) is the only copy that ships. Do not change this folder.**

# mistake_capture modules (0.27.1 hotfix items 3, 2, 1; spec Exchange/projects/research/plans/2026-11-22_mistake-capture-enforcement.md)
| Module | Purpose | Interface | Depends on | Owner |
|---|---|---|---|---|
| mistake_schema.py | Item 3: a mistake-tagged record needs one of visible or hindsight, an Act line, Found by, Kind claim or code, and a model, or it is refused | is_mistake, fields, problems | stdlib | ops-coder |
| mistake_pointer.py | Item 2: the harness writes Session, Line and Model into the record from the agent's bound session; the writer's own values are discarded | find_transcript, line_count, stamp | stdlib | ops-coder |
| mistake_prepare.py | The one call site for items 2 and 3 (harness_record): refuses or returns the stamped body | prepare, MistakeRefused | the two above | ops-coder |
| correction_cues.py | Item 1: does his message correct the agent (pure; praise, quotes, pasted text and peer messages never match) | match | stdlib | ops-coder |
| correction_hook.py | Item 1: UserPromptSubmit hook script; on a hit writes a candidate spool line pointing at the agent's previous turn and tells the agent to add one line | run, main | correction_cues | ops-coder |
| mistake_verify.py | Item 1: checks a spool candidate against the agent's own transcript (assistant line N matches the act; his quoted words appear in a later user line) | verify | stdlib | ops-coder |
| mistake_ingest.py | Item 1: sync-time turn of verified spool lines into candidate records; atomic claim of the spool, no line lost or filed twice, no writes through symlinks, forged lines to mistake_spool.rejected.jsonl | ingest | mistake_pointer, mistake_verify | ops-coder |
Integration (curator, 0.27.1): see harness_call_sites.md. Files: spool `Exchange/_harness/mistake_spool.jsonl` (done lines in `mistake_spool.done.jsonl`), dedupe marks in `_harness/mistake_seen/`.
