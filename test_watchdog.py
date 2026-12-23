"""AGENTS-377 BDD tests. Fixtures only, temp dirs only."""
import io
import json
import re
import subprocess
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stdout
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watchdog  # noqa: E402


def cc_line(mid, rid, out, model="claude-x", ts="2026-12-10T01:00:00.000Z",
            cwd="/w", sid="s1", each=0):
    return json.dumps({
        "type": "assistant", "timestamp": ts, "sessionId": sid, "cwd": cwd,
        "gitBranch": "main", "requestId": rid,
        "message": {"id": mid, "model": model, "usage": {
            "input_tokens": each, "cache_read_input_tokens": each,
            "cache_creation_input_tokens": 2 * each,
            "cache_creation": {"ephemeral_5m_input_tokens": each,
                               "ephemeral_1h_input_tokens": each},
            "output_tokens": out}}}) + "\n"


def cx_meta(sid="x1", cwd="/w", ts="2026-12-10T00:00:00.000Z", provider=None):
    p = {"id": sid, "cwd": cwd, "timestamp": ts}
    if provider:
        p["model_provider"] = provider
    return json.dumps({"timestamp": ts, "type": "session_meta", "payload": p}) + "\n"


def cx_turn(model="gpt-test", ts="2026-12-10T00:00:01.000Z", effort=None):
    p = {"model": model}
    if effort:
        p["effort"] = effort
    return json.dumps({"timestamp": ts, "type": "turn_context", "payload": p}) + "\n"


def cx_tc(total, last=100, ts="2026-12-10T00:00:02.000Z", rl=None, inp=None, cached=0, out=0):
    inp = total if inp is None else inp
    tu = {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
          "reasoning_output_tokens": 0, "total_tokens": total}
    lu = {"input_tokens": last, "cached_input_tokens": 0, "output_tokens": 0,
          "reasoning_output_tokens": 0, "total_tokens": last}
    return json.dumps({"timestamp": ts, "type": "event_msg", "payload": {
        "type": "token_count", "info": {"total_token_usage": tu, "last_token_usage": lu},
        "rate_limits": rl}}) + "\n"


def pb_v(n):
    out = b""
    while True:
        b, n = n & 0x7F, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def pb(f, v):
    """One protobuf field: int -> varint, bytes/str -> length-delimited."""
    if isinstance(v, int):
        return pb_v(f << 3) + pb_v(v)
    v = v.encode() if isinstance(v, str) else v
    return pb_v(f << 3 | 2) + pb_v(len(v)) + v


def gm_tok(inp, cached, out, think):
    return pb(2, inp) + pb(3, out + think) + (pb(5, cached) if cached else b"") \
        + pb(9, out) + pb(10, think)


def gm_gen(tok, model="gemini-4-hydrogen", name="Gemini 4 Hydrogen (Low)"):
    return pb(1, pb(4, tok) + pb(19, model) + (pb(21, name) if name is not None else b""))


def gm_step(ts, tok=None):
    return pb(1, pb(1, ts) + pb(2, 500000000)) + (pb(9, tok) if tok else b"")



class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.cc = os.path.join(self.d, "claude", "projects", "p")
        self.cx = os.path.join(self.d, "codex", "sessions", "2026", "12")
        os.makedirs(self.cc)
        os.makedirs(self.cx)
        self.db = os.path.join(self.d, "usage.db")
        self.pricing = os.path.join(self.d, "pricing.json")
        with open(self.pricing, "w") as f:
            json.dump({}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text, mode="w"):
        with open(path, mode) as f:
            f.write(text)

    def collect(self):
        conn = watchdog.connect(self.db)
        watchdog.collect(conn, os.path.join(self.d, "claude", "projects"),
                         os.path.join(self.d, "codex", "sessions"),
                         gm_root=os.path.join(self.d, "gemini"))
        return conn

    def report(self, *extra):
        buf = io.StringIO()
        with redirect_stdout(buf):
            watchdog.main(["--db", self.db, "report", "--pricing", self.pricing,
                           "--since", "2026-01-01", "--until", "2027-01-01", *extra])
        return buf.getvalue()


class BDD(Base):
    def test_AGENTS_377_S1_cc_dedupe(self):
        self.write(os.path.join(self.cc, "a.jsonl"),
                   cc_line("m1", "r1", 40) + cc_line("m1", "r1", 50))
        conn = self.collect()
        rows = conn.execute("SELECT output FROM usage WHERE event_key=?",
                            ("cc|m1|r1",)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 50)

    def test_AGENTS_377_S2_cc_synthetic_excluded(self):
        self.write(os.path.join(self.cc, "a.jsonl"),
                   cc_line("m1", "r1", 99, model="<synthetic>", each=5))
        conn = self.collect()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0], 0)

    def _cx_total(self, totals):
        text = cx_meta() + cx_turn()
        for i, t in enumerate(totals):
            text += cx_tc(t, last=100, ts="2026-12-10T00:00:%02d.000Z" % (10 + i))
        self.write(os.path.join(self.cx, "r.jsonl"), text)
        conn = self.collect()
        return conn

    def test_AGENTS_377_S3_cx_cumulative_delta(self):
        conn = self._cx_total([100, 250, 250, 400])
        total = conn.execute("SELECT SUM(total) FROM usage WHERE session_id='x1'").fetchone()[0]
        self.assertEqual(total, 400)

    def test_AGENTS_377_S4_cx_rebaseline(self):
        conn = self._cx_total([100, 300, 50, 80])
        total = conn.execute("SELECT SUM(total) FROM usage WHERE session_id='x1'").fetchone()[0]
        self.assertEqual(total, 330)
        neg = conn.execute("SELECT COUNT(*) FROM usage WHERE total<0 OR input<0 OR output<0 "
                           "OR cache_read<0").fetchone()[0]
        self.assertEqual(neg, 0)

    def test_AGENTS_377_S5_incremental(self):
        p = os.path.join(self.cc, "a.jsonl")
        self.write(p, cc_line("m1", "r1", 10))
        self.collect()
        partial = cc_line("m3", "r3", 30)
        self.write(p, cc_line("m2", "r2", 20) + partial[:25], "a")
        self.collect()
        conn = self.collect()
        q = "SELECT COUNT(*) FROM usage WHERE event_key=?"
        self.assertEqual(conn.execute(q, ("cc|m2|r2",)).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT SUM(output) FROM usage").fetchone()[0], 30)
        self.assertEqual(conn.execute(q, ("cc|m3|r3",)).fetchone()[0], 0)
        self.write(p, partial[25:], "a")
        conn = self.collect()
        self.assertEqual(conn.execute(q, ("cc|m3|r3",)).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT SUM(output) FROM usage").fetchone()[0], 60)

    def test_AGENTS_377_S6_api_equivalent_cost(self):
        price = {"M": {"input": 3, "cache_write_5m": 3.75, "cache_write_1h": 6,
                       "cache_read": 0.3, "output": 15}}
        row = {"model": "M", "input": 10**6, "cache_write_5m": 10**6,
               "cache_write_1h": 10**6, "cache_read": 10**6, "output": 10**6}
        self.assertAlmostEqual(watchdog.cost(row, price), 28.05, places=9)

    def test_AGENTS_377_S7_unknown_price(self):
        with open(self.pricing, "w") as f:
            json.dump({"claude-x": {"input": 1, "cache_write_5m": 1, "cache_write_1h": 1,
                                    "cache_read": 1, "output": 1}}, f)
        self.write(os.path.join(self.cc, "a.jsonl"), cc_line("m1", "r1", 10**6))
        text = cx_meta() + cx_turn(model="gpt-noprice") + cx_tc(777777)
        self.write(os.path.join(self.cx, "r.jsonl"), text)
        self.collect()
        out = self.report()
        line = [l for l in out.splitlines() if "gpt-noprice" in l][0]
        self.assertIn("777,777", line)
        self.assertIn("unknown", line)
        total = [l for l in out.splitlines() if l.startswith("TOTAL")][0]
        self.assertIn("1.00", total)

    def test_AGENTS_377_S8_capacity_estimate(self):
        with open(self.pricing, "w") as f:
            json.dump({"gpt-test": {"input": 5, "cache_read": 0, "output": 0}}, f)
        rl = lambda p: {"primary": {"used_percent": p, "window_minutes": 300,
                                    "resets_at": 1999999999}, "plan_type": "pro"}
        text = (cx_meta() + cx_turn()
                + cx_tc(0, ts="2026-12-10T00:00:10.000Z", rl=rl(10))
                + cx_tc(10**6, ts="2026-12-10T00:01:00.000Z", rl=rl(20)))
        self.write(os.path.join(self.cx, "r.jsonl"), text)
        self.collect()
        out = self.report()
        line = [l for l in out.splitlines() if l.startswith("cx") and "300" in l
                and "1999999999" not in l and "%" in l][0]
        self.assertIn("50.00", line)

    def test_AGENTS_377_S9_statusline_tap(self):
        fake = os.path.join(self.d, "fake.sh")
        self.write(fake, "#!/bin/sh\ncat\n")
        os.chmod(fake, 0o755)
        log = os.path.join(self.d, "tap.log")
        data = json.dumps({"model": {"id": "m"},
                           "rate_limits": {"five_hour": {"used_percentage": 42,
                                                         "resets_at": 1}}})
        out = watchdog.tap(data.encode(), [fake], log)
        self.assertEqual(out, data.encode())
        lines = open(log).read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("42", lines[0])
        self.assertIn('"ts"', lines[0])
        plain = json.dumps({"model": {"id": "m"}}).encode()
        self.assertEqual(watchdog.tap(plain, [fake], log), plain)
        self.assertEqual(len(open(log).read().splitlines()), 1)
        bad = os.path.join(self.d, "ro")
        os.makedirs(bad)
        os.chmod(bad, stat.S_IRUSR | stat.S_IXUSR)
        try:
            self.assertEqual(watchdog.tap(data.encode(), [fake],
                                          os.path.join(bad, "x", "tap.log")), data.encode())
        finally:
            os.chmod(bad, 0o755)

    def test_AGENTS_377_S10_ticket_mapping(self):
        D = "/proj/D"
        self.write(os.path.join(self.cx, "a.jsonl"),
                   cx_meta("before", D, "2026-12-10T00:00:00.000Z") + cx_turn()
                   + cx_tc(111, ts="2026-12-10T00:00:05.000Z"))
        self.write(os.path.join(self.cx, "b.jsonl"),
                   cx_meta("after", D, "2026-12-10T02:00:00.000Z") + cx_turn()
                   + cx_tc(222, ts="2026-12-10T02:00:05.000Z"))
        self.collect()
        watchdog.main(["--db", self.db, "record-dispatch", "--ticket", "AGENTS-379",
                       "--agent", "cx", "--model", "gpt-test", "--label", "t",
                       "--cwd", D, "--started-at", "2026-12-10T01:00:00Z"])
        conn = watchdog.connect(self.db)
        att = watchdog.attribute(conn)
        self.assertEqual(att.get(("cx", "after")), "AGENTS-379")
        self.assertNotIn(("cx", "before"), att)
        out = self.report()
        line = [l for l in out.splitlines() if l.startswith("AGENTS-379")][0]
        self.assertIn("222", line)
        self.assertNotIn("333", line)

    def test_AGENTS_377_S11_migration(self):
        import sqlite3
        old = sqlite3.connect(self.db)
        old.executescript(
            "CREATE TABLE usage(event_key TEXT PRIMARY KEY, agent TEXT, session_id TEXT,"
            " model TEXT, ts REAL, cwd TEXT, branch TEXT, input INTEGER, cache_write_5m INTEGER,"
            " cache_write_1h INTEGER, cache_read INTEGER, output INTEGER, total INTEGER);"
            "CREATE TABLE dispatch(id INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT,"
            " agent TEXT, model TEXT, label TEXT, cwd TEXT, started_at REAL);"
            "INSERT INTO usage VALUES('cc|a|b','cc','s','m',1,'/w','main',1,0,0,0,2,3);")
        old.commit()
        old.close()
        conn = watchdog.connect(self.db)
        cols = lambda t: {r[1] for r in conn.execute("PRAGMA table_info(%s)" % t)}
        self.assertTrue({"provider", "effort"} <= cols("usage"))
        self.assertTrue({"provider", "effort"} <= cols("dispatch"))
        self.assertEqual(conn.execute("SELECT total FROM usage").fetchone()[0], 3)
        watchdog.connect(self.db)  # second run is a no-op
        watchdog.main(["--db", self.db, "record-dispatch", "--ticket", "T-1", "--agent", "cc",
                       "--model", "m", "--label", "l", "--cwd", "/w", "--provider",
                       "anthropic", "--effort", "low"])
        self.assertEqual(conn.execute("SELECT provider, effort FROM dispatch").fetchone(),
                         ("anthropic", "low"))

    def test_AGENTS_377_S12_cx_provider_effort_per_event(self):
        text = (cx_meta(provider="strata") + cx_turn(effort="low")
                + cx_tc(100, ts="2026-12-10T00:00:02.000Z")
                + cx_turn(effort="medium", ts="2026-12-10T00:00:03.000Z")
                + cx_tc(300, ts="2026-12-10T00:00:04.000Z"))
        self.write(os.path.join(self.cx, "r.jsonl"), text)
        conn = self.collect()
        rows = conn.execute("SELECT provider, effort, total FROM usage ORDER BY ts").fetchall()
        self.assertEqual(rows, [("strata", "low", 100), ("strata", "medium", 200)])

    def test_AGENTS_377_S13_backfill(self):
        p = os.path.join(self.cx, "r.jsonl")
        self.write(p, cx_meta(provider="openai") + cx_turn(effort="low") + cx_tc(100))
        conn = self.collect()
        conn.execute("UPDATE usage SET provider=NULL, effort=NULL")
        conn.execute("INSERT INTO usage(event_key, agent, total) VALUES('cx|/gone.jsonl|0',"
                     "'cx', 5)")
        conn.commit()
        conn = self.collect()
        got = dict(conn.execute("SELECT event_key, provider || '/' || effort FROM usage"))
        self.assertEqual(got["cx|/gone.jsonl|0"], "unknown/unknown")
        self.assertEqual([v for k, v in got.items() if k != "cx|/gone.jsonl|0"], ["openai/low"])

    def test_AGENTS_377_S14_ticket_grouping(self):
        D = "/proj/D"
        self.write(os.path.join(self.cx, "a.jsonl"),
                   cx_meta("x", D, "2026-12-10T02:00:00.000Z", provider="openai")
                   + cx_turn(effort="low") + cx_tc(100, ts="2026-12-10T02:00:05.000Z")
                   + cx_turn(effort="medium") + cx_tc(300, ts="2026-12-10T02:00:06.000Z"))
        self.write(os.path.join(self.cc, "a.jsonl"),
                   cc_line("m1", "r1", 7, cwd=D, ts="2026-12-10T02:00:00.000Z"))
        self.collect()
        for ag in ("cx", "cc"):
            args = ["--db", self.db, "record-dispatch", "--ticket", "T-9", "--agent", ag,
                    "--model", "m", "--label", "l", "--cwd", D,
                    "--started-at", "2026-12-10T01:00:00Z"]
            watchdog.main(args + (["--effort", "high"] if ag == "cc" else []))
        lines = [l.split() for l in self.report().split("(c)")[1].splitlines()
                 if l.startswith("T-9")]
        self.assertIn(["T-9", "cc", "anthropic", "claude-x", "high", "7", "7", "unknown", "—"], lines)
        self.assertIn(["T-9", "cx", "openai", "gpt-test", "low", "100", "0", "unknown", "—"], lines)
        self.assertIn(["T-9", "cx", "openai", "gpt-test", "medium", "200", "0", "unknown", "—"],
                      lines)
        self.assertEqual(lines[-1][:3], ["T-9", "TOTAL", "307"])

    def test_AGENTS_377_S15_week_only_agent(self):
        rl = lambda p, ts: {"primary": {"used_percent": p, "window_minutes": 10080,
                                        "resets_at": 1999999999}, "plan_type": "x"}
        self.write(os.path.join(self.cx, "r.jsonl"), cx_meta() + cx_turn()
                   + cx_tc(10, ts="2026-12-10T00:00:10.000Z", rl=rl(5, 0))
                   + cx_tc(20, ts="2026-12-10T00:00:20.000Z", rl=rl(7, 0)))
        conn = self.collect()
        snap = watchdog.snapshot(conn, {}, now=1797000000)
        cx = [a for a in snap["agents"] if a["agent"] == "cx"][0]
        self.assertEqual([w["window_minutes"] for w in cx["windows"]], [10080])
        self.assertEqual(cx["windows"][0]["label"], "week")
        out = self.report()
        self.assertNotIn("300m", out)
        self.assertIn("10080m", out)
        text = watchdog.frame_text(watchdog.top_frame(snap, "7d", 160, 45))
        self.assertIn("week [", text)
        self.assertNotIn("5h   [", text)

    def test_AGENTS_377_S16_snapshot_json_shape(self):
        self.write(os.path.join(self.cx, "r.jsonl"),
                   cx_meta(provider="openai") + cx_turn(effort="low") + cx_tc(100))
        self.collect()
        buf = io.StringIO()
        with redirect_stdout(buf):
            watchdog.main(["--db", self.db, "snapshot", "--json", "--no-collect",
                           "--pricing", self.pricing])
        d = json.loads(buf.getvalue())
        self.assertTrue({"generated_at", "agents", "models_7d", "usd_7d", "models_today",
                         "usd_today", "tickets", "ticket_totals", "ticket_totals_7d",
                         "unassigned_usd_7d"} <= set(d))
        for t in d["tickets"]:
            self.assertEqual(set(t), {"ticket", "agent", "provider", "model", "effort",
                                      "tokens", "output", "usd", "unknown_tokens"})
        self.assertIn("generated_at_display", d)
        for a in d["agents"]:
            self.assertEqual(set(a["display"]), {"name", "short", "tag"})
            for w in a["windows"]:
                self.assertIn("history", w)
        for m in d["models_7d"]:
            self.assertIn("provider", m)

    def test_AGENTS_377_S17_top_colours_and_truncation(self):
        self.assertEqual([watchdog.color_for(p) for p in (50, 50.1, 80, 81)], [1, 2, 2, 3])
        snap = {"generated_at": "now", "agents": [{"agent": "cc", "windows": [
            {"label": "5h", "used_percent": 90, "resets_in_minutes": 61,
             "est_full_usd": None}]}], "models_7d": [], "usd_7d": 0,
            "models_today": [], "usd_today": 0, "tickets": []}
        lines = watchdog.top_lines(snap, "today")
        q = [l for l in lines if "5h" in l[0]][0]
        self.assertEqual(q[1], 3)
        self.assertIn("1h 01m", q[0])
        self.assertIn("TODAY", "".join(t for t, _ in lines))

    def test_AGENTS_377_S18_window_history(self):
        rl = lambda p, r: {"primary": {"used_percent": p, "window_minutes": 300,
                                       "resets_at": r}, "plan_type": "x"}
        self.write(os.path.join(self.cx, "r.jsonl"), cx_meta() + cx_turn()
                   + cx_tc(10, ts="2026-12-10T00:00:10.000Z", rl=rl(90, 1797000000))
                   + cx_tc(20, ts="2026-12-10T00:00:20.000Z", rl=rl(5, 1999999999))
                   + cx_tc(30, ts="2026-12-10T00:00:30.000Z", rl=rl(8, 1999999999)))
        conn = self.collect()
        snap = watchdog.snapshot(conn, {}, now=1797000100)
        w = [a for a in snap["agents"] if a["agent"] == "cx"][0]["windows"][0]
        self.assertEqual([h[1] for h in w["history"]], [5, 8])
        self.assertTrue(all(isinstance(h[0], int) for h in w["history"]))
        self.assertTrue(snap["generated_at_display"].endswith("+08:00"))
        self.assertEqual(snap["agents"][0]["display"]["name"], "[Codex] OpenAI")

    def fixture(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "menubar", "fixture-snapshot.json")) as f:
            return json.load(f)

    def test_AGENTS_377_S19_top_once_layout(self):
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "menubar", "fixture-snapshot.json")
        for w, h in ((160, 45), (60, 20)):
            buf = io.StringIO()
            with redirect_stdout(buf):
                watchdog.main(["--db", self.db, "top", "--once", "--width", str(w),
                               "--height", str(h), "--snapshot", fx])
            lines = buf.getvalue().rstrip("\n").split("\n")
            self.assertLessEqual(len(lines), h)
            self.assertTrue(all(len(l) <= w for l in lines))
            self.assertNotIn("\x1b", buf.getvalue())
            self.assertTrue(lines[0].startswith("● watchdog  2026-12-13 17:54:52 +08:00"))
            self.assertIn("─ QUOTA ─", buf.getvalue())
        out = buf.getvalue()
        self.assertIn("[Claude-Code] Anthropic", out)
        full = watchdog.frame_text(watchdog.top_frame(self.fixture(), "7d", 160, 45))
        lines = full.split("\n")
        self.assertTrue(lines[0].endswith("[q] Quit  [r] Refresh  [t] Today/7d"))
        q = [l for l in lines if "[Claude-Code] Anthropic" in l][0]
        self.assertIn("[Codex] OpenAI", q)  # side by side at 160
        self.assertIn("resets in 3h 45m", full)
        self.assertIn("resets in 150h 05m", full)
        top7 = [l for l in lines if "LAST 7 DAYS BY AGENT/MODEL" in l][0]
        self.assertTrue(top7.rstrip("─╮ ").endswith("total $199.16"))
        tk = [l for l in lines if "─ TICKETS " in l][0]
        self.assertIn("5 tickets", tk)
        hdr = [l for l in lines if "TICKET " in l and "EFFORT" in l][0].split()
        self.assertEqual(hdr[1:], ["TICKET", "AGENT", "PROVIDER", "MODEL", "EFFORT", "WEEK", "%",
                                   "TOKENS", "COST", "│"])
        qwen = [l for l in lines if "[Codex] OpenAI" in l and "qwen4" in l][0]
        self.assertIn("[░░░░", qwen)
        self.assertIn("unknown", qwen)
        opus = [l for l in lines if "claude-opus-5-5" in l and "[Claude-Code] Anthropic" in l][0]
        self.assertIn("[" + "█" * 30 + "]", opus)

    def test_AGENTS_377_S20_effort_colours(self):
        self.assertEqual([watchdog.effort_style(e) for e in
                          ("low", "MEDIUM", "high", "unknown", None)],
                         ["green", "yellow", "red", "grey", "grey"])
        f = watchdog.top_frame(self.fixture(), "7d", 160, 45)
        segs = [(t.strip(), s) for l in f for t, s in l if t.strip() in
                ("LOW", "MEDIUM", "HIGH", "UNKNOWN")]
        self.assertIn(("MEDIUM", "yellow"), segs)
        self.assertIn(("HIGH", "red"), segs)
        self.assertIn(("UNKNOWN", "grey"), segs)
        self.assertEqual([watchdog.bar_style("cc", p) for p in (50, 51, 81)],
                         ["cc", "yellow", "red"])

    def test_AGENTS_377_S21_menu_bar_title_rule(self):
        w = lambda m, p: {"window_minutes": m, "used_percent": p}
        snap = {"agents": [{"agent": "cc", "windows": [w(300, 21.4), w(10080, 4)]},
                           {"agent": "cx", "windows": [w(300, 1), w(10080, 10)]}]}
        self.assertEqual(watchdog.title_rule(snap),
                         {"dot": "green", "parts": [("cc", "21%"), ("cx", "1%")]})
        snap["agents"][1]["windows"] = [w(10080, 64.6)]
        self.assertEqual(watchdog.title_rule(snap)["parts"][1], ("cx", "65%w"))
        for p, dot in ((50, "green"), (50.5, "yellow"), (80, "yellow"), (80.2, "red")):
            snap["agents"][0]["windows"][0]["used_percent"] = p
            self.assertEqual(watchdog.title_rule(snap)["dot"], dot)

    def week_db(self, rls):
        """cx with week snapshots rls=[(ts, used, resets)] and one ticket; returns conn."""
        with open(self.pricing, "w") as f:
            json.dump({"gpt-test": {"input": 5, "cache_read": 0, "output": 0}}, f)
        rl = lambda p, r: {"secondary": {"used_percent": p, "window_minutes": 10080,
                                         "resets_at": r}, "plan_type": "x"}
        text = cx_meta() + cx_turn()
        tot = 0
        for ts, used, res, toks in rls:
            tot += toks
            text += cx_tc(tot, ts=ts, rl=rl(used, res))
        self.write(os.path.join(self.cx, "r.jsonl"), text)
        conn = self.collect()
        watchdog.main(["--db", self.db, "record-dispatch", "--ticket", "T-1", "--agent", "cx",
                       "--model", "m", "--label", "l", "--cwd", "/w",
                       "--started-at", "2026-12-01T00:00:00Z"])
        return watchdog.connect(self.db)

    def test_AGENTS_377_S22_week_pct_inverse(self):
        # instance: 10% -> 20% for 5 USD => est 50; ticket used 5 USD => 10 %
        conn = self.week_db([("2026-12-10T00:00:10.000Z", 10, 1999999999, 0),
                             ("2026-12-10T00:01:00.000Z", 20, 1999999999, 10**6)])
        snap = watchdog.snapshot(conn, watchdog.load_pricing(self.pricing))
        self.assertAlmostEqual(snap["tickets"][0]["week_pct"], 10.0)
        self.assertAlmostEqual(snap["ticket_totals"][0]["week_pct"], 10.0)
        self.assertIn("10.0%", self.report())

    def test_AGENTS_377_S23_week_pct_fallback_newest(self):
        # event in an instance with d% < 1 -> newest instance est (50) is used
        conn = self.week_db([("2026-12-01T00:00:10.000Z", 5, 1765000000 + 900000, 0),
                             ("2026-12-01T00:01:00.000Z", 5, 1765000000 + 900000, 10**5),
                             ("2026-12-10T00:00:10.000Z", 10, 1999999999, 0),
                             ("2026-12-10T00:01:00.000Z", 20, 1999999999, 10**6)])
        snap = watchdog.snapshot(conn, watchdog.load_pricing(self.pricing))
        self.assertAlmostEqual(snap["tickets"][0]["week_pct"], 11.0)
        self.assertEqual(watchdog.week_est_at([(0, 10, None), (20, 30, 50.0)], 5), 50.0)

    def test_AGENTS_377_S24_week_pct_unknown(self):
        conn = self.week_db([("2026-12-10T00:00:10.000Z", 10, 1999999999, 0),
                             ("2026-12-10T00:01:00.000Z", 20, 1999999999, 10**6)])
        with open(self.pricing, "w") as f:
            json.dump({}, f)
        snap = watchdog.snapshot(conn, {})
        self.assertIsNone(snap["tickets"][0]["week_pct"])
        self.assertEqual(watchdog.pct_text(None), "—")
        conn2 = watchdog.connect(os.path.join(self.d, "empty.db"))
        self.assertIsNone(watchdog.week_est_at(watchdog.week_estimates(conn2, {}, "cx"), 1))

    def test_AGENTS_377_S25_week_pct_format(self):
        self.assertEqual([watchdog.pct_text(p) for p in (3.0, 0.66, 0.05, 0)],
                         ["3.0%", "0.7%", "<0.1%", "0.0%"])
        lines = watchdog.frame_text(watchdog.top_frame(self.fixture(), "7d", 160, 45)).split("\n")
        hdr = [l for l in lines if "TICKET " in l and "EFFORT" in l][0]
        self.assertLess(hdr.index("WEEK %"), hdr.index("TOKENS"))
        qwen = [l for l in lines if "qwen4" in l and "AGENTS-379" in l][0]
        self.assertIn("—", qwen)
        self.assertIn("4.4%", "".join(lines))

    def test_AGENTS_377_S26_strata_purple(self):
        f = watchdog.top_frame(self.fixture(), "7d", 160, 45)
        tag = [l for l in f if any("qwen4" in t for t, _ in l)]
        self.assertTrue(tag)
        for l in tag:
            styles = {s for t, s in l if "[Codex]" in t or "█" in t or "░" in t or t.strip() == "strata"}
            self.assertEqual(styles, {"strata"}, l)

    # ------------------------------------------------------------ gm (AGENTS-383)
    def gm_db(self, cid="c1", gens=(), steps=(), ws="/w"):
        root = os.path.join(self.d, "gemini", "conversations")
        os.makedirs(root, exist_ok=True)
        path = os.path.join(root, cid + ".db")
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE IF NOT EXISTS steps(idx INTEGER PRIMARY KEY, metadata BLOB)")
        c.execute("CREATE TABLE IF NOT EXISTS gen_metadata(idx INTEGER PRIMARY KEY, data BLOB,"
                  " size INTEGER NOT NULL DEFAULT 0)")
        c.executemany("INSERT OR REPLACE INTO steps VALUES(?,?)", list(steps))
        c.executemany("INSERT OR REPLACE INTO gen_metadata(idx, data) VALUES(?,?)", list(gens))
        c.commit()
        c.close()
        self.write(os.path.join(self.d, "gemini", "history.jsonl"),
                   json.dumps({"display": "x", "workspace": ws, "conversationId": cid}) + "\n")
        return path

    def gm_rows(self, conn):
        return conn.execute("SELECT event_key, agent, provider, model, effort, ts, cwd, input,"
                            " cache_read, output FROM usage WHERE agent='gm' ORDER BY event_key"
                            ).fetchall()

    def test_AGENTS_377_S27_gm_parser(self):
        t1, t2 = gm_tok(100, 0, 10, 5), gm_tok(200, 300, 20, 7)
        self.gm_db(gens=[(0, gm_gen(t1)), (1, gm_gen(t2))],
                   steps=[(1, gm_step(1797000001, t1)), (3, gm_step(1797000003, t2))])
        rows = self.gm_rows(self.collect())
        self.assertEqual([r[0] for r in rows], ["gm|c1|0", "gm|c1|1"])
        self.assertEqual(rows[1][1:5], ("gm", "google", "gemini-4-hydrogen", "low"))
        self.assertEqual(rows[1][6:], ("/w", 200, 300, 27))  # output = output + thinking
        self.assertEqual(watchdog.pb_fields(pb(3, 300) + pb(2, "ab")), [(3, 300), (2, b"ab")])

    def test_AGENTS_377_S28_gm_incremental(self):
        t1, t2 = gm_tok(100, 0, 10, 5), gm_tok(200, 0, 20, 5)
        path = self.gm_db(gens=[(0, gm_gen(t1))], steps=[(1, gm_step(1797000001, t1))])
        conn = self.collect()
        self.assertEqual(watchdog.collect_gm(conn, os.path.join(self.d, "gemini")), 0)
        self.gm_db(gens=[(1, gm_gen(t2))], steps=[(2, gm_step(1797000002, t2))])
        self.assertEqual(watchdog.collect_gm(conn, os.path.join(self.d, "gemini")), 1)
        self.assertEqual(len(self.gm_rows(conn)), 2)
        self.assertEqual(conn.execute("SELECT max_idx FROM gm_state WHERE path=?",
                                      (path,)).fetchone()[0], 1)

    def test_AGENTS_377_S29_gm_effort(self):
        self.assertEqual([watchdog.gm_effort(n) for n in
                          ("Gemini 4 Hydrogen (Low)", "Gemini 4 Neon (MEDIUM)", "Gemini 4", "", None)],
                         ["low", "medium", "unknown", "unknown", "unknown"])
        t = gm_tok(1, 0, 1, 0)
        self.gm_db(gens=[(0, gm_gen(t, name=None))], steps=[(0, gm_step(1797000000, t))])
        self.assertEqual(self.gm_rows(self.collect())[0][4], "unknown")

    def test_AGENTS_377_S30_gm_timestamp_match(self):
        t1, t2, t3 = gm_tok(1, 0, 1, 0), gm_tok(2, 0, 1, 0), gm_tok(3, 0, 1, 0)
        self.gm_db(gens=[(0, gm_gen(t1)), (1, gm_gen(t2)), (2, gm_gen(t3))],
                   steps=[(0, gm_step(1797000000)), (2, gm_step(1797000010, t1)),
                          (5, gm_step(1797000050)), (7, gm_step(1797000070, t3))])
        ts = [r[5] for r in self.gm_rows(self.collect())]
        self.assertEqual(ts, [1797000010.5, 1797000010.5, 1797000070.5])  # t2 unmatched

    def test_AGENTS_377_S31_gm_display_without_quota(self):
        snap = self.fixture()
        gm = [a for a in snap["agents"] if a["agent"] == "gm"][0]
        gm["windows"] = []  # gm before the agy statusline-tap logged any bucket
        self.assertEqual(watchdog.display("gm"), {"name": "[Antigravity] Google",
                                                  "short": "Antigravity", "tag": "[Antigravity] Google"})
        self.assertEqual([p[0] for p in watchdog.title_rule(snap)["parts"]], ["cc", "cx"])
        f = watchdog.top_frame(snap, "7d", 160, 45)
        txt = watchdog.frame_text(f)
        q = txt.split("─ QUOTA ─")[1].split("LAST 7 DAYS")[0]
        self.assertNotIn("Antigravity", q)
        self.assertNotIn("no quota data", q)
        row = [l for l in f if any("[Antigravity] Google" in t for t, _ in l)][0]
        self.assertEqual({s for t, s in row if "[Antigravity]" in t or "░" in t}, {"gm"})
        tk = [l for l in txt.split("\n") if "AGENTS-383" in l][0]
        self.assertIn("google", tk)
        self.assertIn("—", tk)
        self.assertEqual(watchdog.PROVIDER_STYLE["google"], "gm")
        conn = watchdog.connect(self.db)
        watchdog.main(["--db", self.db, "record-dispatch", "--ticket", "T-2", "--agent", "gm",
                       "--model", "gemini-4-hydrogen", "--label", "l", "--cwd", "/w"])
        self.assertEqual(conn.execute("SELECT agent FROM dispatch").fetchone()[0], "gm")

    AGY = {"model": {"id": "gemini-4-hydrogen"}, "quota": {  # live agy 1.5.30 shape
        "3p-5h": {"remaining_fraction": 1},
        "3p-weekly": {"remaining_fraction": 1},
        "gemini-5h": {"remaining_fraction": 0.75, "reset_time": "2026-12-13T12:00:00Z",
                      "reset_in_seconds": 14341},
        "gemini-weekly": {"remaining_fraction": 0.4, "reset_time": "2026-12-18T01:00:00Z",
                          "reset_in_seconds": 550808},
        "gemini-flash": {"remaining_fraction": 1, "reset_time": 1797206400000},
        "no-info": {"reset_time": "2026-12-14T00:00:00Z"}}}

    def gm_tap(self, payload=None):
        log = os.path.join(self.d, "tap.log")
        out = watchdog.tap(json.dumps(payload or self.AGY).encode(), [], log, "gm")
        return out, log

    def test_AGENTS_377_S32_gm_tap_parses_payload(self):
        out, log = self.gm_tap()
        rec = json.loads(open(log).read().splitlines()[0])
        self.assertEqual(rec["agent"], "gm")
        conn = watchdog.connect(self.db)
        self.assertEqual(watchdog.ingest_tap_log(conn, log), 5)
        rows = conn.execute("SELECT bucket, window_minutes, resets_at, used_percent FROM quota "
                            "WHERE agent='gm' ORDER BY bucket").fetchall()
        self.assertEqual(rows, [("3p-5h", 300, None, 0.0), ("3p-weekly", 10080, None, 0.0),
                                ("gemini-5h", 300, 1797163200, 25.0),
                                ("gemini-flash", None, 1797206400, 0.0),
                                ("gemini-weekly", 10080, 1797555600, 60.0)])

    def test_AGENTS_377_S33_gm_tap_passthrough_no_crash(self):
        out, log = self.gm_tap()
        self.assertEqual(out, b"")  # stack_with_default draws agy's own line
        for bad in (b"", b"not json", b"[1,2]", json.dumps({"quota_buckets": 5}).encode(),
                    json.dumps({"quota_buckets": {"x": {"remaining_fraction": "?"}}}).encode()):
            self.assertEqual(watchdog.tap(bad, [], log, "gm"), b"")
        self.assertEqual(len(open(log).read().splitlines()), 1)
        for inp in (b"garbage", json.dumps(self.AGY).encode()):  # log under a file: unwritable
            r = subprocess.run([sys.executable, watchdog.__file__, "statusline-tap", "--agent",
                                "gm", "--log", os.path.join(log, "x", "tap.log")],
                               input=inp, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
        fake = os.path.join(self.d, "fake.sh")
        self.write(fake, "#!/bin/sh\ncat\n")
        os.chmod(fake, 0o755)
        data = json.dumps(self.AGY).encode()
        self.assertEqual(watchdog.tap(data, [fake], log, "gm"), data)

    def test_AGENTS_377_S34_gm_remaining_fraction_to_used(self):
        rows = watchdog.gm_quota_rows({"week": {"remaining_fraction": 0.123},
                                       "5h": {"remaining_fraction": 0},
                                       "gone": {"remaining_amount": 3}})
        self.assertEqual([(r[1], r[3]) for r in rows], [("5h", 100.0), ("week", 87.7)])
        self.assertEqual(watchdog.gm_window("gemini-5h"), 300)
        self.assertEqual(watchdog.gm_window("3p-weekly"), 10080)
        self.assertIsNone(watchdog.gm_window("gemini-4-pro"))
        self.assertIsNone(watchdog.gm_window("15h"))

    def test_AGENTS_377_S35_gm_quota_card(self):
        out, log = self.gm_tap()
        conn = watchdog.connect(self.db)
        watchdog.ingest_tap_log(conn, log)
        snap = watchdog.snapshot(conn, {}, now=1797150000, show_3p=True)
        gm = [a for a in snap["agents"] if a["agent"] == "gm"][0]
        self.assertEqual([w["label"] for w in gm["windows"]],
                         ["gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly", "gemini-flash"])
        self.assertEqual(watchdog.title_rule(snap)["parts"], [("gm", "25%")])  # gemini, not 3p
        self.assertEqual([w["resets_at_epoch"] for w in gm["windows"]][2:4], [None, None])
        txt = watchdog.frame_text(watchdog.top_frame(snap, "7d", 160, 45))
        q = txt.split("─ QUOTA ─")[1].split("LAST 7 DAYS")[0]
        self.assertIn("[Antigravity] Google", q)
        self.assertIn("3p-weekly", q)
        self.assertIn("60.0%", q)
        fx = [a for a in self.fixture()["agents"] if a["agent"] == "gm"][0]
        self.assertEqual([w["label"] for w in fx["windows"]],
                         ["gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly"])

    # ------------------------------------------------------------ labels + 3p (AGENTS-377 S36-S38)
    def top_once(self, *extra):
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "menubar", "fixture-snapshot.json")
        buf = io.StringIO()
        with redirect_stdout(buf):
            watchdog.main(["--db", self.db, "top", "--once", "--width", "120",
                           "--height", "60", "--snapshot", fx] + list(extra))
        return buf.getvalue()

    def test_AGENTS_377_S36_3p_hidden_by_default(self):
        out = self.top_once()
        q = out.split("─ QUOTA ─")[1].split("LAST 7 DAYS")[0]
        self.assertIn("gemini-5h", q)
        self.assertNotIn("3p-", q)
        snap = watchdog.hide_3p(self.fixture())
        gm = [a for a in snap["agents"] if a["agent"] == "gm"][0]
        self.assertEqual([w["label"] for w in gm["windows"]], ["gemini-5h", "gemini-weekly"])
        out, log = self.gm_tap()
        conn = watchdog.connect(self.db)
        watchdog.ingest_tap_log(conn, log)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM quota WHERE bucket LIKE '3p-%'")
                         .fetchone()[0] > 0, True)  # still logged
        gm = [a for a in watchdog.snapshot(conn, {}, now=1797150000)["agents"]
              if a["agent"] == "gm"][0]
        self.assertFalse(any(w["label"].startswith("3p-") for w in gm["windows"]))

    def test_AGENTS_377_S37_show_3p_opt_in(self):
        q = self.top_once("--show-3p").split("─ QUOTA ─")[1].split("LAST 7 DAYS")[0]
        self.assertIn("gemini-5h", q)
        self.assertIn("3p-5h", q)
        self.assertIn("3p-weekly", q)

    def test_AGENTS_377_S38_tool_tags(self):
        want = {"cc": "[Claude-Code] Anthropic", "gm": "[Antigravity] Google",
                "cx": "[Codex] OpenAI"}
        for a, tag in want.items():
            self.assertEqual(watchdog.display(a)["tag"], tag)
            self.assertEqual(watchdog.display(a)["name"], tag)
        out = self.top_once()
        for tag in want.values():
            self.assertIn(tag, out)
        for code in ("[cc]", "[gm]", "[cx]"):
            self.assertNotIn(code, out)
        tk = [l for l in out.split("\n") if "AGENTS-383" in l][0]
        self.assertIn("[Antigravity]", tk)
        for l in out.split("\n"):
            self.assertLessEqual(len(l), 120)

    def win7_snap(self):
        """T-OLD (8 d ago, 1M tok = 5 USD), T-NEW (1 d ago, 2M = 10 USD), no ticket (usd_c M)."""
        with open(self.pricing, "w") as f:
            json.dump({"gpt-test": {"input": 5, "cache_read": 0, "output": 0}}, f)
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp()
        for sid, cwd, day, m in (("o", "/old", "02", 1), ("n", "/new", "09", 2),
                                 ("c", "/none", "09", 1)):
            ts = "2026-12-%sT01:00:00.000Z" % day
            self.write(os.path.join(self.cx, sid + ".jsonl"),
                       cx_meta(sid, cwd, ts, provider="openai") + cx_turn(ts=ts)
                       + cx_tc(m * 10**6, ts=ts))
        self.collect()
        for tk, cwd in (("T-OLD", "/old"), ("T-NEW", "/new")):
            watchdog.main(["--db", self.db, "record-dispatch", "--ticket", tk, "--agent", "cx",
                           "--model", "m", "--label", "l", "--cwd", cwd,
                           "--started-at", "2026-12-01T00:00:00Z"])
        return watchdog.snapshot(watchdog.connect(self.db), watchdog.load_pricing(self.pricing), now)

    def test_AGENTS_377_S39_ticket_totals_7d_window(self):
        snap = self.win7_snap()
        self.assertEqual([t["ticket"] for t in snap["ticket_totals_7d"]], ["T-NEW"])
        self.assertEqual(snap["ticket_totals_7d"][0]["usd"], 10.0)
        self.assertEqual({t["ticket"] for t in snap["ticket_totals"]}, {"T-OLD", "T-NEW"})

    def test_AGENTS_377_S40_unassigned_plus_tickets(self):
        snap = self.win7_snap()
        self.assertEqual(snap["usd_7d"], 15.0)
        self.assertEqual(snap["unassigned_usd_7d"], 5.0)
        self.assertAlmostEqual(snap["unassigned_usd_7d"]
                               + sum(t["usd"] for t in snap["ticket_totals_7d"]), snap["usd_7d"])
        self.assertEqual(snap["unassigned_usd_7d"],
                         round(sum(x["usd"] for x in snap["sessions_7d_unassigned"]), 4))

    def test_AGENTS_377_S41_dropdown_scroll(self):
        fx = os.path.join(os.path.dirname(os.path.abspath(__file__)), "menubar",
                          "fixture-snapshot.json")
        d = json.load(open(fx))
        tt = d["ticket_totals_7d"]
        self.assertGreaterEqual(len(tt), 8)
        self.assertEqual([t["usd"] for t in tt], sorted((t["usd"] for t in tt), reverse=True))
        self.assertAlmostEqual(d["unassigned_usd_7d"] + sum(t["usd"] for t in tt), d["usd_7d"], 3)
        sw = open(os.path.join(os.path.dirname(fx), "WatchdogBar.swift")).read()
        for needle in ("Tickets (7d)", "ScrollView(.vertical", "ScrollView(.vertical, showsIndicators: true) { rowsView }.frame(height: listH)"):
            self.assertIn(needle, sw)

    # ------------------------------------------------------------ redesign (S42-S46)
    NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp()

    def snap_at(self):
        return watchdog.snapshot(watchdog.connect(self.db), watchdog.load_pricing(self.pricing),
                                 self.NOW)

    def mixed_sessions(self):
        with open(self.pricing, "w") as f:
            json.dump({"claude-x": {"output": 10}, "gpt-test": {"input": 5, "cache_read": 0,
                                                                  "output": 0}}, f)
        ts = "2026-12-10T01:00:00.000Z"
        self.write(os.path.join(self.cc, "a.jsonl"),
                   json.dumps({"type": "ai-title", "aiTitle": "generated", "sessionId": "ccAAAAAAAA"}) + "\n"
                   + json.dumps({"type": "agent-name", "agentName": "user named", "sessionId": "ccAAAAAAAA"}) + "\n"
                   + json.dumps({"type": "ai-title", "aiTitle": "later gen", "sessionId": "ccAAAAAAAA"}) + "\n"
                   + cc_line("m1", "r1", 10**6, sid="ccAAAAAAAA", cwd="/u1", ts=ts)
                   + cc_line("m2", "r2", 10**5, sid="ccBBBBBBBB", cwd="/u2", ts=ts))
        self.write(os.path.join(self.cx, "x.jsonl"),
                   cx_meta("cxCCCCCCCC", "/u3", ts, provider="openai") + cx_turn(ts=ts)
                   + cx_tc(10**6, ts=ts))
        self.write(os.path.join(self.d, "codex", "session_index.jsonl"),
                   json.dumps({"id": "cxCCCCCCCC", "thread_name": "old", "updated_at": "2026-12-01T00:00:00Z"}) + "\n"
                   + json.dumps({"id": "cxCCCCCCCC", "thread_name": "codex thread", "updated_at": "2026-12-09T00:00:00Z"}) + "\n")
        t1 = gm_tok(100, 0, 10, 5)
        self.gm_db(cid="gmDDDDDDDD", gens=[(0, gm_gen(t1))], steps=[(1, gm_step(1796875200, t1))])
        c = sqlite3.connect(os.path.join(self.d, "gemini", "conversation_summaries.db"))
        c.execute("CREATE TABLE conversation_summaries(conversation_id TEXT, title TEXT)")
        c.execute("INSERT INTO conversation_summaries VALUES('gmDDDDDDDD', 'agy title')")
        c.commit()
        c.close()
        self.collect()
        return self.snap_at()

    def test_AGENTS_377_S42_session_titles(self):
        snap = self.mixed_sessions()
        t = {(x["agent"], x["session_id"]): x["title"] for x in snap["sessions_7d_unassigned"]}
        self.assertEqual(t[("cc", "ccAAAAAAAA")], "user named")  # user-set beats ai-title
        self.assertEqual(t[("cx", "cxCCCCCCCC")], "codex thread")
        self.assertEqual(t[("gm", "gmDDDDDDDD")], "agy title")
        self.assertEqual(t[("cc", "ccBBBBBBBB")], "cc ccBBBBBB")  # fallback `<tool> <id8>`
        self.assertEqual(snap["sessions_7d_unassigned"][0]["title"], "user named")  # usd desc

    def test_AGENTS_377_S43_sessions_sum_unassigned(self):
        snap = self.mixed_sessions()
        s = snap["sessions_7d_unassigned"]
        self.assertEqual([x["usd"] for x in s], sorted((x["usd"] for x in s), reverse=True))
        self.assertEqual(snap["unassigned_usd_7d"], round(sum(x["usd"] for x in s), 4))
        self.assertEqual(set(s[0]), {"agent", "session_id", "title", "usd", "tokens"})
        self.assertEqual(snap["unassigned_usd_7d"], snap["usd_7d"])  # no tickets here

    def test_AGENTS_377_S44_usd_by_agent_sums(self):
        snap = self.mixed_sessions()
        b = snap["usd_by_agent_7d"]
        self.assertEqual(set(b), {"cc", "cx", "gm", "other"})
        self.assertEqual((b["cc"], b["cx"]), (11.0, 5.0))
        self.assertAlmostEqual(sum(b.values()), snap["usd_7d"], 3)

    def test_AGENTS_377_S45_gm_rolling_segments(self):
        conn = watchdog.connect(self.db)
        with open(self.pricing, "w") as f:
            json.dump({"m": {"input": 10, "cache_read": 0, "output": 0}}, f)
        res = int(self.NOW) + 86400

        def quota(agent, rows, bucket):
            for ts, u in rows:
                conn.execute("INSERT INTO quota VALUES(?,?,?,?,?,?,?)",
                             (agent, ts, 10080, res, u, None, bucket))
            conn.execute("INSERT INTO usage(event_key, agent, session_id, model, ts, input, total,"
                         " provider) VALUES(?,?,?,?,?,?,?,?)",
                         ("k" + agent, agent, "s", "m", rows[1][0] + 1, 10**6, 10**6, "x"))
        # used% 5.0 -> 0.3 (reset inside instance) -> 0.6: only the newest segment counts
        quota("gm", [(1000, 5.0), (2000, 0.3), (3000, 0.6)], "gemini-weekly")
        quota("cx", [(1000, 5.0), (2000, 0.3), (3000, 0.6)], None)
        conn.commit()
        ag = {a["agent"]: a for a in self.snap_at()["agents"]}
        self.assertEqual(ag["gm"]["windows"][0]["est_full_usd"], round(10 * 100 / 0.3, 2))
        self.assertIsNone(ag["cx"]["windows"][0]["est_full_usd"])  # Δ 0.3 < 1 for cc/cx
        conn.execute("UPDATE quota SET used_percent=0.5 WHERE ts=3000 AND agent='gm'")
        conn.commit()
        self.assertIsNone({a["agent"]: a for a in self.snap_at()["agents"]}
                          ["gm"]["windows"][0]["est_full_usd"])  # Δ 0.2 < 0.25

    def test_AGENTS_377_S46_signing(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "menubar")
        sh = open(os.path.join(here, "build.sh")).read()
        self.assertIn("Apple Development", sh)

        def build(identities):
            bin_ = os.path.join(self.d, "bin" + str(len(identities)))
            os.makedirs(bin_)
            log = os.path.join(self.d, "codesign.log")
            for name, body in (
                    ("security", "printf '%s' '%s'" % ("%s", identities)),
                    ("swiftc", 'while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; echo > "$o"'),
                    ("codesign", 'echo "$@" >> "%s"' % log)):
                self.write(os.path.join(bin_, name), "#!/bin/sh\n" + body + "\n")
                os.chmod(os.path.join(bin_, name), 0o755)
            work = os.path.join(self.d, "mb" + str(len(identities)))
            os.makedirs(work)
            for f in ("build.sh", "WatchdogBar.swift"):
                self.write(os.path.join(work, f), open(os.path.join(here, f)).read()
                           if f == "build.sh" else "")
            env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"],
                       SWIFTC=os.path.join(bin_, "swiftc"))
            r = subprocess.run(["/bin/sh", os.path.join(work, "build.sh")], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = open(log).read() if os.path.exists(log) else ""
            if os.path.exists(log):
                os.remove(log)
            return out, r.stdout + r.stderr
        h = "A" * 40
        out, shown = build('  1) %s "Apple Development: Test User (ABCDE12345)"\n     1 valid identities found\n' % h)
        self.assertIn("--sign " + h, out)
        self.assertNotIn("Test User", shown)
        self.assertNotIn("ABCDE12345", shown)
        out, _ = build("     0 valid identities found\n")
        self.assertIn("--sign -", out)

    # ------------------------------------------------ dev.sh (AGENTS-411)
    def dev_env(self, *, python3=True, running=False, build_rc=0):
        """Copy dev.sh and a stub menubar/build.sh into a temp repo; stub tools on a temp PATH.

        Every stub appends its call to calls.log. Nothing real is killed or opened.
        """
        self.setUpDev()
        app = os.path.join(self.d, "repo")
        os.makedirs(os.path.join(app, "menubar"))
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev.sh")) as f:
            self.write(os.path.join(app, "dev.sh"), f.read())
        self.write(os.path.join(app, "menubar", "build.sh"),
                   'echo "build.sh" >> "%s"\nexit %d\n' % (self.calls, build_rc))
        bin_ = os.path.join(self.d, "bin")
        os.makedirs(bin_)
        stubs = {
            "pgrep": 'echo "pgrep $*" >> "%s"\n[ -e "%s" ]\n' % (self.calls, self.flag),
            "pkill": 'echo "pkill $*" >> "%s"\n/bin/rm -f "%s"\n' % (self.calls, self.flag),
            "open": 'echo "open $*" >> "%s"\n' % self.calls,
        }
        if python3:
            stubs["python3"] = "exit 0\n"
        for name, body in stubs.items():
            self.write(os.path.join(bin_, name), "#!/bin/sh\n" + body)
            os.chmod(os.path.join(bin_, name), 0o755)
        # Real tools dev.sh needs, but no python3 unless the test asks for one.
        for tool in ("dirname", "sleep"):
            os.symlink(shutil.which(tool), os.path.join(bin_, tool))
        swiftc = os.path.join(bin_, "swiftc")
        self.write(swiftc, "#!/bin/sh\nexit 0\n")
        os.chmod(swiftc, 0o755)
        if running:
            self.write(self.flag, "")
        env = dict(os.environ, PATH=bin_, SWIFTC=swiftc)
        cwd = os.path.join(self.d, "elsewhere")
        os.makedirs(cwd, exist_ok=True)
        r = subprocess.run(["/bin/sh", os.path.join(app, "dev.sh")], env=env, cwd=cwd,
                           capture_output=True, text=True)
        calls = []
        if os.path.exists(self.calls):
            with open(self.calls) as f:
                calls = f.read().splitlines()
        return r, calls, os.path.join(app, "menubar", "WatchdogBar.app")

    def setUpDev(self):
        self.calls = os.path.join(self.d, "calls.log")
        self.flag = os.path.join(self.d, "running")

    def test_AGENTS_411_S1_missing_python3_no_build(self):
        r, calls, _ = self.dev_env(python3=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("python3", r.stderr)
        self.assertNotIn("build.sh", calls)

    def test_AGENTS_411_S2_quit_old_before_build_then_open(self):
        r, calls, app = self.dev_env(running=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pkill -x WatchdogBar", calls)
        # old process quit (and confirmed gone) before build.sh; open is the last call
        self.assertLess(calls.index("pkill -x WatchdogBar"), calls.index("build.sh"))
        self.assertLess(calls.index("build.sh"), len(calls) - 1)
        self.assertEqual(calls[-1], "open " + app)

    def test_AGENTS_411_S3_build_failure_does_not_open(self):
        r, calls, _ = self.dev_env(build_rc=3)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("build.sh", calls)
        self.assertFalse(any(c.startswith("open") for c in calls), calls)

    # ------------------------------------------------ WatchdogBar layout redesign (AGENTS-492)
    _BAR_BIN = None

    @classmethod
    def bar_bin(cls):
        repo = os.path.dirname(os.path.abspath(__file__))
        sw = os.path.join(repo, "menubar", "WatchdogBar.swift")
        bin_ = os.path.join(repo, "menubar", "WatchdogBar.app", "Contents", "MacOS", "WatchdogBar")
        if cls._BAR_BIN and os.path.exists(cls._BAR_BIN):
            return cls._BAR_BIN
        needs_build = (not os.path.exists(bin_)) or (os.path.getmtime(bin_) < os.path.getmtime(sw))
        if needs_build:
            env = dict(os.environ, TMPDIR="/tmp", CLANG_MODULE_CACHE_PATH="/tmp/clang-module-cache")
            r = subprocess.run(["/bin/sh", os.path.join(repo, "menubar", "build.sh")],
                               env=env, capture_output=True, text=True)
            if r.returncode != 0:
                raise AssertionError(f"build.sh failed:\n{r.stdout}\n{r.stderr}")
        cls._BAR_BIN = bin_
        return bin_

    def bar_swift(self):
        repo = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(repo, "menubar", "WatchdogBar.swift")) as f:
            return f.read()

    def bar_self_test(self, suite):
        repo = os.path.dirname(os.path.abspath(__file__))
        fx = os.path.join(repo, "menubar", "fixture-snapshot.json")
        r = subprocess.run([self.bar_bin(), "--self-test", suite, "--fixture", fx],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"--self-test {suite} failed:\n{r.stdout}\n{r.stderr}")
        return json.loads(r.stdout)

    def test_AGENTS_492_S1_anti_slop_rules(self):
        sw = self.bar_swift()
        for forbidden in (
            "struct TagPill",
            "struct SegmentBar",
            '"API eq."',
            'Text(ok ? "Active"',
            'Image(systemName: "clock")',
            'Image(systemName: "ticket")',
            'HeaderIcon(icon: "xmark"',
        ):
            self.assertNotIn(forbidden, sw, f"Anti-Slop violation: found {forbidden}")
        self.assertIn("case dormant", sw)

    def test_AGENTS_492_S2_liquid_glass_tokens_and_layers(self):
        sw = self.bar_swift()
        for token in (
            "0xE57A55", "0xEAB154", "0x34C3A4", "0x5B8CFF",
            "0x34D399", "0x9B87FF", "0xFFBFA0", "0xF4F5F8",
            "GlassEffectContainer", "glassEffect(", "UnevenRoundedRectangle",
            "mata.island",
        ):
            self.assertIn(token, sw, f"Missing Liquid Glass token/layer: {token}")

    def test_AGENTS_492_S3_c3n_responsive_geometry(self):
        g = self.bar_self_test("geometry")
        self.assertEqual(g["dormant"], [154, 31])
        self.assertEqual(g["peek"], [344, 36])
        self.assertEqual(g["radial_quotas_3"], [640, 312])
        self.assertEqual(g["radial_quotas_2"], [506, 312])
        self.assertEqual(g["radial_quotas_1"], [444, 256])
        self.assertEqual(g["radial_quotas_0"], [420, 210])
        self.assertEqual(g["radial_tickets"], [540, 318])
        self.assertEqual(g["split_3"], [676, 298])
        self.assertEqual(g["split_2"], [628, 268])
        self.assertEqual(g["split_1"], [588, 248])

    def test_AGENTS_492_S4_concentric_dual_ring_gauges(self):
        d = self.bar_self_test("gauges")
        self.assertEqual(d["cc"]["outer_7d"], 4.0)
        self.assertEqual(d["cc"]["inner_5h"], 21.0)
        self.assertEqual(d["cc"]["outer_hex"], "EAB154")
        self.assertEqual(d["cc"]["inner_hex"], "E57A55")
        self.assertEqual(d["cx"]["outer_7d"], 10.0)
        self.assertEqual(d["cx"]["inner_5h"], 1.0)
        self.assertEqual(d["cx"]["outer_hex"], "34C3A4")
        self.assertEqual(d["gm"]["outer_7d"], 5.0)
        self.assertEqual(d["gm"]["inner_5h"], 5.1)
        self.assertEqual(d["gm"]["outer_hex"], "5B8CFF")

    def test_AGENTS_492_S5_scrollable_tickets_and_subset_filter(self):
        d = self.bar_self_test("tickets")
        self.assertGreaterEqual(d["all_count"], 8)
        self.assertAlmostEqual(d["top_fill"], 1.0, places=3)
        self.assertGreaterEqual(d["min_fill"], 0.08)
        self.assertLess(d["cc_only_total"], d["all_total"])
        self.assertGreater(d["cc_only_count"], 0)
        self.assertTrue(all(a == "cc" for a in d["cc_only_agents"]))

    def test_AGENTS_492_S6_island_state_machine_and_grace_timer(self):
        d = self.bar_self_test("state_machine")
        self.assertEqual(d["initial"], "dormant")
        self.assertAlmostEqual(d["proximity_glow"], 0.38, places=2)
        self.assertEqual(d["after_enter_auto"], "expanded")
        self.assertEqual(d["after_enter_peek"], "peek")
        self.assertEqual(d["after_peek_click"], "expanded")
        self.assertEqual(d["grace_ms"], 240)
        self.assertEqual(d["during_grace"], "expanded")
        self.assertEqual(d["after_grace"], "dormant")
        self.assertEqual(d["after_cancelled_grace"], "expanded")
        self.assertEqual(d["pinned_after_exit"], "expanded")

    def test_AGENTS_492_S7_native_panel_and_preview_render(self):
        sw = self.bar_swift()
        for token in ("NSPanel", ".nonactivatingPanel", ".statusBar", "NSTrackingArea"):
            self.assertIn(token, sw)
        out_dir = os.path.join(self.d, "preview")
        repo = os.path.dirname(os.path.abspath(__file__))
        fx = os.path.join(repo, "menubar", "fixture-snapshot.json")
        r = subprocess.run([self.bar_bin(), "--render-preview", out_dir, "--fixture", fx],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("dropdown.png", "window.png", "island-radial-3.png",
                     "island-radial-1.png", "island-split-3.png", "island-tickets.png",
                     "island-peek.png"):
            p = os.path.join(out_dir, name)
            self.assertTrue(os.path.exists(p), f"missing {name}")
            self.assertGreater(os.path.getsize(p), 1000, f"empty {name}")

    def test_AGENTS_492_S8_provider_logos(self):
        sw = self.bar_swift()
        # Letter-circle Glyph struct and SF Symbol provider fallbacks must be gone
        self.assertNotIn("struct Glyph", sw)
        self.assertNotIn("Glyph(provider:", sw)
        self.assertNotIn('Image(systemName: "hurricane")', sw)
        self.assertNotIn('Image(systemName: "sparkle")', sw)

        # Tickets row uses ToolGlyph instead of a colored dot
        m_ticket = re.search(r"func ticketRow\(_ r: SpendRow\).*?^\s{4}\}", sw, re.S | re.M)
        self.assertIsNotNone(m_ticket, "ticketRow not found")
        self.assertIn("ToolGlyph(agent: r.agent", m_ticket.group(0))
        self.assertNotIn("Circle()", m_ticket.group(0))

        # Header provider toggles use ToolGlyph instead of colored dots
        m_toggle = re.search(r"machine\.toggleAgent\(a\.agent\).*?\.help\(\"Toggle \\\(toolTitle\(a\.agent\)\)\"\)", sw, re.S)
        self.assertIsNotNone(m_toggle, "header provider toggle not found")
        self.assertIn("ToolGlyph(agent: a.agent", m_toggle.group(0))
        self.assertNotIn("Circle()", m_toggle.group(0))

        # TopWindowView models section uses ToolGlyph for provider icons
        m_models = re.search(r"func models\(_ s: Snapshot\).*?^\s{4}\}", sw, re.S | re.M)
        self.assertIsNotNone(m_models, "TopWindowView.models not found")
        self.assertIn("ToolGlyph(agent: prov", m_models.group(0))

        # Runtime check: bundled PNG logos load for all 3 providers (agent & provider keys) and nil for strata
        d = self.bar_self_test("logos")
        for key in ("cc", "anthropic", "cx", "openai", "gm", "google"):
            self.assertTrue(d.get(key), f"toolLogo({key!r}) did not load bundled PNG")
        self.assertFalse(d.get("strata"), "strata should fall back without a PNG logo")

    def test_AGENTS_493_S1_outside_bar_100pt_no_expand(self):
        d = self.bar_self_test("island_hover")
        self.assertEqual(d["initial_state"], "dormant")
        self.assertEqual(d["state_outside_below_100"], "dormant")
        self.assertEqual(d["state_outside_left_100"], "dormant")
        self.assertAlmostEqual(d["proximity_glow_outside_below_100"], 0.38, places=2)

    def test_AGENTS_493_S2_inside_bar_expands_and_grace_retracts(self):
        d = self.bar_self_test("island_hover")
        self.assertEqual(d["state_inside_bar"], "expanded")
        dorm_rect = d["dormant_hit_rect"]
        exp_rect = d["expanded_hit_rect"]
        self.assertGreater(exp_rect[2], dorm_rect[2])
        self.assertGreater(exp_rect[3], dorm_rect[3])
        self.assertEqual(d["state_during_grace"], "expanded")
        self.assertEqual(d["state_after_grace"], "dormant")

    def test_AGENTS_493_S3_transparent_area_hit_test_nil_and_click_through(self):
        d = self.bar_self_test("island_hover")
        self.assertTrue(d["hit_outside_dormant_below_nil"])
        self.assertTrue(d["hit_outside_dormant_left_nil"])
        self.assertTrue(d["hit_inside_dormant_non_nil"])
        self.assertTrue(d["hit_outside_expanded_nil"])
        self.assertTrue(d["hit_inside_expanded_non_nil"])

        sw = self.bar_swift()
        self.assertNotIn(".inVisibleRect", sw, "NSTrackingArea must not use .inVisibleRect")
        self.assertIn("override func hitTest(", sw)
        self.assertIn("ignoresMouseEvents", sw)

    def test_AGENTS_570_S01_top_edge_stays_expanded_no_flicker(self):
        d = self.bar_self_test("island_hover")
        self.assertEqual(d["s01_state_after_top_edge"], "expanded")
        self.assertEqual(d["s01_enter_count"], 1)
        self.assertEqual(d["s01_exit_count"], 0)
        self.assertTrue(d["s01_hit_below_top_non_nil"])
        self.assertTrue(d["s01_hit_top_edge_non_nil"])
        self.assertTrue(d["s01_hit_above_top_non_nil"])

    def test_AGENTS_570_S02_dormant_enters_once_at_top_edge(self):
        d = self.bar_self_test("island_hover")
        self.assertEqual(d["s02_state_immediately_at_top"], "expanded")
        self.assertEqual(d["s02_state_enter_top_edge"], "expanded")
        self.assertEqual(d["s02_enter_count"], 1)
        self.assertEqual(d["s02_exit_count"], 0)
        self.assertTrue(d["s02_dormant_hit_below_top_non_nil"])
        self.assertTrue(d["s02_dormant_hit_top_edge_non_nil"])
        self.assertTrue(d["s02_dormant_hit_above_top_non_nil"])
        self.assertEqual(d["s02_above_state"], "expanded")
        self.assertEqual(d["s02_above_enter_count"], 1)
        self.assertEqual(d["s02_above_exit_count"], 0)
        self.assertTrue(d["upper_single_screen_inside"])
        self.assertTrue(d["upper_multi_edge_inside"])
        self.assertFalse(d["upper_multi_above_inside"])

    def test_AGENTS_570_S03_leaving_left_right_bottom_retracts_and_click_through(self):
        d = self.bar_self_test("island_hover")
        self.assertEqual(d["s03_leave_left_state"], "dormant")
        self.assertTrue(d["s03_leave_left_hit_nil"])
        self.assertEqual(d["s03_leave_left_exit_count"], 1)
        self.assertEqual(d["s03_leave_right_state"], "dormant")
        self.assertTrue(d["s03_leave_right_hit_nil"])
        self.assertEqual(d["s03_leave_right_exit_count"], 1)
        self.assertEqual(d["s03_leave_bottom_state"], "dormant")
        self.assertTrue(d["s03_leave_bottom_hit_nil"])
        self.assertEqual(d["s03_leave_bottom_exit_count"], 1)

    def test_AGENTS_493_S4_dormant_compact_usage_percent(self):
        d = self.bar_self_test("island_hover")
        parts = d["dormant_parts"]
        self.assertEqual(len(parts), 3)
        self.assertEqual([p["agent"] for p in parts], ["cc", "cx", "gm"])
        self.assertEqual([p["text"] for p in parts], ["21%", "1%", "5%"])
        self.assertTrue(all(p["text"].endswith("%") for p in parts))

        # Dormant bar widens to fit 3 providers and stays centered at top of 720x380 panel
        x, y, w, h = d["dormant_hit_rect"]
        self.assertGreater(w, 154)
        self.assertLess(w, 720)
        self.assertAlmostEqual(x + w / 2.0, 360.0, places=1)
        self.assertAlmostEqual(y + h, 380.0, places=1)

        sw = self.bar_swift()
        m_dormant = re.search(r"private var dormantLayer: some View \{.*?private func dormantItemView.*?^\s{4}\}", sw, re.S | re.M)
        self.assertIsNotNone(m_dormant, "dormantLayer / dormantItemView not found")
        self.assertIn("TitleRule(model.snap)", m_dormant.group(0))
        self.assertIn("ToolGlyph(agent:", m_dormant.group(0))
        self.assertIn("agentColor(", m_dormant.group(0))

    def test_AGENTS_493_S5_notch_split_no_overlap(self):
        d = self.bar_self_test("notch_dormant")
        # Notch rect (208 x 37.5) centered at top of 720 x 380 panel
        nx, ny, nw, nh = d["notch_rect"]
        bx, by, bw, bh = d["bar_rect"]
        self.assertAlmostEqual(nw, 208.0, places=1)
        self.assertAlmostEqual(nh, 37.5, places=1)
        self.assertAlmostEqual(bh, 37.5, places=1)
        self.assertGreater(bw, nw)
        self.assertAlmostEqual(bx + bw / 2.0, 360.0, places=1)
        self.assertAlmostEqual(by + bh, 380.0, places=1)

        # Left side has cc, right side has cx & gm
        self.assertEqual([p["agent"] for p in d["left_items"]], ["cc"])
        self.assertEqual([p["agent"] for p in d["right_items"]], ["cx", "gm"])

        # Every % item frame must be inside bar_rect and NOT intersect notch_rect
        items = d["item_frames"]
        self.assertEqual(len(items), 3)
        for item in items:
            ix, iy, iw, ih = item["rect"]
            self.assertGreater(iw, 0)
            self.assertGreater(ih, 0)
            self.assertGreaterEqual(ix, bx)
            self.assertLessEqual(ix + iw, bx + bw)
            overlaps_x = (ix < nx + nw) and (ix + iw > nx)
            overlaps_y = (iy < ny + nh) and (iy + ih > ny)
            self.assertFalse(overlaps_x and overlaps_y,
                             f"item {item} overlaps notch_rect {d['notch_rect']}")

        # Hit area covers the full bar including the notch segment; transparent outside is nil
        self.assertTrue(d["hit_notch_center_non_nil"])
        self.assertTrue(d["hit_left_wing_non_nil"])
        self.assertTrue(d["hit_right_wing_non_nil"])
        self.assertTrue(d["hit_outside_below_100_nil"])

        # Dynamic NSScreen reading (not hardcoded)
        sw = self.bar_swift()
        self.assertIn("safeAreaInsets.top", sw)
        self.assertIn("auxiliaryTopLeftArea", sw)
        self.assertIn("auxiliaryTopRightArea", sw)

    def test_AGENTS_494_S1_distance_tiers_and_glow_params(self):
        d = self.bar_self_test("island_glow")
        # 200pt -> Dormant
        self.assertEqual(d["dist_200"]["state"], "dormant")
        self.assertAlmostEqual(d["dist_200"]["glow_opacity"], 0.0, places=2)
        self.assertAlmostEqual(d["dist_200"]["glow_scale"], 0.70, places=2)
        self.assertTrue(d["dist_200"]["sliver_active"])

        # 100pt -> Proximity (still dormant, glow 0.38, scale 0.70)
        self.assertEqual(d["dist_100"]["state"], "dormant")
        self.assertAlmostEqual(d["dist_100"]["glow_opacity"], 0.38, places=2)
        self.assertAlmostEqual(d["dist_100"]["glow_scale"], 0.70, places=2)
        self.assertTrue(d["dist_100"]["sliver_active"])

        # 30pt inside hitRect (hoverPeek) -> Peek (glow 0.55, scale 0.95, sliver faded out)
        self.assertEqual(d["dist_30_peek"]["state"], "peek")
        self.assertAlmostEqual(d["dist_30_peek"]["glow_opacity"], 0.55, places=2)
        self.assertAlmostEqual(d["dist_30_peek"]["glow_scale"], 0.95, places=2)
        self.assertFalse(d["dist_30_peek"]["sliver_active"])

        # 30pt inside hitRect (hoverAuto) -> Expanded (glow 0.92, scale 1.48, sliver hidden)
        self.assertEqual(d["dist_30_expanded"]["state"], "expanded")
        self.assertAlmostEqual(d["dist_30_expanded"]["glow_opacity"], 0.92, places=2)
        self.assertAlmostEqual(d["dist_30_expanded"]["glow_scale"], 1.48, places=2)
        self.assertFalse(d["dist_30_expanded"]["sliver_active"])

    def test_AGENTS_494_S2_proximity_does_not_expand_and_passes_through(self):
        d = self.bar_self_test("island_glow")
        self.assertEqual(d["dist_100"]["state"], "dormant")
        self.assertTrue(d["dist_100"]["hit_test_nil"])
        # Even at 30pt directly below notch (outside hitRect), state must stay dormant
        self.assertEqual(d["dist_30_outside"]["state"], "dormant")
        self.assertAlmostEqual(d["dist_30_outside"]["glow_opacity"], 0.38, places=2)
        self.assertTrue(d["dist_30_outside"]["hit_test_nil"])

        sw = self.bar_swift()
        m_sliver = re.search(r"struct NotchBreathingSliver: View \{.*?^\}", sw, re.S | re.M)
        self.assertIsNotNone(m_sliver, "NotchBreathingSliver struct not found")
        self.assertIn(".allowsHitTesting(false)", m_sliver.group(0))

        m_glow = re.search(r"struct HorizonGlowView: View \{.*?^\}", sw, re.S | re.M)
        self.assertIsNotNone(m_glow, "HorizonGlowView struct not found")
        self.assertIn(".allowsHitTesting(false)", m_glow.group(0))
        self.assertIn("420", m_glow.group(0))
        self.assertIn("120", m_glow.group(0))
        self.assertIn("blur(radius: 22)", m_glow.group(0))

    def test_AGENTS_494_S3_no_emerald_dot_in_normal_state_red_only_on_error(self):
        d = self.bar_self_test("island_glow")
        self.assertFalse(d["normal_shows_status_dot"])
        self.assertIsNone(d["normal_status_dot_hex"])
        self.assertTrue(d["error_shows_status_dot"])
        self.assertEqual(d["error_status_dot_hex"], "F87171")

        sw = self.bar_swift()
        m_dormant = re.search(r"private var dormantLayer: some View \{.*?private func dormantItemView", sw, re.S)
        self.assertIsNotNone(m_dormant, "dormantLayer not found")
        self.assertNotIn("rule.dot", m_dormant.group(0), "dormantLayer must not use rule.dot (green dot)")
        self.assertNotIn("Palette.emerald", m_dormant.group(0), "dormantLayer must not use Palette.emerald")

        m_peek = re.search(r"private var peekLayer: some View \{.*?private var expandedLayer", sw, re.S)
        self.assertIsNotNone(m_peek, "peekLayer not found")
        self.assertNotIn("Palette.emerald", m_peek.group(0), "peekLayer must not render emerald dot")

        m_exp = re.search(r"private var expandedLayer: some View \{.*?// Mode & Tab switcher", sw, re.S)
        self.assertIsNotNone(m_exp, "expandedLayer header not found")
        self.assertNotIn("Palette.emerald", m_exp.group(0), "expandedLayer header must not render emerald dot")

    def test_AGENTS_494_S4_sliver_geometry_breathing_and_pause(self):
        d = self.bar_self_test("island_glow")
        # Notch (208 x 37.5) sliver centered on notch and 3pt above notch bottom
        nx, ny, nw, nh = d["notch_rect"]
        sx, sy, sw_min, sh = d["sliver_notch_min_rect"]
        sx_max, sy_max, sw_max, sh_max = d["sliver_notch_max_rect"]
        self.assertAlmostEqual(sx + sw_min / 2.0, nx + nw / 2.0, places=2)
        self.assertAlmostEqual(sx_max + sw_max / 2.0, nx + nw / 2.0, places=2)
        self.assertAlmostEqual(sy - ny, 3.0, places=2)
        self.assertAlmostEqual(sy_max - ny, 3.0, places=2)
        self.assertAlmostEqual(sw_min, 22.0, places=2)
        self.assertAlmostEqual(sw_max, 38.0, places=2)
        self.assertAlmostEqual(sh, 2.0, places=2)
        self.assertAlmostEqual(sh_max, 2.0, places=2)

        # Breathing parameters: 3.4s period, opacity 0.32 <-> 0.85, fades to 0 when non-dormant
        self.assertAlmostEqual(d["sliver_period_s"], 3.4, places=2)
        self.assertAlmostEqual(d["sliver_min_opacity"], 0.32, places=2)
        self.assertAlmostEqual(d["sliver_max_opacity"], 0.85, places=2)
        self.assertAlmostEqual(d["sliver_non_dormant_opacity"], 0.0, places=2)
        self.assertAlmostEqual(d["sliver_fade_out_s"], 0.25, places=2)

        # Both notch and non-notch render NotchBreathingSliver; animation paused when not dormant
        sw = self.bar_swift()
        m_dormant = re.search(r"private var dormantLayer: some View \{.*?private func dormantItemView", sw, re.S)
        self.assertIsNotNone(m_dormant)
        self.assertIn("NotchBreathingSliver(", m_dormant.group(0))
        self.assertNotIn("if !notch.hasNotch {\n                Capsule()", m_dormant.group(0))

        m_sliver = re.search(r"struct NotchBreathingSliver: View \{.*?^\}", sw, re.S | re.M)
        self.assertIsNotNone(m_sliver)
        self.assertIn("TimelineView(.animation(paused:", m_sliver.group(0))

    def test_AGENTS_494_S5_preview_includes_proximity(self):
        out_dir = os.path.join(self.d, "preview_494")
        repo = os.path.dirname(os.path.abspath(__file__))
        fx = os.path.join(repo, "menubar", "fixture-snapshot.json")
        r = subprocess.run([self.bar_bin(), "--render-preview", out_dir, "--fixture", fx],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("island-dormant.png", "island-dormant-notch.png",
                     "island-proximity.png", "island-radial-3.png"):
            p = os.path.join(out_dir, name)
            self.assertTrue(os.path.exists(p), f"missing {name}")
            self.assertGreater(os.path.getsize(p), 1000, f"empty {name}")

    # ------------------------------------------------ Codex live quota (AGENTS-567)
    def make_fake_codex(self, name, body):
        p = os.path.join(self.d, name)
        self.write(p, "#!%s\n%s\n" % (sys.executable, body))
        os.chmod(p, 0o755)
        return p

    def test_AGENTS_567_S01_live_quota_other_machine(self):
        # GIVEN: local codex session stopped at 2026-12-23 16:54 +08:00 (5h=20%, week=19%)
        now = datetime(2026, 12, 23, 20, 25, tzinfo=watchdog.TZ).timestamp()
        r5 = int(now) + 3600
        rw = int(now) + 86400 * 5
        old_ts_iso = "2026-12-23T08:54:00.000Z"  # 16:54 +08:00
        rl_old = {
            "primary": {"used_percent": 20, "window_minutes": 300, "resets_at": r5},
            "secondary": {"used_percent": 19, "window_minutes": 10080, "resets_at": rw},
            "plan_type": "pro",
        }
        self.write(os.path.join(self.cx, "old.jsonl"),
                   cx_meta("xold", "/w", old_ts_iso, provider="openai")
                   + cx_turn(ts=old_ts_iso)
                   + cx_tc(1000, ts=old_ts_iso, rl=rl_old))
        conn = self.collect()

        # Fake codex returns account-wide live quota with +-1s resetsAt drift + accountId
        fake = self.make_fake_codex("fake_codex_ok.py", f"""
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    if m == "initialize":
        print(json.dumps({{"id": msg["id"], "result": {{"userAgent": "fake"}}}}), flush=True)
    elif m == "account/rateLimits/read":
        print(json.dumps({{"id": msg["id"], "result": {{
            "accountId": "acct_secret_12345",
            "rateLimits": {{
                "planType": "pro",
                "primary": {{"usedPercent": 25, "windowDurationMins": 300, "resetsAt": {r5 + 1}}},
                "secondary": {{"usedPercent": 20, "windowDurationMins": 10080, "resetsAt": {rw - 1}}},
            }},
            "rateLimitResetCredits": None,
        }}}}), flush=True)
""")
        # WHEN: scheduled live query succeeds
        ok = watchdog.poll_cx_quota(conn, codex_bin=fake, now=now, timeout=5)
        self.assertTrue(ok)

        # THEN: mata shows current 5h (25%) and week (20%) usage, merged +-1s window, and data time
        snap = watchdog.snapshot(conn, {}, now=now)
        cx = [a for a in snap["agents"] if a["agent"] == "cx"][0]
        by_min = {w["window_minutes"]: w for w in cx["windows"]}
        self.assertEqual(by_min[300]["used_percent"], 25.0)
        self.assertEqual(by_min[10080]["used_percent"], 20.0)
        # +-1s resets_at drift must NOT create a new window: history has both old and new points
        self.assertEqual([h[1] for h in by_min[300]["history"]], [20.0, 25.0])
        self.assertEqual([h[1] for h in by_min[10080]["history"]], [19.0, 20.0])
        self.assertEqual(cx["quota_updated_at"], "2026-12-23 20:25")
        self.assertEqual(by_min[300]["snapshot_at"], "2026-12-23 20:25")

        txt = watchdog.frame_text(watchdog.top_frame(snap, "7d", 160, 45))
        self.assertIn("25.0%", txt)
        self.assertIn("20.0%", txt)
        self.assertIn("2026-12-23 20:25", txt)

        # accountId must never be persisted in DB or snapshot JSON
        self.assertNotIn("acct_secret_12345", json.dumps(snap))
        dump = "\n".join(conn.iterdump())
        self.assertNotIn("acct_secret_12345", dump)

    def test_AGENTS_567_S01_rate_limit_5min_multiprocess_and_nonblocking(self):
        counter = os.path.join(self.d, "calls.txt")
        fake = self.make_fake_codex("fake_codex_cnt.py", f"""
import json, sys, time
with open({counter!r}, "a") as f:
    f.write("1\\n")
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    if m == "initialize":
        print(json.dumps({{"id": msg["id"], "result": {{}}}}), flush=True)
    elif m == "account/rateLimits/read":
        print(json.dumps({{"id": msg["id"], "result": {{
            "rateLimits": {{
                "planType": "pro",
                "primary": {{"usedPercent": 30, "windowDurationMins": 300, "resetsAt": 1798020000}},
                "secondary": {{"usedPercent": 22, "windowDurationMins": 10080, "resetsAt": 1798500000}},
            }}
        }}}}), flush=True)
""")
        conn = watchdog.connect(self.db)
        t0 = 1798000000.0
        self.assertTrue(watchdog.poll_cx_quota(conn, codex_bin=fake, now=t0, timeout=5))
        # Within 5 minutes (299s): skipped
        self.assertFalse(watchdog.poll_cx_quota(conn, codex_bin=fake, now=t0 + 299, timeout=5))
        self.assertEqual(len(open(counter).read().splitlines()), 1)
        # After 5 minutes (301s): runs again
        self.assertTrue(watchdog.poll_cx_quota(conn, codex_bin=fake, now=t0 + 301, timeout=5))
        self.assertEqual(len(open(counter).read().splitlines()), 2)

        # Multi-process race: two processes trying at the same timestamp only run once
        t1 = t0 + 700
        env = dict(os.environ, WATCHDOG_CODEX_BIN=fake)
        p1 = subprocess.Popen([sys.executable, watchdog.__file__, "--db", self.db,
                               "poll-cx", "--now", str(t1)], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p2 = subprocess.Popen([sys.executable, watchdog.__file__, "--db", self.db,
                               "poll-cx", "--now", str(t1)], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p1.wait(timeout=10)
        p2.wait(timeout=10)
        self.assertEqual(len(open(counter).read().splitlines()), 3)

        # Non-blocking async trigger: even if codex sleeps 2s, trigger returns in <0.5s
        slow = self.make_fake_codex("fake_codex_slow.py", """
import json, sys, time
time.sleep(2.0)
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        print(json.dumps({"id": msg["id"], "result": {}}), flush=True)
    elif msg.get("method") == "account/rateLimits/read":
        print(json.dumps({"id": msg["id"], "result": {"rateLimits": {}}}), flush=True)
""")
        t_start = watchdog.time.time()
        with mock.patch.dict(os.environ, {"WATCHDOG_CODEX_BIN": slow}):
            watchdog.trigger_cx_poll_async(self.db, now=t1 + 400)
        elapsed = watchdog.time.time() - t_start
        self.assertLess(elapsed, 0.5)

    def test_AGENTS_567_S02_failure_fallback_and_timestamp(self):
        # GIVEN: last known local session data at 16:54 +08:00 + cc usage
        now = datetime(2026, 12, 23, 20, 25, tzinfo=watchdog.TZ).timestamp()
        r5 = int(now) + 3600
        rw = int(now) + 86400 * 5
        old_ts_iso = "2026-12-23T08:54:00.000Z"  # 16:54 +08:00
        rl_old = {
            "primary": {"used_percent": 20, "window_minutes": 300, "resets_at": r5},
            "secondary": {"used_percent": 19, "window_minutes": 10080, "resets_at": rw},
            "plan_type": "pro",
        }
        self.write(os.path.join(self.cx, "old.jsonl"),
                   cx_meta("xold", "/w", old_ts_iso, provider="openai")
                   + cx_turn(ts=old_ts_iso)
                   + cx_tc(500, ts=old_ts_iso, rl=rl_old))
        self.write(os.path.join(self.cc, "a.jsonl"), cc_line("m1", "r1", 42, ts=old_ts_iso))
        conn = self.collect()

        # Case 1: codex not logged in (RPC error)
        fake_auth = self.make_fake_codex("fake_codex_auth.py", """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        print(json.dumps({"id": msg["id"], "result": {}}), flush=True)
    elif msg.get("method") == "account/rateLimits/read":
        print(json.dumps({"id": msg["id"], "error": {"code": -32000, "message": "not logged in\\ntoken=sk-secret"}}), flush=True)
""")
        # Case 2: timeout
        fake_hang = self.make_fake_codex("fake_codex_hang.py", "import time; time.sleep(30)")
        # Case 3: unexpected format
        fake_bad = self.make_fake_codex("fake_codex_bad.py", """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        print(json.dumps({"id": msg["id"], "result": {}}), flush=True)
    elif msg.get("method") == "account/rateLimits/read":
        print(json.dumps({"id": msg["id"], "result": {"unexpected": 123}}), flush=True)
""")

        for idx, (bin_path, tout) in enumerate((
            (fake_auth, 5),
            (fake_hang, 0.3),
            (fake_bad, 5),
            (os.path.join(self.d, "nonexistent-codex"), 5),
        )):
            err_buf = io.StringIO()
            with mock.patch.object(sys, "stderr", err_buf):
                ok = watchdog.poll_cx_quota(conn, codex_bin=bin_path, now=now + idx * 400,
                                            timeout=tout, force=True)
            self.assertFalse(ok)
            row = conn.execute("SELECT last_error FROM cx_poll_state WHERE agent='cx'").fetchone()
            self.assertIsNotNone(row)
            self.assertTrue(row[0])
            self.assertNotIn("\n", row[0])
            self.assertNotIn("sk-secret", row[0])
            self.assertNotIn("auth.json", row[0])
            # One-line failure log on stderr without sensitive data
            err_lines = [l for l in err_buf.getvalue().splitlines() if l.strip()]
            self.assertEqual(len(err_lines), 1)
            self.assertNotIn("sk-secret", err_lines[0])

        # THEN: fallback to last known data (20%, 19%) with its timestamp (16:54), other features intact
        snap = watchdog.snapshot(conn, {}, now=now)
        cx = [a for a in snap["agents"] if a["agent"] == "cx"][0]
        by_min = {w["window_minutes"]: w for w in cx["windows"]}
        self.assertEqual(by_min[300]["used_percent"], 20.0)
        self.assertEqual(by_min[10080]["used_percent"], 19.0)
        self.assertEqual(cx["quota_updated_at"], "2026-12-23 16:54")
        txt = watchdog.frame_text(watchdog.top_frame(snap, "7d", 160, 45))
        self.assertIn("2026-12-23 16:54", txt)
        # Other mata features (cc usage) unaffected
        self.assertTrue(any(m["agent"] == "cc" for m in snap["models_7d"]))

        # Menu bar (WatchdogBar) shows fallback data timestamp
        snap_file = os.path.join(self.d, "snap_s02.json")
        self.write(snap_file, json.dumps(snap))
        r = subprocess.run([self.bar_bin(), "--self-test", "codex_quota", "--fixture", snap_file],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["cx_updated_at"], "2026-12-23 16:54")

        # Common install path lookup when PATH is empty
        fake_common = self.make_fake_codex("common_codex", "pass")
        with mock.patch.dict(os.environ, {"PATH": ""}, clear=False), \
             mock.patch.object(watchdog, "CODEX_COMMON_PATHS", (fake_common,)):
            self.assertEqual(watchdog.find_codex_bin(), fake_common)

    def test_AGENTS_567_S03_no_leftover_process(self):
        pid_ok = os.path.join(self.d, "ok.pid")
        fake_ok = self.make_fake_codex("fake_codex_pid_ok.py", f"""
import json, os, sys
with open({pid_ok!r}, "w") as f:
    f.write(str(os.getpid()))
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        print(json.dumps({{"id": msg["id"], "result": {{}}}}), flush=True)
    elif msg.get("method") == "account/rateLimits/read":
        print(json.dumps({{"id": msg["id"], "result": {{
            "rateLimits": {{
                "planType": "pro",
                "primary": {{"usedPercent": 10, "windowDurationMins": 300, "resetsAt": 1798020000}},
            }}
        }}}}), flush=True)
""")
        pid_to = os.path.join(self.d, "to.pid")
        fake_to = os.path.join(self.d, "fake_codex_pid_to.sh")
        self.write(fake_to, "#!/bin/sh\necho $$ > %r\nexec sleep 60\n" % pid_to)
        os.chmod(fake_to, 0o755)
        conn = watchdog.connect(self.db)
        self.assertTrue(watchdog.poll_cx_quota(conn, codex_bin=fake_ok, now=1798000000.0, timeout=5, force=True))
        with open(pid_ok) as f:
            p1 = int(f.read().strip())
        with self.assertRaises(ProcessLookupError):
            os.kill(p1, 0)

        self.assertFalse(watchdog.poll_cx_quota(conn, codex_bin=fake_to, now=1798000500.0, timeout=0.5, force=True))
        with open(pid_to) as f:
            p2 = int(f.read().strip())
        with self.assertRaises(ProcessLookupError):
            os.kill(p2, 0)

    def test_AGENTS_567_S04_free_reset_credits_and_no_consume(self):
        methods_log = os.path.join(self.d, "methods.log")
        expires_epoch = int(datetime(2026, 12, 31, 23, 59, tzinfo=watchdog.TZ).timestamp())
        fake = self.make_fake_codex("fake_codex_credits.py", f"""
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    with open({methods_log!r}, "a") as f:
        f.write(str(m) + "\\n")
    if m == "initialize":
        print(json.dumps({{"id": msg["id"], "result": {{}}}}), flush=True)
    elif m == "account/rateLimits/read":
        print(json.dumps({{"id": msg["id"], "result": {{
            "accountId": "acct_secret_999",
            "rateLimits": {{
                "planType": "pro",
                "primary": {{"usedPercent": 80, "windowDurationMins": 300, "resetsAt": 1798020000}},
                "secondary": {{"usedPercent": 45, "windowDurationMins": 10080, "resetsAt": 1798500000}},
            }},
            "rateLimitResetCredits": {{
                "availableCount": 2,
                "credits": [
                    {{"id": "cred_secret_999", "status": "available", "grantedAt": 1797000000,
                      "expiresAt": {expires_epoch}, "resetType": "codexRateLimits"}}
                ]
            }}
        }}}}), flush=True)
""")
        conn = watchdog.connect(self.db)
        now = datetime(2026, 12, 23, 20, 25, tzinfo=watchdog.TZ).timestamp()
        self.assertTrue(watchdog.poll_cx_quota(conn, codex_bin=fake, now=now, timeout=5, force=True))

        # THEN: snapshot and terminal show available count + expiry time
        snap = watchdog.snapshot(conn, {}, now=now)
        cx = [a for a in snap["agents"] if a["agent"] == "cx"][0]
        self.assertEqual(cx["reset_credits"]["available_count"], 2)
        self.assertEqual(cx["reset_credits"]["expires_at"], "2026-12-31 23:59")
        self.assertEqual(cx["reset_credits"]["expires_at_epoch"], expires_epoch)

        txt = watchdog.frame_text(watchdog.top_frame(snap, "7d", 160, 45))
        self.assertIn("2", txt)
        self.assertIn("2026-12-31 23:59", txt)

        # AND: credit id and accountId never stored; consume method never called
        self.assertNotIn("cred_secret_999", json.dumps(snap))
        self.assertNotIn("cred_secret_999", "\n".join(conn.iterdump()))
        methods = open(methods_log).read().splitlines()
        self.assertEqual(methods, ["initialize", "initialized", "account/rateLimits/read"])
        self.assertFalse(any("consume" in m.lower() for m in methods))

        # Menu bar (WatchdogBar) decodes quota_updated_at & reset_credits
        snap_file = os.path.join(self.d, "snap_567.json")
        self.write(snap_file, json.dumps(snap))
        r = subprocess.run([self.bar_bin(), "--self-test", "codex_quota", "--fixture", snap_file],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"--self-test codex_quota failed:\n{r.stdout}\n{r.stderr}")
        bar_data = json.loads(r.stdout)
        self.assertEqual(bar_data["cx_updated_at"], "2026-12-23 20:25")
        self.assertEqual(bar_data["cx_reset_credits_count"], 2)
        self.assertEqual(bar_data["cx_reset_credits_expires_at"], "2026-12-31 23:59")

    def test_AGENTS_567_coalesced_and_fragmented_stdout(self):
        # Case 1: notification + id 2 reply arrive in a single write (no further stdout data)
        fake_coalesced = self.make_fake_codex("fake_codex_coalesced.py", """
import json, os, sys
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    if m == "initialize":
        os.write(1, (json.dumps({"id": msg["id"], "result": {}}) + "\\n").encode())
    elif m == "account/rateLimits/read":
        notif = json.dumps({"method": "account/rateLimits/updated", "params": {}})
        reply = json.dumps({"id": msg["id"], "result": {
            "rateLimits": {
                "planType": "pro",
                "primary": {"usedPercent": 33, "windowDurationMins": 300, "resetsAt": 1798030000},
                "secondary": {"usedPercent": 21, "windowDurationMins": 10080, "resetsAt": 1798500000},
            }
        }})
        os.write(1, (notif + "\\n" + reply + "\\n").encode())
""")
        res1 = watchdog.query_codex_rate_limits(fake_coalesced, timeout=2.0)
        self.assertEqual([(w[0], w[2]) for w in res1["windows"]], [(300, 33.0), (10080, 21.0)])

        # Case 2: a single JSON response line split across two separate writes
        fake_split = self.make_fake_codex("fake_codex_split.py", """
import json, os, sys, time
for line in sys.stdin:
    msg = json.loads(line)
    m = msg.get("method")
    if m == "initialize":
        os.write(1, (json.dumps({"id": msg["id"], "result": {}}) + "\\n").encode())
    elif m == "account/rateLimits/read":
        raw = (json.dumps({"id": msg["id"], "result": {
            "rateLimits": {
                "planType": "pro",
                "primary": {"usedPercent": 44, "windowDurationMins": 300, "resetsAt": 1798030000},
            }
        }}) + "\\n").encode()
        mid = len(raw) // 2
        os.write(1, raw[:mid])
        time.sleep(0.05)
        os.write(1, raw[mid:])
""")
        res2 = watchdog.query_codex_rate_limits(fake_split, timeout=2.0)
        self.assertEqual([(w[0], w[2]) for w in res2["windows"]], [(300, 44.0)])


if __name__ == "__main__":
    unittest.main()
