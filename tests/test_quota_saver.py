"""Runs in a throwaway HOME. Never touches real settings: python3 -m unittest discover tests"""
import argparse, ast, contextlib, io, json, os, re, subprocess, sys, tempfile, threading, time, unittest, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp()
os.environ.update(HOME=HOME, QUOTA_SAVER_LANG="en")
for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
    os.environ.pop(k, None)
sys.path.insert(0, ROOT)
import quota_saver as q  # noqa: E402

q.service, q.mini_off = lambda on: None, lambda: None          # no launchd / systemd in tests
CJK, NS = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]"), argparse.Namespace
INSTALL = NS(agents=True, codex_limit=4000, wrap_statusline=True)
OPT = NS(claude_window=250000, keep_claude_window=False, idle=100000, codex_window=120000)


def quiet(f, *a):
    with contextlib.redirect_stdout(io.StringIO()) as o:
        f(*a)
    return o.getvalue()


def fresh():
    for d in (".claude/projects/p", ".codex/sessions/x"):
        os.makedirs(os.path.join(HOME, d), exist_ok=True)


class Text(unittest.TestCase):
    def test_every_message_has_english(self):
        src = open(q.__file__, encoding="utf-8").read()
        tree, skip = ast.parse(src), set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Module)) and ast.get_docstring(n):
                skip.add(id(n.body[0].value))
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("EN", "EN_PAGE", "PAGE", "MINI", "OBJC", "NOISE", "KEEP"):
                skip |= {id(x) for x in ast.walk(n)}
        left = [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip
                and CJK.search(q.swap(n.value, q.EN)) and "unresolved" not in n.value]
        self.assertEqual(left, [])

    def test_pages_have_english(self):
        for p in (q.PAGE, q.MINI, q.OBJC):
            code = re.sub(r"(?m)//.*[\u4e00-\u9fff].*$", "", q.page(p, "en"))
            self.assertEqual([x for x in code.split("\n") if CJK.search(x)], [])
        for k in q.EN_PAGE:
            self.assertTrue(any(k in p for p in (q.PAGE, q.MINI, q.OBJC)), k)


class Install(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_install_twice_then_uninstall_restores(self):
        s, t = os.path.join(q.CLAUDE, "settings.json"), os.path.join(q.CODEX, "config.toml")
        before = {"model": "opus", "hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "mine"}]}]}, "statusLine": {"type": "command", "command": "echo hi"}}
        json.dump(before, open(s, "w"))
        open(t, "w").write('model = "gpt-6.3-astra"\n')
        for _ in range(2):
            quiet(q.cmd_install, INSTALL)
            quiet(q.cmd_optimize, OPT)
        c = json.load(open(s))
        self.assertEqual(c["autoCompactWindow"], 250000)
        self.assertEqual({k: len(v) for k, v in c["hooks"].items()}, {"PostToolUse": 2, "UserPromptSubmit": 1, "PreCompact": 1, "SessionStart": 1})
        toml = open(t).read()
        self.assertIn("model_auto_compact_token_limit = 120000", toml)
        self.assertIn("tool_output_token_limit = 4000", toml)
        self.assertEqual(sorted(os.listdir(q.CLAUDE + "/agents")), ["Explore.md", "quota-runner.md"])
        quiet(q.cmd_uninstall)
        self.assertEqual(json.load(open(s)), before)
        self.assertEqual(open(t).read(), 'model = "gpt-6.3-astra"\n')
        self.assertEqual(os.listdir(q.CLAUDE + "/agents"), [])

    def test_own_values_are_kept(self):
        s, t = os.path.join(q.CLAUDE, "settings.json"), os.path.join(q.CODEX, "config.toml")
        json.dump({"autoCompactWindow": 180000}, open(s, "w"))
        open(t, "w").write("model_auto_compact_token_limit = 90000\n")
        quiet(q.cmd_install, INSTALL)
        quiet(q.cmd_optimize, OPT)
        self.assertEqual(json.load(open(s))["autoCompactWindow"], 180000)
        self.assertEqual(open(t).read().count("model_auto_compact_token_limit"), 1)
        quiet(q.cmd_uninstall)
        self.assertEqual(json.load(open(s))["autoCompactWindow"], 180000)
        os.unlink(s)
        os.unlink(t)

    def test_broken_settings_are_not_touched(self):
        s = os.path.join(q.CLAUDE, "settings.json")
        open(s, "w").write("{oops")
        with self.assertRaises(SystemExit):
            quiet(q.cmd_install, INSTALL)
        self.assertEqual(open(s).read(), "{oops")
        os.unlink(s)


class Savings(unittest.TestCase):
    def test_early_compaction_math_and_status(self):
        fresh()
        now, iso = time.time() - 3000, lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
        os.makedirs(q.BASE, exist_ok=True)
        q.save(q.CONFIG, {"opt_since": now - 6000})
        q.save(q.HISTORY, {})
        rows = [{"timestamp": iso(now), "type": "session_meta", "payload": {"originator": "codex-tui"}},
                {"timestamp": iso(now), "type": "turn_context", "payload": {"model": "gpt-6.3-astra", "effort": "high", "cwd": "/x/demo"}}]
        reset = int(time.time()) + 5000

        def tc(i, t, inp, cr):
            return {"timestamp": iso(t), "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 40, "window_minutes": 300, "resets_at": reset}},
                    "info": {"total_token_usage": {"total_tokens": i * 1000 + 1}, "last_token_usage": {"input_tokens": inp, "cached_input_tokens": cr, "output_tokens": 50}, "model_context_window": 272000}}}
        rows += [tc(1, now + 5, 150000, 149000), {"timestamp": iso(now + 9), "type": "compacted", "payload": {}}, tc(2, now + 12, 30000, 10000)]
        rows += [tc(3 + i, now + 20 + i, 30100 + i * 100, 30000 + i * 100) for i in range(50)]
        with open(q.CODEX + "/sessions/x/rollout-1.jsonl", "w") as f:
            f.write("\n".join(json.dumps(x, separators=(",", ":")) for x in rows) + "\n")
        e = q.Engine()
        e.scan()
        n, tok, usd = q.early_compact_saving(e.comps, list(e.reqs.values()), q.config())[:3]
        self.assertEqual(n, 1)
        # 120k fewer cached tokens on each of 51 requests, minus the cost of compacting and re-reading
        self.assertAlmostEqual(usd, 120000 * 51 * .4 / 1e6 - (150000 * .4 + 3000 * 40 + 20000 * 8) / 1e6, delta=.05)
        self.assertGreater(tok, 5_000_000)
        q.snapshot = lambda: e.build()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as x:
            q.cmd_status(NS(json=True, min=70, tool="codex"))
        d = json.loads(out.getvalue())
        self.assertEqual((x.exception.code, d["below_min"], d["quota"]["codex"]["five_hour"]["left_percent"]), (3, True, 60))


class Hooks(unittest.TestCase):
    def hook(self, ev):
        return subprocess.run([sys.executable, q.__file__, "hook"], input=ev, capture_output=True, text=True)

    def test_hook_never_breaks_the_session(self):
        for bad in ("", "{", '{"hook_event_name":"PostToolUse"}', "[]"):
            r = self.hook(bad)
            self.assertEqual((r.returncode, r.stderr), (0, ""), bad)
        self.assertIn("Token-saving", self.hook('{"hook_event_name":"SessionStart","source":"startup"}').stdout)
        self.assertEqual(self.hook('{"hook_event_name":"PreCompact","trigger":"manual"}').stdout, "")


class Server(unittest.TestCase):
    def test_demo_pages_and_host_check(self):
        port = 18799
        p = subprocess.Popen([sys.executable, q.__file__, "demo", "--no-open", "--port", str(port)], stdout=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if q.is_running(f"http://127.0.0.1:{port}/"):
                    break
                time.sleep(.1)
            time.sleep(.5)
            get = lambda path, **h: urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=h), timeout=5).read().decode()
            self.assertIn("Quota monitor", get("/?lang=en"))
            self.assertIn("额度监控", get("/?lang=zh"))
            s = json.loads(get("/json"))
            self.assertEqual(len(s["pcs"]), 3)
            self.assertAlmostEqual(sum(x["usd"] for x in s["pcs"]), s["today"]["usd"], places=1)
            self.assertAlmostEqual(sum(x["usd"] for x in s["models"]), s["today"]["usd"], places=1)
            self.assertAlmostEqual(sum(x["susd"] for x in s["pcs"]), sum(v[3] for v in s["saved"].values()) + sum(v[2] for v in s["early"].values()), places=1)
            with self.assertRaises(urllib.error.HTTPError):
                get("/json", Host="evil.example")
        finally:
            p.terminate()
            p.wait()

    def test_sync_needs_the_key(self):
        e = q.Engine()
        e.key = "secret"
        q.lan_server(e, 18766)
        body, ts = b'{"name":"b","epoch":null,"ver":-1,"reqs":{}}', str(int(time.time()))
        def post(key):
            return urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18766/sync", body, {"X-Time": ts, "X-Sign": q.sign(key, "/sync", ts, body)}), timeout=5).status
        with self.assertRaises(urllib.error.HTTPError):
            post("wrong")

    def test_fleet_rejects_option_injection(self):
        for h in ("-oProxyCommand=x", "a;b", "a b"):
            with self.assertRaises(SystemExit):
                q.cmd_fleet(NS(hosts=[h], jump=None))


if __name__ == "__main__":
    unittest.main()
