# design_pulse modules (owner: ops-coder)
| module | purpose | interface | depends on |
|---|---|---|---|
| design_pulse.py | Monthly no-model digest of six design sources, notice to design-system (resends if not marked .sent; exit 1 if nothing written or sent) | `[--dry-run]` | stdlib, harness.py (send) |
| install_pulse.py | Add or remove the weekly HATSTAND job (his --apply) | `[--remove] [--apply] [--ignore JOB]` | build_support install_proof2, install_resume |
| tests/test_design_pulse.py | 17 tests, no network | `python3 -m unittest tests.test_design_pulse` | |

A source that stays under a third repeats a CHECK line every month: once you have looked at the site, move its file out of `pulse/snapshots/` (archive it) and the next run takes the new list.
