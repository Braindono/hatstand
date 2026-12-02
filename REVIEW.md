# Reviewing HATSTAND

HATSTAND is a server that lets several long-lived LLM agents work as a crew on one machine.
It keeps their handoffs, mail, decisions and file leases in an append-only, hash-chained event log, outside any chat.
It is one person's working system, published so others can read and question it.

## Where to start reading

Engine first, in `plugins/crew-coordinator`:

1. `README.md` and `skills/protocol`: the rules agents follow.
2. `scripts/harness.py`: the event log, replay, roles, mail, leases and approvals.
3. `scripts/mcp_server.py`: the tools agents call.
4. `scripts/corpus.py`: decisions, notes and recall.
5. `hooks/`: what runs around an agent's tool calls.
6. `tests/`: behaviour in examples.

Then the scheduler, in `tools/hatstand`: `MODULES.md`, `hatstand_schedule.py` (when a job is due), `hatstand_runtime.py` (how it runs), `HATSTAND.swift` (the menu-bar app).

## Trust and security model

- Agents coordinate through the server's tools (a CLI offers the same). Changes are recorded as events.
- The log is append-only and hash-chained; `harness.py verify` checks the chain.
- The operator is the authority. Some actions wait for an operator approval typed in a terminal; the server's tools cannot grant it. The plugin README says what this does and does not protect against.
- Releases of the server pass gates before they are published.
- Your data lives in a shared folder you choose, not in this repository.
- The optional dashboard listens on the local machine only.

The "Limits" section of the main README says what this design does not promise.

## Out of scope

The files under `tools/` are for reading. Their paths and ids are placeholders, and they are not runnable as shipped.

## Running the tests

On macOS or Linux, with git and Python 3.8 or newer (the tests were last run on 3.9 and 3.14):

```bash
cd plugins/crew-coordinator
python3 -m unittest discover -s tests -q
```

The suite takes a while (allow 20 minutes).
