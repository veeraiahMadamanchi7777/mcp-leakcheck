import contextlib, glob, io, json, os, signal, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import mcp_leakcheck as m


def verdicts(style, grace=2, timeout=20):
    cmd = [sys.executable, os.path.join(HERE, "client.py"), style]
    return {s: m.check(s, cmd, timeout, grace) for s in m.SCENARIOS}


class LeakCheck(unittest.TestCase):
    def test_good_client_is_clean_everywhere(self):
        self.assertEqual({r["verdict"] for r in verdicts("good").values()}, {"clean"})

    def test_client_that_only_exits_leaks_unless_server_is_polite(self):
        got = {s: r["verdict"] for s, r in verdicts("naive").items()}
        self.assertEqual(got, {"polite": "clean", "stuck": "leak", "sigterm": "leak", "wrapper": "leak"})

    def test_sigterm_only_client_leaks_stubborn_server_and_wrapped_child(self):
        got = verdicts("term")
        self.assertEqual({s: r["verdict"] for s, r in got.items()},
                         {"polite": "clean", "stuck": "clean", "sigterm": "leak", "wrapper": "leak"})
        self.assertEqual([p["role"] for p in got["wrapper"]["leaked"]], ["server"])

    def test_sigint_only_client_gets_the_same_verdicts_as_sigterm_only(self):
        self.assertEqual({s: r["verdict"] for s, r in verdicts("int").items()},
                         {"polite": "clean", "stuck": "clean", "sigterm": "leak", "wrapper": "leak"})

    def test_cleanup_within_grace_is_not_a_leak(self):
        self.assertEqual({r["verdict"] for r in verdicts("slow", grace=5).values()}, {"clean"})

    def test_client_that_never_connects_is_inconclusive(self):
        self.assertEqual({r["verdict"] for r in verdicts("none").values()}, {"inconclusive"})

    def test_force_killed_client_is_inconclusive(self):
        cmd = [sys.executable, os.path.join(HERE, "client.py"), "frozen"]
        r = m.check("stuck", cmd, 2, 1)
        self.assertEqual((r["client_end"], r["verdict"]), ("killed", "inconclusive"))

    def test_leaked_processes_are_removed_afterwards(self):
        r = verdicts("naive")["wrapper"]
        self.assertEqual({p["role"] for p in r["leaked"]}, {"wrapper", "server"})
        for p in r["leaked"]:
            self.assertFalse(m.alive({**p, "started": m.identity(p["pid"]) or "gone"}))

    def test_server_with_another_timezone_is_still_recognised(self):
        cmd = [sys.executable, os.path.join(HERE, "client.py"), "tz"]
        self.assertEqual(m.check("stuck", cmd, 20, 1)["verdict"], "leak")

    def test_client_outliving_its_launcher_is_inconclusive_and_removed(self):
        cmd = [sys.executable, os.path.join(HERE, "client.py"), "launcher"]
        r = m.check("polite", cmd, 3, 1)
        self.assertEqual(r["verdict"], "inconclusive", r)
        self.assertTrue(r["client_left"])
        for pid in r["client_left"]:
            self.assertFalse(m.alive({"pid": pid, "started": m.identity(pid) or "gone"}))

    def test_unrelated_client_helper_does_not_hide_a_leak(self):
        cmd = [sys.executable, os.path.join(HERE, "client.py"), "helper"]
        r = m.check("sigterm", cmd, 20, 1)
        self.assertEqual((r["verdict"], len(r["client_left"])), ("leak", 1), r)

    def test_interrupt_removes_client_and_server(self):
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "TMPDIR": d}
            p = subprocess.Popen([sys.executable, m.__file__, "--scenario", "stuck", "--", sys.executable,
                                  os.path.join(HERE, "client.py"), "frozen"], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.time() + 15
            while not glob.glob(os.path.join(d, "*", "reached")) and time.time() < deadline:
                time.sleep(0.1)
            procs = m.recorded(glob.glob(os.path.join(d, "mcp-leakcheck-*"))[0])
            self.assertTrue(procs)
            p.send_signal(signal.SIGTERM)  # same path as Ctrl-C
            p.wait(15)
            self.assertFalse([q for q in procs if m.alive(q)])

    def test_exit_codes(self):
        for style, code in (("good", 0), ("naive", 1), ("none", 2)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = m.main(["--scenario", "stuck", "--grace", "1", "--", sys.executable,
                              os.path.join(HERE, "client.py"), style])
            self.assertEqual(got, code)
            self.assertEqual(len(json.loads(out.getvalue())["results"]), 1)


if __name__ == "__main__":
    unittest.main()
