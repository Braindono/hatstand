# steward_run: MODULES (owner ops-coder; stdlib, the claude CLI; DRAFT, not scheduled yet)
Purpose: run the weekly corpus-steward pass with a pinned model (Haiku by default) as a HATSTAND job, replacing the app task corpus-steward-pass (no model field).
| Module | Purpose | Interface | Depends on |
|---|---|---|---|
| steward_run.py | claude -p with the prompt, --model, narrow --allowedTools, no API key in env, 45-min timeout | python3 steward_run.py [--dry-run]; env STEWARD_MODEL, CLAUDE_BIN | claude CLI |
| steward_prompt.md | The steward prompt, copied from ~/.claude/scheduled-tasks/corpus-steward-pass/SKILL.md on 11-26 (edit here once the app task is off) | data | none |
