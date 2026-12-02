"""cc 0.16.1 item 8: release-scope gate. Run: python3 -B tests/test_cc161_scope_gate.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first (gate switched off in the test HOME)
import json, os, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import harness as H
import mcp_server as M
from test_release_gates import _mk

ITEMS = ["State cache", "transcript indexer"]


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.h, self.envoy, self.lead, self.plug, self.pkg, self.sha = _mk(self.tmp)
        self.on = mock.patch.object(H, "_operator_file", return_value=({}, []))
        self.on.start()
        self.addCleanup(self.on.stop)
        self.accept = self.h.send(self.envoy, "operator", f"ACCEPT sha={self.sha[:12]}")["id"]

    def changelog(self, ver="1.0.0", body="- State cache on by default\n- transcript indexer added\n"):
        open(os.path.join(self.plug, "CHANGELOG.md"), "w").write(f"# Changelog\n\n## {ver} (unreleased)\n{body}\n## 0.9.0\n- old\n")

    def pub(self, **kw):
        return self.h.publish_release(self.plug, pkg=self.pkg, accept=self.accept, **kw)

    def scope(self, ver="1.0.0", items=ITEMS):
        return self.h.release_scope("operator", "dummy", ver, items, "operator approved 2026-10-23", "D-5221b")







    def test_override_skips_and_is_logged(self):
        r = self.pub(override="operator says so")
        self.assertIn("gate overridden by operator", r.get("warn", []))
        self.assertTrue([e for e in self.h.store.read_all() if e["type"] == "release.gate_override"])


    def test_scope_is_operator_only_and_validated(self):
        with self.assertRaisesRegex(H.HarnessError, "operator-only"):
            self.h.release_scope(self.lead, "dummy", "1.0.0", ITEMS, "r")
        for bad in (dict(plugin="Bad Name"), dict(version="1.0"), dict(items=[]), dict(items=["x"]), dict(rationale=" ")):
            args = dict(plugin="dummy", version="1.0.0", items=ITEMS, rationale="r")
            args.update(bad)
            with self.assertRaises(H.HarnessError):
                self.h.release_scope("operator", **args)



if __name__ == "__main__":
    unittest.main()
