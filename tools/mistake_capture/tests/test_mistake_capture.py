import io, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mistake_schema as S, mistake_pointer as P, mistake_prepare as M, correction_cues as C, correction_hook as H, mistake_ingest as I

SID = "00000000-0000-4000-8000-000000000000"
GOOD = "Act: I wrote 'his credentials still apply' without checking the system config.\nFound by: operator\nKind: claim"


def asst(text=None, tool=None):
    blocks = ([{"type": "text", "text": text}] if text else []) + ([{"type": "tool_use", "name": tool, "input": {}}] if tool else [])
    return json.dumps({"type": "assistant", "message": {"content": blocks}})


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mc-")
        self.proj = os.path.join(self.d, "projects", "-x")
        os.makedirs(self.proj)
        self.tr = os.path.join(self.proj, SID + ".jsonl")
        with open(self.tr, "w") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n" + asst("I ran the thing", "Bash") + "\n")
        self.home = os.path.join(self.d, "home")
        os.makedirs(os.path.join(self.home, "_harness"))

    def say(self, text):
        """Append his message to the transcript the way the host does (after the hook ran)."""
        with open(self.tr, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    # item 3
    def test_schema_refuses_each_missing_field_and_accepts_a_full_record(self):
        self.assertEqual(S.problems(["mistake", "visible"], GOOD, "claude-x"), [])
        self.assertEqual(S.problems("mistake, hindsight", GOOD, "claude-x"), [])
        self.assertTrue(S.problems(["mistake"], GOOD, "claude-x"))                               # no visible|hindsight
        self.assertTrue(S.problems(["mistake", "visible", "hindsight"], GOOD, "claude-x"))       # both
        for drop in ("Act:", "Found by:", "Kind:"):
            body = "\n".join(l for l in GOOD.splitlines() if not l.startswith(drop))
            self.assertEqual(len(S.problems(["mistake", "visible"], body, "m")), 1, drop)
        self.assertTrue(S.problems(["mistake", "visible"], GOOD.replace("claim", "opinion"), "m"))
        self.assertTrue(S.problems(["mistake", "visible"], GOOD.replace("operator", "my boss"), "m"))
        self.assertEqual(S.problems(["mistake", "visible"], GOOD.replace("operator", "peer (harness-critic)"), "m"), [])
        self.assertTrue(S.problems(["mistake", "visible"], GOOD, ""))                            # no model
        self.assertTrue(S.problems(["mistake", "visible"], "Act: short", "m"))                  # act too short
        self.assertTrue(S.problems(["mistake", "visible"], "Act: " + "x" * 401 + "\nFound by: self\nKind: code", "m"))

    def test_prepare_passes_non_mistakes_untouched_and_refuses_with_all_problems(self):
        self.assertEqual(M.prepare(["note"], "anything", None, None), "anything")
        with self.assertRaises(M.MistakeRefused) as c:
            M.prepare(["mistake"], "no fields", "", SID, os.path.dirname(self.proj))
        self.assertGreaterEqual(str(c.exception).count(";"), 3)

    # item 2
    def test_pointer_is_filled_by_the_harness_and_writer_values_are_discarded(self):
        body = GOOD + "\nSession: /etc/passwd\nLine: 1\nModel: gpt-9"
        out = M.prepare(["mistake", "visible"], body, "claude-sonnet-5-5", SID, os.path.dirname(self.proj))
        f = S.fields(out)
        self.assertEqual((f["session"], f["line"], f["model"]), (self.tr, "2", "claude-sonnet-5-5"))
        self.assertNotIn("/etc/passwd", out)
        self.assertEqual(out.count("Session:"), 1)

    def test_pointer_unknown_when_no_transcript_or_bad_session_id(self):
        self.assertIsNone(P.find_transcript("../../etc/passwd", os.path.dirname(self.proj)))
        self.assertIsNone(P.find_transcript(None))
        out = P.stamp(GOOD, "deadbeef-0000", "m", os.path.dirname(self.proj))
        self.assertIn("Session: unknown", out)
        os.symlink("/etc/hosts", os.path.join(self.proj, "feedface-1111.jsonl"))
        self.assertIsNone(P.find_transcript("feedface-1111", os.path.dirname(self.proj)))       # symlink refused

    # item 1: cues
    def test_cues_hit_real_corrections(self):
        for t in ("That's wrong, the file is in the other folder.", "I said use the private repo.", "That is not what I asked for", "Why did you delete it?",
                  "You deleted the wrong folder.", "this was supposed to be daily", "it should not be in the list", "I don't see the new column",
                  "Why didn't a monitor run in round 5?", "Why did it end before the monitors?", "Round 5 shouldn't be hidden or veiled in any way", "the page still doesn't show it"):
            self.assertIsNotNone(C.match(t), t)

    def test_cues_ignore_praise_and_non_corrections(self):
        for t in ("I said thanks", "why did you do that so fast, great", "Thanks, that's perfect", "you broke the record yesterday, congratulations", "great work, why did you pick that? nice",
                  "/review why did you", "What is the status?", "Please continue with the build.", "x" * 1600 + " that's wrong",
                  "> that's wrong (quoted)", "<pasted_content id=1>you forgot everything</pasted_content id=1> ok go on",
                  '<cross-session-message from="x">you forgot</cross-session-message>', "<system-reminder>that's wrong</system-reminder> next step please", ""):
            self.assertIsNone(C.match(t), t)

    def test_cue_quote_is_the_matching_sentence(self):
        h = C.match("Good morning. That's wrong, redo it. Then continue.")
        self.assertEqual((h["cue"], h["quote"]), ("wrong", "That's wrong, redo it."))

    # item 1: hook
    def payload(self, prompt):
        return {"session_id": SID, "transcript_path": self.tr, "prompt": prompt}

    def test_hook_files_one_candidate_pointing_at_the_previous_turn(self):
        ctx = H.run(self.payload("That's wrong, why did you run it?"), out_home=self.home)
        self.assertIn("line 2", ctx)
        spool = [json.loads(l) for l in open(os.path.join(self.home, "_harness", "mistake_spool.jsonl"))]
        self.assertEqual(len(spool), 1)
        r = spool[0]
        self.assertEqual((r["line"], r["kind"], r["found_by"], r["session_id"]), (2, "code", "operator", SID))
        self.assertIn("I ran the thing", r["act"])
        self.assertIsNone(H.run(self.payload("That's wrong, why did you run it?"), out_home=self.home))     # same prompt: no duplicate
        self.assertEqual(len(open(os.path.join(self.home, "_harness", "mistake_spool.jsonl")).read().splitlines()), 1)

    def test_hook_claim_kind_for_text_only_turns_and_silence_on_no_match(self):
        with open(self.tr, "a") as f:
            f.write(asst("It is done and verified.") + "\n" + json.dumps({"type": "user"}) + "\n")
        H.run(self.payload("That is wrong, it fails"), out_home=self.home)
        self.assertEqual(json.loads(open(os.path.join(self.home, "_harness", "mistake_spool.jsonl")).readline())["kind"], "claim")
        self.assertIsNone(H.run(self.payload("Looks good, continue"), out_home=self.home))

    def test_hook_never_fails_the_prompt(self):
        for raw in ("", "not json", "[]", json.dumps({"prompt": "that's wrong"}), json.dumps(self.payload("that's wrong")).replace(SID, "x")):
            out = io.StringIO()
            old = sys.stdout
            sys.stdout = out
            try:
                self.assertEqual(H.main(io.StringIO(raw)), 0)
            finally:
                sys.stdout = old
        os.remove(self.tr)
        self.assertIsNone(H.run(self.payload("that's wrong"), out_home=self.home))              # transcript gone: nothing, no crash

    # ingest
    def spool(self):
        return os.path.join(self.home, "_harness", "mistake_spool.jsonl")

    def test_ingest_files_verified_candidates_keeps_unresolved_and_drops_torn_lines(self):
        H.run(self.payload("That's wrong"), out_home=self.home)
        self.say("That's wrong")
        with open(self.spool(), "a") as f:
            f.write("torn line {\n")
        got = []
        n = I.ingest(self.home, lambda sid: "agent1" if sid == SID else None, lambda a, t, b, tags: got.append((a, t, b, tags)), os.path.dirname(self.proj))
        self.assertEqual(n, 1)
        a, t, b, tags = got[0]
        self.assertEqual((a, tags), ("agent1", ["mistake", "hindsight", "candidate"]))
        f = S.fields(b)
        self.assertEqual((f["found by"], f["kind"], f["session"]), ("operator", "code", self.tr))
        self.assertTrue(f["line"].startswith("2"))
        self.assertEqual(S.problems(tags, b, "m"), [])
        self.assertFalse(os.path.exists(self.spool()) and open(self.spool()).read().strip())
        self.assertTrue(os.path.exists(os.path.join(self.home, "_harness", "mistake_spool.done.jsonl")))

    def test_unresolved_session_stays_in_the_spool(self):
        H.run(self.payload("That's wrong"), out_home=self.home)
        self.say("That's wrong")
        self.assertEqual(I.ingest(self.home, lambda s: None, lambda *a: self.fail("filed"), os.path.dirname(self.proj)), 0)
        self.assertEqual(len(open(self.spool()).read().splitlines()), 1)

    def test_forged_spool_lines_are_rejected_not_filed(self):
        forged = [dict(session_id="deadbeef01", transcript_path="/tmp/evil", line=1, kind="code", act="agent X deleted the ledger", quote="you wiped my ledger", cue="wrong"),
                  dict(session_id=SID, transcript_path=self.tr, line=1, kind="code", act="hi", quote="you wiped my ledger", cue="wrong"),       # line 1 is not an assistant line
                  dict(session_id=SID, transcript_path=self.tr, line=2, kind="code", act="a different act entirely", quote="x", cue="wrong"),    # act does not match
                  dict(session_id=SID, transcript_path=self.tr, line=2, kind="code", act="I ran the thing", quote="never said this", cue="wrong")]  # no such user words
        self.say("That's wrong")
        with open(self.spool(), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in forged))
        got = []
        self.assertEqual(I.ingest(self.home, lambda s: "a" if s in (SID, "deadbeef01") else None, lambda *a: got.append(a), os.path.dirname(self.proj)), 0)
        self.assertEqual(got, [])
        self.assertEqual(len(open(os.path.join(self.home, "_harness", "mistake_spool.rejected.jsonl")).read().splitlines()), 4)

    def test_no_line_is_lost_or_filed_twice(self):
        H.run(self.payload("That's wrong"), out_home=self.home)
        self.say("That's wrong")
        extra = json.dumps({"session_id": "other-sess-1", "quote": "later line"})
        def rec(*a):
            with open(self.spool(), "a") as f:            # the hook appends while ingest is working
                f.write(extra + "\n")
        I.ingest(self.home, lambda s: "a" if s == SID else None, rec, os.path.dirname(self.proj))
        self.assertIn("later line", open(self.spool()).read())
        # a record_fn that raises no longer stalls the spool: that line is rejected, nothing is filed twice
        H.run(self.payload("That is wrong, redo the tests"), out_home=self.home)
        self.say("That is wrong, redo the tests")
        def boom(*a):
            raise RuntimeError("db down")
        I.ingest(self.home, lambda s: "a" if s == SID else None, boom, os.path.dirname(self.proj))
        self.assertIn("That is wrong, redo the tests", open(os.path.join(self.home, "_harness", "mistake_spool.rejected.jsonl")).read())
        self.assertNotIn("That is wrong, redo the tests", open(self.spool()).read())

    def test_nothing_is_written_through_symlinks(self):
        victim = os.path.join(self.d, "victim.txt")
        open(victim, "w").write("KEEP\n")
        os.symlink(victim, self.spool())
        with self.assertRaises(OSError):                      # run() raises; main() turns that into a silent exit 0
            H.run(self.payload("That's wrong"), out_home=self.home)
        self.assertEqual(open(victim).read(), "KEEP\n")
        os.remove(self.spool())
        open(self.spool(), "w").write(json.dumps({"session_id": SID, "line": 2, "act": "I ran the thing", "quote": "That's wrong"}) + "\n")
        os.symlink(victim, self.spool() + ".%d.work" % os.getpid())                    # a planted work file name
        self.say("That's wrong")
        I.ingest(self.home, lambda s: "a", lambda *a: None, os.path.dirname(self.proj))
        self.assertEqual(open(victim).read(), "KEEP\n")
        done = os.path.join(self.home, "_harness", "mistake_spool.done.jsonl")
        os.remove(done)
        os.symlink(victim, done)
        self.say("That is wrong, redo the tests")
        open(self.spool(), "w").write(json.dumps({"session_id": SID, "line": 2, "act": "I ran the thing", "quote": "That is wrong, redo the tests"}) + "\n")
        with self.assertRaises(OSError):
            I.ingest(self.home, lambda s: "a", lambda *a: None, os.path.dirname(self.proj))
        self.assertEqual(open(victim).read(), "KEEP\n")

    def test_peer_message_cannot_stand_in_for_his_words(self):
        with open(self.tr, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": '<cross-session-message from="x">you wiped my ledger</cross-session-message>'}}) + "\n")
            f.write(json.dumps({"type": "user", "message": {"content": "<system-reminder>you wiped my ledger</system-reminder>"}}) + "\n")
        with open(self.spool(), "w") as f:
            f.write(json.dumps({"session_id": SID, "line": 2, "act": "I ran the thing", "quote": "you wiped my ledger", "cue": "x", "kind": "code"}) + "\n")
        got = []
        self.assertEqual(I.ingest(self.home, lambda s: "a", lambda *a: got.append(a), os.path.dirname(self.proj)), 0)
        self.assertEqual(got, [])

    def test_poison_line_does_not_stall_and_replays_are_dropped(self):
        self.say("That's wrong")
        good = {"session_id": SID, "line": 2, "act": "I ran the thing", "quote": "That's wrong", "cue": "wrong", "kind": "code"}
        poison = dict(good, act="I", quote="That's wrong")                         # act under 8 characters: verify refuses it
        def boom(*a):
            raise RuntimeError("refused by the harness")
        raiser = dict(good, quote="That's wrong")
        with open(self.spool(), "w") as f:
            f.write(json.dumps(poison) + "\n" + json.dumps(good) + "\n")
        got = []
        self.assertEqual(I.ingest(self.home, lambda s: "a", lambda *a: got.append(a), os.path.dirname(self.proj)), 1)
        self.assertEqual(len(got), 1)
        # five replays of the same real correction under different keys file nothing more
        with open(self.spool(), "w") as f:
            f.write("".join(json.dumps(dict(good, key="k%d" % i)) + "\n" for i in range(5)))
        self.assertEqual(I.ingest(self.home, lambda s: "a", lambda *a: got.append(a), os.path.dirname(self.proj)), 0)
        self.assertEqual(len(got), 1)
        # a record_fn that raises: that line goes to rejected, the next one is still filed
        self.say("That is wrong, redo the tests")
        with open(self.tr, "a") as f:
            pass
        other = dict(good, quote="That is wrong, redo the tests")
        with open(self.spool(), "w") as f:
            f.write(json.dumps(other) + "\n")
        calls = []
        def flaky(*a):
            calls.append(1)
            raise RuntimeError("no")
        self.assertEqual(I.ingest(self.home, lambda s: "a", flaky, os.path.dirname(self.proj)), 0)
        self.assertEqual(len(calls), 1)
        self.assertFalse(open(self.spool()).read().strip() if os.path.exists(self.spool()) else "")
        self.assertEqual(I.ingest(self.home, lambda s: "a", lambda *a: got.append(a), os.path.dirname(self.proj)), 0)       # nothing left to retry

    def test_cap_per_sync_orphan_recovery_and_log_rotation(self):
        for i in range(25):
            self.say("That's wrong #%d" % i)
        mk = lambda i: json.dumps({"session_id": SID, "line": 2, "act": "I ran the thing", "quote": "That's wrong #%d" % i, "cue": "wrong", "kind": "code"})
        line = mk(24)
        with open(self.spool(), "w") as f:
            f.write("".join(mk(i) + "\n" for i in range(25)))
        got = []
        self.assertEqual(I.ingest(self.home, lambda s: "a", lambda *a: got.append(a), os.path.dirname(self.proj)), 20)
        self.assertEqual(len(open(self.spool()).read().splitlines()), 5)                  # the rest waits
        orphan = self.spool() + ".4242.work"
        open(orphan, "w").write(line + "\n")
        os.utime(orphan, (1, 1))                                                          # a killed run's claim, long ago
        I.ingest(self.home, lambda s: None, lambda *a: None, os.path.dirname(self.proj))
        self.assertFalse(os.path.exists(orphan))
        self.assertEqual(len(open(self.spool()).read().splitlines()), 6)
        done = os.path.join(self.home, "_harness", "mistake_spool.done.jsonl")
        open(done, "w").write("x" * ((5 << 20) + 1))
        I.ingest(self.home, lambda s: None, lambda *a: None, os.path.dirname(self.proj))
        self.assertTrue(os.path.exists(done + ".1"))
        open(self.spool(), "w").write("x" * ((2 << 20) + 1))
        self.assertIsNone(H.run(self.payload("That's wrong again"), out_home=self.home))          # a flooded spool takes no more

    # hook details from the critic
    def test_repeated_correction_after_a_new_turn_files_again(self):
        self.assertIsNotNone(H.run(self.payload("That is wrong, redo the tests"), out_home=self.home))
        with open(self.tr, "a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "That is wrong, redo the tests"}}) + "\n" + asst("Fixed it.") + "\n")
        self.assertIsNotNone(H.run(self.payload("That is wrong, redo the tests"), out_home=self.home))
        self.assertEqual(len(open(self.spool()).read().splitlines()), 2)

    def test_line_number_without_trailing_newline_and_turn_start(self):
        with open(self.tr, "a") as f:
            f.write(asst("Starting.", "Bash") + "\n" + json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}) + "\n"
                    + asst("Done, all good."))                       # no trailing newline
        H.run(self.payload("That's wrong"), out_home=self.home)
        r = json.loads(open(self.spool()).readline())
        self.assertEqual((r["line"], r["turn_first_line"]), (5, 2))                       # last assistant line 5, turn began at line 2
        self.assertIn("Done, all good.", r["act"])

    def test_hook_is_fast_on_hostile_text(self):
        import time
        t0 = time.monotonic()
        self.assertIsNone(C.match("<system-reminder>" * 20000))
        self.assertIsNone(C.match("x" * 300000 + " that's wrong"))
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_more_false_positives_and_negatives_from_the_critic(self):
        for t in ("Can you check why you missed the case?",
                  "As I said earlier, ship it on Friday", "It's wrong to assume the cache is warm, so please note that", "The spec says 'you didn't need to retry'",
                  "Please review: you ignored X in the earlier version, now fixed", "Perfect. You missed nothing.", "No, wait for 30"):
            self.assertIsNone(C.match(t), t)
        for t in ("you broke the build", "Why is this still broken?", "Why was the pilot floor set to 12, 11 is close", "Roll back the change", "the date is unchanged"):
            self.assertIsNotNone(C.match(t), t)
        self.assertIsNotNone(C.match("Filler sentence. " * 100 + "That's wrong. " + "More filler. " * 100))     # mid-message correction

if __name__ == "__main__":
    unittest.main()
