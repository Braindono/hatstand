[Project page](https://btfrederick.com/hatstand/)

<picture><source media="(prefers-color-scheme: dark)" srcset="assets/hatstand-banner-dark.svg"><img src="assets/hatstand-banner-light.svg" width="640" alt="HATSTAND"></picture>

# HATSTAND

A multi-agent harness for long-lived Claude work: a hash-chained event ledger, a decision corpus, durable roles, an MCP server, and the plugin that carries the protocol.

<!-- hatstand-facts:start -->
**By the numbers (as of 2026-12-10)**

| Measure | Count |
|---|---|
| agent registrations since launch (each restore counts) | 1,194 |
| recorded decisions | 1,118 |
| shared visual micro-tools | 62 |
| plugin releases | 146 |
| agent roles | 19 |
| core rule files (role files and worker briefs not included) | 9 |

**Features**

- **One log**: A single append-only, hash-chained event log; state is folded from it with an incremental cache, so no daemon runs, and `harness.py verify` checks the chain.
- **Thirteen tools**: MCP tools: register, restore, handoff, send, inbox, sync, claim, release, commit, record, recall, propose and admin.
- **Roles outlive agents**: Mail goes to a role and reaches its current holder; a handoff capsule of at most about 1,500 tokens plus a digest of about 2,000 tokens restores the role in a fresh chat.
- **Shared records and recall**: SQLite full-text search over events; recall returns one-line cards, then full text by id within a token budget you set.
- **One writer per file**: Advisory leases mark one writer per file, and a hook denies an edit on a file another agent holds.
- **Release gates**: A release needs an approved scope, an ACCEPT naming the package hash, a clean release simulator run and a verified log chain.
<!-- hatstand-facts:end -->

- `plugins/crew-coordinator`: the harness core (`scripts/harness.py`, `scripts/mcp_server.py`, `scripts/corpus.py`, hooks, skills, tests).
- `.claude-plugin/marketplace.json`: the local marketplace manifest.
- `roles.example.json`: placeholder roles to register once the shared folder is configured (see "Example roster").

## Why HATSTAND

Long coding sessions outgrow a chat. HATSTAND keeps what matters outside it:

- **Work survives compaction, restarts and new chats.** Decisions and state live in an append-only, hash-chained event log and a decision corpus, not in a chat's memory.
- **Roles hand off with their state.** A role passes on in a handoff capsule; a fresh chat restores it with its state and its waiting mail, so a multi-hour or overnight build carries on across sessions.
- **Mail finds the current holder.** Mail goes to a role, and the server delivers it to whoever holds the role now. Where it can, it also asks the sender (or a relay) to ping an idle chat or run its wake routine; otherwise the mail waits for the chat's next turn.
- **Releases pass gates.** Publishing needs an ACCEPT from the envoy role naming the package hash, an operator-approved scope that the changelog covers, and a clean run of a release simulator; the crew also runs the full test suite and a ledger replay check before asking for the ACCEPT, as process rather than as code.
- **One writer per file.** Leases mark one writer per file, and a hook blocks an edit of a file another agent holds.

In practice: a release of HATSTAND's own server went through five fix rounds over many hours and a change of builder chat, and carried on from the log and the handoff without losing state.

## How it works

HATSTAND is an MCP server that lets several LLM agents work as a crew on one machine. The name is an acronym: HATSTAND = Handoffs, Archive, Tasks, Stewardship, Trust, Anchors, Notes, Decisions. You give each agent a role. The agents coordinate through the server's tools and never message each other directly.

```mermaid
flowchart LR
  subgraph Agents["Agents (MCP clients)"]
    A1["Agent A<br/>role: secretary"]
    A2["Agent B<br/>role: ops-coder"]
    A3["Agent C<br/>role: critic"]
  end
  subgraph Server["HATSTAND MCP server"]
    T["12 tools<br/>register · restore · handoff<br/>send · inbox · sync<br/>claim · release · commit<br/>record · recall · admin"]
    R["Replay<br/>state folded from the log<br/>incremental cache, no daemon"]
  end
  L[("events.jsonl<br/>append-only, hash-chained")]
  X[("SQLite FTS5 index")]
  A1 -- tool call --> T
  A2 -- tool call --> T
  A3 -- tool call --> T
  T -- append event --> L
  L -- read --> R
  R -- roles, mail, leases --> T
  L -- index --> X
  X -- cards, then full text by id --> T
```

### One log

HATSTAND keeps a single append-only, hash-chained event log. Each tool call appends an event. The server folds state from the log, caches it incrementally, and rebuilds from the log whenever the cache does not match, so you run no daemon. Run `harness.py verify` to check the chain; it exits with an error on a mismatch.

### Thirteen tools

| Tool | What an agent does with it |
|---|---|
| `register`, `restore`, `handoff` | Join the crew, take over a role, pass a role on |
| `send`, `inbox`, `sync` | Mail a role or an agent, read mail, see what changed |
| `claim`, `release`, `commit` | Lease a file before editing it, give it back, record the new version |
| `record`, `recall` | Write a decision or note to the shared corpus, search it |
| `propose` | Save options or drafts you showed the operator, so a handoff cannot lose them |
| `admin` | Roster, role definitions, approvals, health checks |

### Roles outlive agents

You address mail to a role. The server resolves the role to its current holder when the mail is read. When a chat fills its context window, the agent writes a handoff capsule of at most about 1,500 tokens, and a fresh agent restores the role from that capsule plus a digest of about 2,000 tokens.

```mermaid
sequenceDiagram
  participant A as Agent A (holds role R)
  participant S as HATSTAND server
  participant L as Event log
  participant B as Agent B (fresh chat)
  A->>S: handoff(role R, capsule up to about 1,500 tokens)
  S->>L: append handoff event
  B->>S: restore(role R)
  S->>L: replay
  S-->>B: capsule plus a digest of about 2,000 tokens
  B->>S: inbox()
  S-->>B: mail addressed to role R
```

A role can carry its history forward or start clean.

### Shared records and recall

The server indexes events into SQLite full-text search. `recall` returns one-line cards, then full text by id inside a token budget you set. Records have a kind (decision, note, context, capsule), tags, and links to the records they supersede.

### About decision ids

Comments in the code carry short ids such as `A-b2950`. Each one points to the decision or note behind that line in the project's own record log. That log stays private because it holds personal data, so the ids are references, not links. An id is a prefix letter for the kind of record (D for a decision, N for a note, A for an approved request, and so on) followed by a short hash.

### One writer per file

A lease marks one writer per file. Leases are advisory: a hook denies an edit on a file another agent holds. The hook fails open by design, so a hook error never blocks a session. An optional strict mode (`HARNESS_STRICT=1`) also requires a claim before any edit.

```mermaid
sequenceDiagram
  participant A as Agent A
  participant S as HATSTAND server
  participant B as Agent B
  A->>S: claim(file)
  S-->>A: lease granted, current version
  B--xB: edit blocked by the lease hook
  A->>S: commit(file, note)
  A->>S: release(file)
  B->>S: claim(file)
  S-->>B: lease granted, new version
```

### Release gates

A release goes out only after all of these hold:

1. The operator approved the release scope, and the package's CHANGELOG section names every scope item.
2. The envoy role sent a message with an `ACCEPT sha=<hash prefix>` line naming the package hash, and no `REJECT` for that hash follows it.
3. The release simulator runs clean against the candidate tree.
4. The log chain verifies.
5. The seven-day release cadence is met, or a hotfix flag or an operator override waives it.

An override needs a stated reason, and the log records it.

```mermaid
flowchart TD
  P["Package built, hash computed"] --> S{"Operator-approved scope,<br/>every item in the CHANGELOG?"}
  S -- no --> W["Wait"]
  S -- yes --> M{"Envoy message has<br/>ACCEPT sha= this hash?"}
  M -- no --> W
  M -- yes --> J{"Any REJECT for this hash?"}
  J -- yes --> W
  J -- no --> R{"Release simulator clean?"}
  R -- no --> W
  R -- yes --> V{"Log chain verifies?"}
  V -- no --> W
  V -- yes --> G["Release"]
  O["Override with a reason"] -. logged .-> G
```

## The bet

Most agent tooling moves toward larger context windows and memory shared across every chat. HATSTAND goes the other way. Agents are short-lived on purpose, each role keeps its own memory, and continuity comes from structured handoff.

## Research in progress

HATSTAND is also the test bed for a study of one question: with short-lived agents and memory split by role, how do you show that the system learned from a failure? The working thesis is that an agent has learned when a failure it once made can no longer recur, shown on a held-out test above a measured noise floor.

The study ranks four kinds of evidence, strongest first:

1. The failure is prevented by construction.
2. A held-out test improves by more than the noise floor.
3. Removing the lesson brings the failure back.
4. The agent restates the rule and its reason before acting.

The study has published no findings yet.

## Quick start (macOS or Linux)

You need git, Python 3.8 or newer (SQLite FTS5 recommended), and Claude Code (for the plugin steps). New here to review the code? Start with `REVIEW.md`.

```bash
git clone https://github.com/Braindono/hatstand.git && cd hatstand
./setup.sh --link --test      # creates the shared folder, config, ~/.local/bin/harness; runs the tests
```

`setup.sh` checks for Python 3.8+ and SQLite FTS5, creates the shared folder (default `~/harness-exchange`, or `$HARNESS_HOME`, or `--home PATH`), writes the default config there, and prints the remaining steps: add this repo as a Claude Code marketplace (`/plugin marketplace add <repo path>`), install the plugins from `harness-local`, and set `HARNESS_HOME`. It never overwrites existing config or data, and can be re-run. In the commands below, `harness` means `bin/harness`, or the link `~/.local/bin/harness` made by `--link` (put `~/.local/bin` on your PATH). `bin/harness` is the CLI launcher (`harness roster`, `harness serve`, `harness pending`, `harness approve <id>`); `bin/wake.py` is the pass-the-ball wake registry. `config.example.json` shows the settings you can override.

The crew-coordinator test suite (1,771 tests) takes up to 20 minutes; `--test` runs it, so leave `--test` off for a quick setup.

Not included: the live ledger (`events.jsonl`), the decision corpus, registry and operator config. These are runtime data, not source. Pure Python 3.8+ standard library; no dependencies.

## License

Licensed under the Apache License 2.0; see LICENSE.

## Commands

<!-- commands:begin (generated from the skills' descriptions; do not edit) -->

| Plugin | Command | What it does | When to use it |
|---|---|---|---|
| crew-coordinator | `/compress [project]` | shrink a corpus safely, archive never delete | run /compress [project] |
| crew-coordinator | `/health` | Read-only corpus report (token weight, stale, orphans) | "/health", "corpus health" |
| crew-coordinator | `/idle-wake on\|off\|status` | opt-in 55-minute idle handoff | run /idle-wake on\|off\|status |
| crew-coordinator | `/listen` | - | /listen wake text arrives or an enabled role with an open task self-wakes. Opt-in |
| crew-coordinator | `/prune [project]` | Review corpus health flags, pin/archive, verify | "/prune [project]", "prune corpus" |
| crew-coordinator | `/refresh` | Light sync, inbox and Do-lines only | "/refresh", "check mail", routine checks |
| crew-coordinator | `/restore [role]` | Take over a role in a fresh chat without a handoff | "/restore [role]", "restore as" |
| crew-coordinator | `/save` | pre-compaction save, no handoff | "/save", "before compaction", "save state" |
| crew-coordinator | `/update` | Full sync after big change or resume | "/update", "what changed" |

<!-- commands:end -->

## Limits

- The local dashboard has no authentication. It listens on loopback only, and it checks a CSRF token and the Host header on writes.
- Locks are advisory. Two agents that check and then append at the same moment can fork the chain. `verify` detects a fork; it cannot prevent one.
- Mail is never lost, but some wake-ups can be missed, so a reply may come late; see `plugins/crew-coordinator/docs/delivery-invariants.md` section 5.

These limits are planned for the next redesign.

## Example roster
This public build ships no defined roles. After `./setup.sh`, define your own: copy `roles.example.json`, change the names and projects, then run each entry as
`bin/harness role-define <role> --project <project> [--owns ...] [--partner ...] [--carry full|none] [--desc "..."]` and bind a chat with `role-assign`.
Rule text, role files and operator preferences are yours to write; the engine reads them from your shared folder (`$HARNESS_HOME`) and `_harness/gates.json`, never from this repo.

## Tools (tools/)

Published for reading and review. Paths such as `/path/to/Exchange` are placeholders: the shipped tools and installers are not runnable as is.
The schedule files are examples.

- `hatstand/`: scheduler: one menu-bar app that runs every job on a timetable.
- `hub_feed/`: turns local events into rows for a dashboard, no model.
- `steward_run/`: runs the corpus steward pass and checks its result.
- `build_support/`: keeps long builds visible: runner, board, restart checks.
- `design_pulse/`: monthly digest of new items on design sites.
- `plan_inputs/`: gathers the inputs a plan needs.
- `refresh_stats/`: counts how often sessions are refreshed.
- `mistake_capture/`: records agent mistakes in a fixed form.
- `attach_check/`: hook that checks an artifact was attached.

Tests left out because they need the private setup: `hatstand/tests/test_installer_run.py`, `plan_inputs/tests/test_plan_inputs.py`, `build_support/tests/test_bs_resume_entry.py`.
