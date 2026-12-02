"""cc 0.14.7 tests: drift prevention A-J (marketplace, verify, notice, retired/external, --build, dry-run,
running-code rows, /upgrade registry helper). Run: python3 -B tests/test_drift_prevention.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: F401  isolate HOME and HARNESS_* first
import json, os, shutil, stat, sys, tempfile, types, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import harness as H


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def mk_plugin(tmp, name="dummy", ver="1.0.0"):
    root = os.path.join(tmp, "src", name)
    write(os.path.join(root, ".claude-plugin", "plugin.json"), json.dumps({"name": name, "version": ver, "description": "d"}))
    write(os.path.join(root, "scripts", "a.py"), "print(1)\n")
    return root


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # 0.19.0 M8 (envoy m-ae02da9fdc78): register() records plugin_inventory(), which scans the folders next to this
        # plugin. Run from a package unpacked in the system temp folder, those are leftover test plugins ("dummy" 1.0.0
        # with other code), so an up-to-date install read as "reload". The test agents see no installed plugins.
        real = H.plugin_inventory
        H.plugin_inventory = lambda home, own_code=None: {}
        self.addCleanup(setattr, H, "plugin_inventory", real)
        self.home = os.path.join(self.tmp, "home"); os.makedirs(self.home)
        self.h = H.Harness(self.home)
        self.h.role_define("operator", "corpus-envoy", "orch")
        self.envoy = self.h.register(project="orch", model="claude-opus-5-5")["id"]
        self.h.role_assign("operator", "corpus-envoy", self.envoy)
        self.peer = self.h.register(project="p", model="claude-opus-5-5")["id"]
        self.plug = mk_plugin(self.tmp)

    def accept_for(self, root):
        sha = H.bytes_sha(H.build_package(root))
        return self.h.send(self.envoy, "operator", f"ACCEPT sha={sha[:12]}")["id"]

    def publish(self, root=None, **kw):
        root = root or self.plug
        return self.h.publish_release(root, accept=self.accept_for(root), build=True, **kw)

    def n_events(self):
        return len(self.h.store.read_all())


class BuildTests(Base):
    def test_build_twice_same_sha(self):   # envoy condition c
        a = H.build_package(self.plug)
        os.utime(os.path.join(self.plug, "scripts", "a.py"), (1, 1))
        b = H.build_package(self.plug)
        self.assertEqual(H.bytes_sha(a), H.bytes_sha(b))

    def test_ignored_files_excluded(self):   # envoy condition a
        before = H.bytes_sha(H.build_package(self.plug))
        write(os.path.join(self.plug, ".DS_Store"), "x")
        write(os.path.join(self.plug, "scripts", "__pycache__", "a.pyc"), "x")
        write(os.path.join(self.plug, "._a"), "x")
        self.assertEqual(before, H.bytes_sha(H.build_package(self.plug)))
        self.assertEqual(H.full_tree_sha(self.plug), H.full_tree_sha(self.plug))

    def test_content_change_changes_sha(self):
        before = H.bytes_sha(H.build_package(self.plug))
        write(os.path.join(self.plug, "scripts", "a.py"), "print(2)\n")
        self.assertNotEqual(before, H.bytes_sha(H.build_package(self.plug)))


class PublishTests(Base):



    def test_dry_run_with_override_logs_no_event(self):
        n = self.n_events()
        r = self.h.publish_release(self.plug, override="test", build=True, dry_run=True)
        self.assertTrue(r["dry_run"])
        self.assertEqual(self.n_events(), n)

    def test_marketplace_mismatch_aborts_cleanly(self):   # condition d
        n = self.n_events()
        orig = self.h._mkt_stage
        def bad(*a, **k):
            raise H.HarnessError("marketplace version/code != registry version")
        self.h._mkt_stage = bad
        with self.assertRaises(H.HarnessError):
            self.publish()
        self.h._mkt_stage = orig
        self.assertEqual(self.n_events(), n + 1)   # only the envoy ACCEPT message; no release, no notice
        self.assertEqual(self.h.registry(), {})
        self.assertFalse(os.path.exists(os.path.join(self.home, "_harness", "marketplace")))


    def test_pkg_sha_required_even_with_override(self):
        with self.assertRaises(H.HarnessError):
            self.h.publish_release(self.plug, override="no package")
        self.assertEqual(self.h.registry(), {})


class VerifyTests(Base):



    def test_null_pkg_sha_fails(self):
        self.h.store.append("release.published", "human", {"name": "old", "kind": "plugin", "version": "1.0.0", "code": "ab",
                                                           "required": False, "path": self.plug, "pkg_sha": None})
        v = self.h.verify_plugins(only="old")
        self.assertFalse(v["ok"]); self.assertIn("pkg_sha is null", v["problems"][0])


class FlagTests(Base):

    def test_bad_names_rejected(self):
        with self.assertRaises(H.HarnessError):
            self.h.flag_release("Bad Name", retired=True)



class FleetAgeTests(unittest.TestCase):
    def st(self, age_h):
        now = 1_000_000.0
        reg = {"p": {"name": "p", "version": "2.0.0", "code": "bbbb", "t": now - age_h * 3600, "kind": "plugin"}}
        mk = lambda i, code: {"id": i, "status": "active", "last_seen": now, "inventory": {"p": {"v": "1.0.0", "code": code}}}
        agents = {"me": mk("me", "bbbb"), "x": mk("x", "aaaa")}
        return types.SimpleNamespace(registry=reg, agents=agents, now=now)

    def test_rolling_then_warning(self):
        inv = {"p": {"v": "2.0.0", "code": "bbbb"}}
        rows, worst = H.health_rows(self.st(1), "me", inv, True, 12, 6)
        self.assertIn("rolling 1h", rows[0][2]); self.assertEqual(worst, 0)
        rows, worst = H.health_rows(self.st(9), "me", inv, True, 12, 6)
        self.assertIn("▼1/2 9h", rows[0][2]); self.assertNotIn("rolling", rows[0][2]); self.assertEqual(worst, 1)

    def test_health_key_ignores_age_not_rolling(self):
        a, b = "● p 2.0 reg ✓ fleet ▼1/2 rolling 1h", "● p 2.0 reg ✓ fleet ▼1/2 rolling 2h"
        self.assertEqual(H.health_key(a), H.health_key(b))
        self.assertNotEqual(H.health_key(a), H.health_key("● p 2.0 reg ✓ fleet ▼1/2 7h"))


class RunningRowTests(Base):

    def test_installed_reader(self):
        p = os.path.join(self.tmp, "ip.json")
        write(p, json.dumps({"version": 2, "plugins": {"dummy@harness-local": [{"version": "1.0.0"}], "Bad;x@m": [{"version": "9"}]}}))
        self.assertEqual(H.installed_versions(p), {"dummy": "1.0.0"})
        self.assertEqual(H.installed_versions(os.path.join(self.tmp, "none.json")), {})


class UpgradeTests(Base):
    def shim(self, rc_for=None):
        d = os.path.join(self.tmp, "bin"); os.makedirs(d, exist_ok=True)
        log = os.path.join(self.tmp, "claude.log")
        sh = os.path.join(d, "claude")
        write(sh, '#!/bin/sh\necho "$@" >> "%s"\ncase "$*" in *"%s"*) exit 1;; esac\nexit 0\n' % (log, rc_for or "NEVERMATCH"))
        os.chmod(sh, os.stat(sh).st_mode | stat.S_IXUSR)
        self.addCleanup(lambda p=os.environ["PATH"]: os.environ.__setitem__("PATH", p))
        os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
        return log




    def test_bad_name_rejected(self):
        self.h.store.append("release.published", "human", {"name": "evil;rm -rf", "kind": "plugin", "version": "2", "code": "x",
                                                           "required": False, "path": "/nope", "pkg_sha": "ab" * 32})
        p = self.h.upgrade_plan(installed={})
        self.assertEqual(p["plugins"][0]["action"], "refused")
        self.assertEqual(p["commands"], [])

    def test_unapproved_plugin_refused(self):
        self.h.store.append("release.published", "human", {"name": "noacc", "kind": "plugin", "version": "2", "code": "x",
                                                           "required": False, "path": self.plug, "pkg_sha": "ab" * 32, "accept": None})
        p = self.h.upgrade_plan(installed={"noacc": "1"})
        self.assertEqual(p["plugins"][0]["action"], "refused")
        self.assertIn("ACCEPT", p["plugins"][0]["reason"])
        self.assertEqual(p["commands"], [])

    def test_null_pkg_sha_refused(self):
        self.h.store.append("release.published", "human", {"name": "nopkg", "kind": "plugin", "version": "2", "code": "x",
                                                           "required": False, "path": self.plug, "pkg_sha": None})
        p = self.h.upgrade_plan(installed={})
        self.assertIn("pkg_sha", p["plugins"][0]["reason"])






class NoticeAndVerifyNoteTests(Base):

    def test_stale_agent_gets_no_notice(self):
        st = self.h.state()
        st.agents[self.peer]["last_seen"] = st.now - 48 * 3600
        live = H.live_peers(st, None, 12)
        self.assertNotIn(self.peer, [a["id"] for a in live])



if __name__ == "__main__":
    unittest.main()
