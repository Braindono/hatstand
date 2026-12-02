import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import refresh_stats as R

def ev(typ, t, actor="A", **d):
    return {"type": typ, "t": t, "actor": actor, "data": d}

class T(unittest.TestCase):
    def test_counts(self):
        events = [
            ev("agent.registered", 1, id="A", project="p1"), ev("agent.registered", 1, id="B", project="p2"),
            ev("message.sent", 100, actor="X", id="m1", to=["A"], to_resolved=["A"]), ev("nudge.offered", 101, actor="system", msg_id="m1"), ev("nudge.result", 102, actor="A", msg_id="m1"),
            ev("agent.synced", 400, actor="A"),                              # 300 s after m1, unread: counts
            ev("message.sent", 500, actor="X", id="m2", to=["A"], to_resolved=["A"]), ev("nudge.skipped", 501, actor="system", msg="m2"),
            ev("message.read", 505, actor="A", ids=["m2"]),
            ev("agent.synced", 600, actor="A"),                              # m2 already read, m1 now older than the 300 s window: no mail
            ev("message.sent", 700, actor="X", id="m3", to=["B"], to_resolved=["B"]),
            ev("agent.synced", 800, actor="B"),                              # unread, no nudge at all
            ev("agent.synced", 5000, actor="B"),                             # nothing new in the window
            ev("agent.synced", 0.5, actor="A"),                              # before --since
        ]
        s = R.analyse(events, 1, 300)
        self.assertEqual((s["p1"]["syncs"], s["p1"]["with_mail"], s["p1"]["offered"], s["p1"]["reported"], s["p1"]["skipped"]), (2, 1, 1, 1, 0))
        self.assertEqual((s["p2"]["syncs"], s["p2"]["with_mail"], s["p2"]["no_ring"]), (2, 1, 1))
        self.assertIn("| ALL | 4 | 2 | 2 | 1 | 0 | 1 | 1 |", R.table(s))

    def test_role_addressed_mail_goes_to_the_holder_at_send_time(self):
        A, B = "a" * 64, "b" * 64
        events = [ev("agent.registered", 1, id=A, project="p"), ev("agent.registered", 1, id=B, project="p"),
                  ev("role.assigned", 2, agent=A, role="curator"), ev("message.sent", 100, actor="X", id="m1", to=["role:curator", "human"]),
                  ev("role.assigned", 150, agent=B, role="curator"),                      # B takes the seat after m1 was sent
                  ev("agent.synced", 200, actor=A), ev("agent.synced", 210, actor=B)]
        c = R.analyse(events, 1, 300)["p"]
        self.assertEqual((c["syncs"], c["with_mail"], c["msgs"]), (2, 1, 1))              # only A (the holder at 100) had mail

    def test_message_counted_once_across_syncs(self):
        events = [ev("agent.registered", 1, id="A", project="p"), ev("message.sent", 100, actor="X", id="m1", to=["A"], to_resolved=["A"]),
                  ev("agent.synced", 200, actor="A"), ev("agent.synced", 300, actor="A")]
        c = R.analyse(events, 1, 1800)["p"]
        self.assertEqual((c["with_mail"], c["msgs"]), (2, 1))

if __name__ == "__main__":
    unittest.main()
