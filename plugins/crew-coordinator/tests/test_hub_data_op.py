"""0.27.6: harness_admin op=data (scripts/hub_data_op.py over the vendored Hub data modules). Run: python3 -B tests/test_hub_data_op.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import harness as H
import hub_data_op as D
import mcp_server as M

REG = {"script_writers": {}, "collections": [
    {"name": "ideas", "owner": "curator", "readers": [], "writers": [], "main": "local", "schema": None},
    {"name": "jobs", "owner": "secretary", "readers": ["secretary"], "writers": ["secretary"], "main": "local", "schema": None},
    {"name": "cloudy", "owner": "curator", "readers": [], "writers": [], "main": "cloud", "schema": None}]}


class DataOp(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(tempfile.mkdtemp(), "h"); os.makedirs(os.path.join(self.home, "hub_data"))
        with open(os.path.join(self.home, "hub_data", "collections.json"), "w") as f:
            json.dump(REG, f)
        self.h = H.Harness(self.home)
        for r in ("curator", "envoy"):
            self.h.role_define("operator", r, "p")
        self.me = self.h.register(project="p", model="claude-sonnet-5-5", session_id="s1", role="curator")["id"]
        self.old = os.environ.pop("CLAUDE_CODE_HOST_SESSION_ID", None)

    def tearDown(self):
        if self.old is not None:
            os.environ["CLAUDE_CODE_HOST_SESSION_ID"] = self.old

    def data(self, agent=None, **x):
        return M.admin(self.h, {"op": "data", "agent": agent or self.me, "args": x})

    def put(self, c, rid, **data):
        return self.data(op="put", collection=c, rows=[{"id": rid, "data": data, "if_v": 0}])

    def test_listed_and_the_modules_are_the_vendored_ones(self):
        self.assertIn("data", M.ADMIN_OPS)
        self.assertTrue(self.put("ideas", "a", title="x")["ok"])
        import hubdata
        self.assertEqual(os.path.dirname(os.path.abspath(hubdata.__file__)), os.path.abspath(D.VENDOR))
        self.assertTrue(os.path.isfile(os.path.join(self.home, "hub_data", "ideas.jsonl")))

    def test_a_role_argument_is_refused_and_the_registered_role_is_used(self):
        with self.assertRaises(H.HarnessError):
            self.data(op="put", collection="jobs", role="secretary", rows=[])
        r = self.put("jobs", "a", title="x")
        self.assertFalse(r["ok"]); self.assertIn("curator", r["error"])

    def test_unregistered_roleless_and_retired_callers_are_refused(self):
        with self.assertRaises(H.HarnessError):
            self.data(agent="deadbeef", op="list", collection="ideas")
        bare = self.h.register(project="p", model="claude-sonnet-5-5", session_id="s2")["id"]
        self.assertFalse(self.data(agent=bare, op="list", collection="ideas")["ok"])
        self.h.retire(self.me, "done", by=self.me)
        self.assertFalse(self.data(op="list", collection="ideas")["ok"])

    def test_another_chats_id_is_refused_when_this_host_session_has_its_own_agent(self):
        st = self.h.state()
        os.environ["CLAUDE_CODE_HOST_SESSION_ID"] = "host-x"
        st.agents[self.me]["host_session_id"] = "host-x"
        other = self.h.register(project="p", model="claude-sonnet-5-5", session_id="s3", role="envoy")["id"]
        st = self.h.state()
        st.agents[self.me]["host_session_id"] = "host-x"; st.agents[other]["host_session_id"] = "host-y"
        r = D.run(self.h, st, other, {"op": "list", "collection": "ideas"}, "host-x")
        self.assertFalse(r["ok"]); self.assertIn("not this chat's agent", r["error"])
        self.assertTrue(D.run(self.h, st, self.me, {"op": "list", "collection": "ideas"}, "host-x")["ok"])
        self.assertTrue(D.run(self.h, st, other, {"op": "list", "collection": "ideas"}, "unknown-host")["ok"])

    def test_each_op_and_refusals_come_back_as_dicts(self):
        self.assertTrue(self.put("ideas", "a", title="x")["ok"])
        self.assertEqual(self.data(op="get", collection="ideas", id="a")["row"]["data"], {"title": "x"})
        self.assertTrue(self.data(op="replace", collection="ideas", rows=[{"id": "a", "data": {"title": "y"}, "if_v": 1}])["ok"])
        for op, extra in (("list", {}), ("changes", {"since": 0}), ("sweep", {}), ("archive", {"ids": ["a"]})):
            self.assertTrue(self.data(op=op, collection="ideas", **extra)["ok"], op)
        for x in ({"op": "put", "collection": "cloudy", "rows": [{"id": "a", "data": {}, "if_v": 0}]},
                  {"op": "list", "collection": "nope"}, {"op": "drop", "collection": "ideas"}, {"op": "list"}):
            r = self.data(**x)
            self.assertFalse(r["ok"], x); self.assertTrue(r["error"])

    def test_list_without_a_limit_returns_at_most_50(self):
        for i in range(60):
            self.put("ideas", "r%02d" % i, title="x")
        self.assertEqual(len(self.data(op="list", collection="ideas")["rows"]), 50)

    def test_registry_edit_by_a_non_admin_role_is_refused(self):
        r = self.data(op="put", collection="_registry", rows=[{"id": "ideas", "data": {"main": "cloud"}, "if_v": 0}])
        self.assertFalse(r["ok"])

    def test_sweep_needs_write_access_and_the_vendor_folder_is_first(self):
        r = self.data(op="sweep", collection="jobs")
        self.assertFalse(r["ok"]); self.assertIn("may not write", r["error"])
        self.assertEqual(_sys.path[0], D.VENDOR)

    def test_results_are_not_slimmed(self):
        a = {"op": "data", "agent": self.me, "args": {"op": "get", "collection": "ideas", "id": "a"}}
        r = {"ok": True, "row": None, "id": "a"}
        self.assertEqual(M.slim_result("harness_admin", a, dict(r)), r)


if __name__ == "__main__":
    unittest.main()
