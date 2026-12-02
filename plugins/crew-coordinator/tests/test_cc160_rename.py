"""cc 0.16.0 group 2: role rename with aliases (D-85cbc). Old names resolve; history replays under the new names.
Run: python3 -B tests/test_cc160_rename.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import harness as H
import mcp_server as M

MODEL = "claude-sonnet-5-5"


class Rename(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.h = H.Harness(self.home)






    def test_new_holder_does_not_get_history_as_unread(self):
        import copy
        self.h.role_define("operator", "ops-coder", "orchestration")
        a = self.h.register(project="orchestration", model=MODEL, role="ops-coder")["id"]
        s = self.h.register(project="orchestration", model=MODEL)["id"]
        r = self.h.send(s, "role:ops-coder", "old", subject="s", kind="task")
        evs = copy.deepcopy(self.h.store.read_all())
        ev = [x for x in evs if x["type"] == "message.sent"][-1]
        ev["data"]["to"] = ["role:claude-code"]
        ev["ts"] = "2026-10-12T00:00:00.000Z"
        st = H.State(evs)
        self.assertNotIn(r["id"], self.h._inbox_ids(st, a, unread_only=True))





    def test_steward_prompt_both_spellings(self):
        import ctx_hook as C
        self.assertTrue("[scheduled] steward pass".startswith(C.STEWARD))
        self.assertTrue("[scheduled] corpus-steward pass".startswith(C.STEWARD))

    def test_project_aliases_file_has_no_harness_router(self):
        with open(os.path.join(HERE, "..", "data", "project-aliases.json")) as f:
            a = json.load(f)["aliases"]
        self.assertFalse([k for k in a if "router" in k or "router" in str(a[k])])


if __name__ == "__main__":
    unittest.main()
