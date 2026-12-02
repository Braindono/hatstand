"""Tests for hub_feed: fixtures are tiny and built in $TMPDIR. Run: python3 -m unittest discover tests"""
import json, os, sys, tempfile, unittest, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hub_feed_ledger as L, hub_feed_state as S, hub_feed_agents as A, hub_feed_workload as W
import hub_feed_roles as RL, hub_feed_summary as M, hub_feed_timers as T, hub_feed_run as R

NOW = 1795231000.0
DAY = "2026-11-21"


def ev(typ, actor, data, t=NOW - 60):
    return {"type": typ, "actor": actor, "data": data, "t": t, "ts": DAY + "T03:00:00.000Z"}


def base():
    return [ev("agent.registered", "a1", {"id": "a1", "sobriquet": "Dusk Orchid", "project": "harness-ops", "model": "m"}),
            ev("role.assigned", "a1", {"agent": "a1", "role": "ops-coder"}),
            ev("agent.registered", "a2", {"id": "a2", "sobriquet": "Old Fox", "project": "p", "model": "m"}, NOW - 99999),
            ev("role.assigned", "a2", {"agent": "a2", "role": "critic"}, NOW - 99999),
            ev("corpus.recorded", "a1", {"tier": "role-state", "role": "ops-coder", "body": "building the feed"}),
            ev("agent.synced", "a1", {"id": "a1", "ctx": "123000"}),
            ev("message.sent", "e", {"id": "m1", "to": ["role:ops-coder"], "from": "e", "expects_reply": True, "subject": "do it"}),
            ev("message.sent", "a1", {"id": "m2", "to": ["operator"], "from": "a1", "expects_reply": True, "subject": "need yes"}),
            ev("lease.claimed", "a1", {"lease_id": "l1", "path": "x"}),
            ev("task.updated", "a1", {"state": "completed", "task": "m9"}),
            ev("agent.handed_off", "a1", {"role": "ops-coder"})]


def fold_all(events):
    st = S.new_state()
    for e in events:
        S.fold(st, e)
    return st


class T1(unittest.TestCase):
    def test_agents_row_shape_and_idle_out(self):
        rows = A.render(fold_all(base()), NOW)
        self.assertEqual(set(rows), {"ops-coder"})  # critic idle > 6 h dropped
        r = rows["ops-coder"]
        for k in ("role", "role_title", "agent", "project", "status", "current_work", "last_update",
                  "waiting_on_operator", "pending_commands", "role_icon"):
            self.assertIn(k, r)
        self.assertEqual((r["agent"], r["status"], r["current_work"]), ("Dusk Orchid", "working", "building the feed"))
        self.assertEqual(r["waiting_on_operator"], ["need yes"])

    def test_idle_boundary(self):
        st = fold_all(base())
        st["last_t"]["ops-coder"] = NOW - 5.9 * 3600
        self.assertEqual(A.render(st, NOW)["ops-coder"]["status"], "idle")
        st["last_t"]["ops-coder"] = NOW - 6.1 * 3600
        self.assertEqual(A.render(st, NOW), {})

    def test_retired_holder_hidden(self):
        st = fold_all(base() + [ev("agent.superseded", "s", {"id": "a1", "successor": "a3"})])
        self.assertNotIn("ops-coder", A.render(st, NOW))

    def test_roles_feed(self):
        evs = base() + [ev("role.defined", "h", {"role": "ops-coder", "project": "harness-ops"}),
                        ev("role.defined", "h", {"role": "critic", "project": "harness-ops"}),
                        ev("role.defined", "h", {"role": "ghost", "project": "x"}),
                        ev("agent.superseded", "s", {"id": "a2", "successor": "a9"})]
        r = RL.render(fold_all(evs), NOW)
        self.assertEqual(r["ops-coder"]["holder"], {"name": "Dusk Orchid", "status": "live"})
        self.assertEqual(r["critic"]["holder"]["status"], "handed_off")
        self.assertEqual(r["ghost"]["holder"], {"name": None, "status": "none"})
        self.assertIsNone(r["ghost"]["stats"]["unread"])      # missing is null, never 0
        self.assertIsNone(r["ghost"]["stats"]["last_seen"])
        self.assertEqual(r["ops-coder"]["stats"]["owed"], 1)
        self.assertTrue(r["ops-coder"]["stats"]["last_seen"].endswith("Z"))

    def test_waiting(self):
        st = fold_all(base())
        st["last_t"]["ops-coder"] = NOW - 3 * 3600
        st["mail"]["m1"]["t"] = NOW - 4 * 3600
        self.assertEqual(A.render(st, NOW)["ops-coder"]["status"], "waiting")

    def test_workload_and_summary(self):
        st = fold_all(base())
        w = W.render(st, NOW)["ops-coder"]
        self.assertEqual((w["owed_replies"], w["mail_queued"], w["leases_held"], w["handoffs_today"]),
                         (1, 1, 1, 1))
        st2 = fold_all(base() + [ev("message.read", "a1", {"ids": ["m1"]})])
        w2 = W.render(st2, NOW)["ops-coder"]
        self.assertEqual((w2["owed_replies"], w2["mail_queued"]), (1, 0))   # read but unreplied is still owed
        st3 = fold_all(base() + [ev("message.sent", "a1", {"id": "r1", "to": ["e"], "from": "a1", "reply_to": "m1"})])
        self.assertEqual(W.render(st3, NOW)["ops-coder"]["owed_replies"], 0)
        s = M.render(st, NOW)
        self.assertEqual(s["roles"]["ops-coder"]["tasks_closed_today"], 1)

    def test_ledger_offset_partial_line_and_truncation(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "e.jsonl")
            open(p, "w").write(json.dumps({"a": 1}) + "\n" + '{"b":')
            evs, off = L.read_new(p, 0)
            self.assertEqual(len(evs), 1)
            open(p, "a").write("2}\nnot json\n")
            evs, off2 = L.read_new(p, off)
            self.assertEqual(evs, [{"b": 2}])
            open(p, "w").write('{"c":3}\n')           # shrank: read_new never resets; run() does
            evs, off3 = L.read_new(p, off2)
            self.assertEqual((evs, off3), ([], off2))
            evs, _ = L.read_new(p, 0)
            self.assertEqual(evs, [{"c": 3}])

    def test_timers(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "timers.json")
            a = T.set_timer(p, {"id": "t", "label": "x", "ends_at": NOW + 60, "link": "m9"}, NOW)
            self.assertIn(a["style"], T.PRESETS)
            b = T.set_timer(p, {"id": "t", "extend_by": 30}, NOW)
            self.assertEqual((b["ends_at"], b["style"]), (NOW + 90, a["style"]))   # style kept
            c = T.set_timer(p, {"id": "t", "style": "compact"}, NOW)
            self.assertEqual(c["style"], "compact")
            self.assertEqual(T.sweep(p, {"m9"}, NOW), 1)
            self.assertEqual(json.load(open(p))["t"]["state"], "closed")
            with self.assertRaises(ValueError):
                T.set_timer(p, {"id": "new"}, NOW)

    def test_run_end_to_end_incremental(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/_harness")
            ledger = d + "/_harness/events.jsonl"
            open(ledger, "w").write("".join(json.dumps(e) + "\n" for e in base()))
            r = R.run(d, now=NOW)
            self.assertEqual((r["events"], r["agents"]), (len(base()), 1))
            out = d + "/_harness/hub_feed/"
            for f in ("agents", "workload", "summary"):
                self.assertTrue(json.load(open(out + f + ".json"))["rows"])
            self.assertEqual(R.run(d, now=NOW)["events"], 0)          # nothing new, no double count
            self.assertEqual(R.run(d, now=NOW, dry=True)["events"], 0)

    def test_successor_read_not_inflated(self):
        evs = base() + [ev("agent.registered", "a3", {"id": "a3", "sobriquet": "New", "project": "p", "model": "m"}),
                        ev("message.read", "a1", {"ids": ["m1"]}),
                        ev("role.assigned", "a3", {"agent": "a3", "role": "ops-coder"}),
                        ev("agent.superseded", "s", {"id": "a1", "successor": "a3"})]
        self.assertEqual(W.render(fold_all(evs), NOW)["ops-coder"]["mail_queued"], 0)

    def test_privacy_no_subjects_and_bare_id_headline(self):
        st = fold_all(base() + [ev("corpus.recorded", "a1", {"tier": "role-state", "role": "ops-coder", "body": "C-8d080", "title": "state: ops-coder 11-21"})])
        self.assertNotIn("subject", json.dumps(st["mail"]))
        self.assertIn("state: ops-coder", st["headline"]["ops-coder"]["body"])

    def test_B1_ledger_same_size_rewrite_and_new_inode(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/_harness")
            p = d + "/_harness/events.jsonl"
            a = "".join(json.dumps(e) + "\n" for e in base())
            open(p, "w").write(a)
            R.run(d, now=NOW)
            b = a.replace("Dusk Orchid", "Dusk Orchix")               # same size, different content
            open(p, "w").write(b)
            self.assertEqual(R.run(d, now=NOW)["events"], len(base()))   # refolded from the top
            self.assertEqual(json.load(open(d + "/_harness/hub_feed/agents.json"))["rows"]["ops-coder"]["agent"], "Dusk Orchix")
            os.replace(p, p + ".old"); open(p, "w").write(b)             # replaced file, new inode
            self.assertEqual(R.run(d, now=NOW)["events"], len(base()))

    def test_B1_inplace_shrink_and_same_size_edit(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/_harness")
            p = d + "/_harness/events.jsonl"
            done = lambda i: ev("task.updated", "a1", {"state": "completed", "task": "t%d" % i})
            evs = base()[:2] + [done(1), done(2), done(3)]
            open(p, "w").write("".join(json.dumps(e) + "\n" for e in evs))
            R.run(d, now=NOW)
            f = d + "/_harness/hub_feed/summary.json"
            self.assertEqual(json.load(open(f))["rows"]["roles"]["ops-coder"]["tasks_closed_today"], 3)
            fh = open(p, "r+")                         # truncate in place: same inode, same first line
            fh.truncate(len("".join(json.dumps(e) + "\n" for e in evs[:4]))); fh.close()
            R.run(d, now=NOW)
            self.assertEqual(json.load(open(f))["rows"]["roles"]["ops-coder"]["tasks_closed_today"], 2)
            evs2 = evs[:3] + [done(7), done(8)]           # later events replaced, same file size
            open(p, "w").write("".join(json.dumps(e) + "\n" for e in evs2))
            R.run(d, now=NOW)
            st = json.load(open(d + "/_harness/hub_feed/_state.json"))
            self.assertIn("t8", st["closed_ids"])

    def test_B4_non_object_lines(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/_harness")
            open(d + "/_harness/events.jsonl", "w").write("[1,2]\n5\n\"s\"\nnull\n" + "".join(json.dumps(e) + "\n" for e in base()))
            r = R.run(d, now=NOW)
            self.assertEqual((r["agents"], r["fold_errors"]), (1, 0))

    def test_B2_malformed_event_does_not_stall(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/_harness")
            bad = {"type": "agent.registered", "actor": "x", "data": {}, "t": NOW, "ts": DAY, "seq": 9}
            open(d + "/_harness/events.jsonl", "w").write("".join(json.dumps(e) + "\n" for e in [bad] + base()))
            r = R.run(d, now=NOW)
            self.assertEqual((r["fold_errors"], r["agents"]), (1, 1))
            self.assertTrue(os.path.exists(d + "/_harness/hub_feed/_state.json"))

    def test_B3_timers_concurrent_writers(self):
        with tempfile.TemporaryDirectory() as d:
            p = d + "/timers.json"
            T.set_timer(p, {"id": "seed", "label": "s", "ends_at": NOW + 5, "link": "m9"}, NOW)
            code = ("import sys;sys.path.insert(0,%r);import hub_feed_timers as T;"
                    "[T.set_timer(%r,{'id':'t%%s_'%%i+sys.argv[1],'ends_at':1},0) for i in range(25)]" % (os.path.join(os.path.dirname(__file__), ".."), p))
            ps = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in range(4)]
            for _ in range(10):
                T.sweep(p, {"m9"}, NOW)
            for x in ps:
                x.wait()
            self.assertEqual(len(json.load(open(p))), 101)       # no lost update
            self.assertEqual([f for f in os.listdir(d) if f.endswith(".tmp")], [])

    def test_no_model_calls(self):
        src = "".join(open(os.path.join(os.path.dirname(__file__), "..", f)).read()
                      for f in os.listdir(os.path.join(os.path.dirname(__file__), "..")) if f.endswith(".py"))
        for bad in ("anthropic", "ArtifactData", "urllib", "requests", "socket"):
            self.assertNotIn("import " + bad, src)


if __name__ == "__main__":
    unittest.main()
