"""AGENTS-600: terminal UI. BDD in specs/AGENTS-600-tui-k9s.md. All data here is synthetic."""
import codecs
import contextlib
import fcntl
import io
import json
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

import mata_tui as ui
import watchdog

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = 1797000000  # 2026-12-11 22:40 +08:00


def win(minutes, pct, resets, est, bucket=None, expired=False):
    return {"window_minutes": minutes, "label": "x", "bucket": bucket, "used_percent": pct,
            "expired": expired, "resets_in_minutes": resets, "est_full_usd": est,
            "snapshot_at": "2026-12-11 22:30"}


def model(agent, name, provider, tokens, usd):
    return {"agent": agent, "model": name, "provider": provider, "tokens": tokens, "usd": usd}


def a_run(i, ticket, agent, provider, name, tokens, usd, today=False):
    return {"id": "run%d" % i, "ticket": ticket, "agent": agent, "provider": provider,
            "model": name, "effort": "low", "last_at": NOW - (600 if today else 2 * 86400),
            "tokens_7d": tokens, "usd_7d": usd, "tokens_today": tokens // 2 if today else 0,
            "usd_today": (usd and usd / 2) if today else 0.0}


def sample():
    models = [model("cc", "claude-opus-5-5", "anthropic", 123456789, 120.5),
              model("cc", "claude-sonnet-5-5", "anthropic", 4056700, 30.25),
              model("cx", "gpt-6.1-sol", "openai", 2500000, 12.0),
              model("cx", "qwen4-local", "strata", 900000, None),
              model("gm", "gemini-4-neon", "google", 999, 0.0)]
    return {
        "generated_at": "2026-12-11T22:40:00+08:00", "timezone": "Asia/Taipei",
        "usd_7d": 162.75, "usd_today": 21.5, "models_7d": models, "models_today": models[:2],
        "agents": [
            {"agent": "gm", "quota_updated_at": "2026-12-11 22:31", "windows": [
                win(300, 0.0, 0, None, "gemini-5h", True), win(10080, 1.4, 8000, 0.0, "gemini-weekly"),
                win(300, 77.0, 10, None, "3p-5h")]},
            {"agent": "cc", "quota_updated_at": "2026-12-11 22:32", "windows": [
                win(300, 21.0, 225, 31.4), win(10080, 51.2, 9005, 350.0)]},
            {"agent": "cx", "quota_updated_at": "2026-12-11 22:33", "windows": [
                win(10080, 24.0, 3000, 88.8)],
             "reset_credits": {"available_count": 2, "expires_at": "2026-12-31 23:59"}}],
        "runs": [a_run(1, "DEMO-1", "cc", "anthropic", "claude-opus-5-5", 5000000, 9.5, True),
                 a_run(2, "DEMO-1", "cx", "openai", "gpt-6.1-sol", 700000, 2.5),
                 a_run(3, "DEMO-1", "cc", "anthropic", "claude-haiku-5-5", 80000, 0.25),
                 a_run(4, "DEMO-2", "cx", "openai", "gpt-6.1-sol", 9000000, 4.0, True),
                 a_run(5, "DEMO-3", "cx", "strata", "qwen4-local", 40000, None)]}


def nasty():
    """Wide characters, control characters, huge numbers, long names."""
    s = sample()
    long = "測試票號超長名稱🙂é\x1b[31m-1234567890-abcdefghij"
    s["runs"] += [a_run(9, long, "未知代理程式名稱很長", "供應商名稱也很長很長", "模型名稱" * 9, 10**12, 1234567.0)]
    s["models_7d"] = s["models_7d"] + [model("未知代理程式名稱很長", "模型名稱" * 9, "供應商" * 6, 10**12, 1234567.0)]
    s["usd_7d"] = 1234567.89
    s["agents"].append({"agent": "未知代理程式名稱很長", "windows": [win(300, 100, 99999, 1234567.0)]})
    for a in s["agents"]:
        for w in a["windows"]:
            if w["window_minutes"] == 10080:
                w["used_percent"] = 100.0
    return s


def press(state, snap, *keys):
    for k in keys:
        state, _ = ui.on_key(state, k, snap)
    return state


def typed(s):
    return list(s)


STATES = {  # name: keys from the start view
    "usage": (), "models": ("2",), "models-drilled": ("enter",), "tickets": ("3",),
    "ticket-detail": ("3", "enter"), "ticket-runs": ("3", "enter", "enter"), "help": ("?",), "describe-usage": ("d",),
    "describe-model": ("2", "d"), "describe-ticket": ("3", "d"),
    "describe-group": ("3", "enter", "d"), "describe-run": ("3", "enter", "enter", "d"), "command": (":", "m"), "command-empty": (":",),
    "filter": ("/", "c"), "filter-on": ("3", "/", "d", "e", "enter"),
    "status": (":", "z", "z", "enter")}


def views(snap):
    for name, keys in STATES.items():
        yield name, press(ui.new_state(), snap, *keys)


def text(state, snap, cols=94, rows=30):
    return [("".join(t for t, _ in l)) for l in ui.frame(state, snap, cols, rows, host="demo")]


def view_of(state):
    return state["stack"][-1]["view"]


class Pure(unittest.TestCase):
    def setUp(self):
        self.s = watchdog.hide_3p(sample())

    def assertFrame(self, lines, cols):
        """Every line is cols wide and the box is complete."""
        for l in lines:
            self.assertEqual(ui.width(l), cols, l)
        top = next(i for i, l in enumerate(lines) if l.startswith("╭── "))
        end = next(i for i, l in enumerate(lines) if l.startswith("╰"))
        self.assertEqual(top, 4)
        self.assertTrue(lines[top].endswith("╮"))
        self.assertEqual(lines[end], "╰" + "─" * (cols - 2) + "╯")
        for l in lines[top + 1:end]:
            self.assertTrue(l.startswith("│") and l.endswith("│"), l)

    def test_AGENTS_600_S1_opens_on_usage(self):
        st = ui.new_state()
        lines = ui.frame(st, self.s, 94, 30)
        self.assertIn("╭── usage(3)[", "".join(t for t, _ in lines[4]))
        chips = [(t, s) for t, s in lines[-1] if s.endswith(("@border", "@crumb"))]
        self.assertEqual(chips, [(" usage ", "bg bold @border")])
        self.assertNotIn("quota", "\n".join(text(st, self.s)).lower())

    def test_AGENTS_600_S2_mobile_54(self):
        for name, st in views(self.s):
            with self.subTest(name):
                lines = text(st, self.s, 54)
                self.assertFrame(lines, 54)
                self.assertTrue(lines[0].startswith("● mata  7d  $162.75  @22:40:00"))
                self.assertEqual(lines[1].strip(), "claude:51%  codex:24%  gemini:1%")
                self.assertEqual(lines[2].strip(), "<:>cmd </>flt <↵>open <d>desc <?>help")

    def test_AGENTS_600_S3_header_columns(self):
        for snap in (self.s, nasty()):
            for cols in (94, 118):
                lines = text(ui.new_state(), snap, cols)
                at = {lines[i].index(k) for i, k in enumerate(("<1-3>", "<:>", "<t>"))}
                self.assertEqual(len(at), 1)
                self.assertEqual(len({lines[i].index(k) for i, k in
                                      enumerate(("<enter>", "</>", "<s>"))}), 1)
        self.assertEqual(lines[0].index("<1-3>"), 56)  # floor(118 * 0.48)
        self.assertIn("Context: mata (demo)", lines[0])

    def test_AGENTS_600_S4_commands(self):
        for name, st in views(self.s):
            if st["prompt"]:
                continue
            for cmd, want in (("u", "usage"), ("m", "models"), ("t", "tickets"), ("h", "help"),
                              ("usage", "usage"), ("q", "usage"), ("quota", "usage")):
                for keys in (("enter",), ("tab", "enter")):
                    if keys[0] == "tab" and cmd == "usage":
                        continue  # Tab on a complete command goes to the next one
                    got = press(st, self.s, ":", *typed(cmd), *keys)
                    self.assertEqual(view_of(got), want, (name, cmd, keys))
                    self.assertIsNone(got["prompt"])
            for cmd, want in (("7d", "7d"), ("7", "7d"), ("today", "today"), ("to", "today"),
                              ("1d", "today")):
                for start in ("7d", "today"):
                    got = press(dict(st, period=start), self.s, ":", *typed(cmd), "enter")
                    self.assertEqual((got["period"], view_of(got)), (want, view_of(st)))
        st = press(ui.new_state(), self.s, "3", ":", "z", "z", "enter")
        self.assertEqual(view_of(st), "tickets")
        self.assertIn('! unknown cmd ":zz" — try :u', text(st, self.s)[3])
        self.assertNotIn("unknown", "".join(text(press(st, self.s, "j"), self.s)))

    def test_AGENTS_600_command_prompt_keys(self):
        st = press(ui.new_state(), self.s, ":")
        self.assertIn("u|m|t|h|7d|today (Tab 補全)", text(st, self.s)[3])
        self.assertEqual(press(st, self.s, "tab")["text"], "usage")
        self.assertEqual(press(st, self.s, "tab", "tab")["text"], "models")
        self.assertEqual(press(st, self.s, *typed("7d"), "tab")["text"], "usage")
        st = press(st, self.s, "m")
        line = ui.frame(st, self.s, 94, 30)[3]
        self.assertEqual(line[:3], [(" :", "cyan bold @prompt"), ("m", "white @prompt"),
                                    ("odels", "dim @prompt")])
        self.assertIn("Tab 補全 · ↵ → :models", text(st, self.s)[3])
        self.assertIn("Tab/↵", text(st, self.s, 54)[3])
        self.assertEqual(press(st, self.s, "right")["text"], "models")
        self.assertEqual(press(st, self.s, "backspace")["text"], "")
        st = press(st, self.s, "q", "esc")  # q is text while a prompt is open
        self.assertEqual((st["prompt"], st["text"], view_of(st)), (None, "", "usage"))
        self.assertEqual(ui.on_key(st, "q", self.s)[1], "quit")
        self.assertEqual(ui.on_key(press(st, self.s, ":"), "ctrl-c", self.s)[1], "quit")

    def test_AGENTS_600_S5_tickets(self):
        st = press(ui.new_state(), self.s, "3")
        lines = text(st, self.s)
        self.assertIn("tickets(3/3)[7d · ↵ drill]", lines[4])
        rows = [l for l in lines if "DEMO-" in l]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0].strip("│").split(), [
            "DEMO-1", "3", "anthropic,openai", "claude-opus-5-5", "5780.0k", "$12.25"])
        self.assertEqual(rows[2].strip("│").split()[-1], "-")  # unknown price, never $0.00
        st = press(st, self.s, "j", "k", "k")
        self.assertEqual(st["stack"][-1]["key"], "DEMO-1")
        st = press(st, self.s, "j")
        inside = press(st, self.s, "enter")
        lines = text(inside, self.s)
        self.assertIn("models(1)[DEMO-2 · esc back]", lines[4])
        self.assertIn(" DEMO-2 ", lines[-1])
        rows = text(press(ui.new_state(), self.s, "3", "enter"), self.s)
        self.assertEqual([l.strip("│").split()[5] for l in rows[6:9]], ["22:30", "12/09", "12/09"])
        runs = text(press(inside, self.s, "enter"), self.s)
        self.assertEqual(runs[6].strip("│").split()[0], "22:30")
        self.assertEqual(press(inside, self.s, "j", "esc"), st)

    def test_AGENTS_600_period_and_sort(self):
        st = press(ui.new_state(), self.s, "3", "t")
        lines = text(st, self.s)
        self.assertIn("tickets(2/2)[today", lines[4])
        self.assertIn("$21.50", lines[1])
        self.assertIn("$4.75", next(l for l in lines if "DEMO-1" in l))
        st = press(ui.new_state(), self.s, "3")
        self.assertIn("COST↓", text(st, self.s)[5])
        st = press(st, self.s, "s")
        self.assertIn("TOKENS↓", text(st, self.s)[5])
        self.assertIn("DEMO-2", text(st, self.s)[6])
        st = press(st, self.s, "s")
        self.assertIn("TICKET↓", text(st, self.s)[5])
        self.assertIn("claude-opus-5-5", text(st, self.s)[6])  # TOP MODEL stays the costliest

    def test_AGENTS_600_filter(self):
        st = press(ui.new_state(), self.s, "3", "/", "D", "2")
        self.assertIn("live filter · ↵/Esc", text(st, self.s)[3])
        self.assertIn("tickets(1/3)", text(st, self.s)[4])  # live, subsequence, any case
        st = press(st, self.s, "enter")
        self.assertIn("/D2 (Esc to clear)", text(st, self.s)[3])
        self.assertEqual(press(st, self.s, "enter", "esc"), press(st, self.s, "down"))
        st = press(st, self.s, "esc")
        self.assertIn("tickets(3/3)", text(st, self.s)[4])
        # A match must be inside one field: "claude" + "anthropic" do not join.
        self.assertIn("no match", "".join(text(press(st, self.s, "/", *typed("opuspic")), self.s)))

    def test_AGENTS_600_S6_help(self):
        for name, st in views(self.s):
            if st["prompt"] or name == "help":
                continue
            st = dict(st, status="")
            opened = press(st, self.s, "?")
            self.assertEqual(view_of(opened), "help", name)
            self.assertIn("help[k9s commands & keybindings · esc/? close]", text(opened, self.s)[4])
            self.assertEqual(press(opened, self.s, "?"), st)
            self.assertEqual(press(opened, self.s, "esc"), st)

    def test_AGENTS_600_S8_selection_inside_borders(self):
        for cols in (54, 94, 118):
            for keys, n in (((), 2), (("j",), 1), (("2",), 1), (("3",), 1)):
                lines = ui.frame(press(ui.new_state(), self.s, *keys), self.s, cols, 30)
                sel = [l for l in lines if any("@sel" in s for _, s in l)]
                self.assertEqual(len(sel), n)
                for l in sel:
                    self.assertEqual((l[0], l[-1]), (("│", "border"), ("│", "border")))
                    self.assertTrue(all("@sel" in s for _, s in l[1:-1]))
                    self.assertGreater(len({s.split()[0] for _, s in l[2:-1]}), 1)  # own colours
                    self.assertEqual(ui.line_width(l[1:-1]), cols - 2)

    def test_AGENTS_600_S9_every_width(self):
        for snap in (self.s, nasty(), None):
            for name, st in views(snap or {"agents": []}) if snap else [("usage", ui.new_state())]:
                for cols in range(40, 201):
                    lines = text(st, snap, cols, 12 if cols % 2 else 30)
                    self.assertFrame(lines, cols)
                    self.assertEqual(len(lines), 12 if cols % 2 else 30)
                    self.assertNotIn("\x1b", "".join(lines))
        for size in ((39, 30), (94, 11), (5, 5)):
            lines = text(ui.new_state(), self.s, *size)
            self.assertEqual(len(lines), 1)
            self.assertTrue("視窗太小".startswith(lines[0].rstrip("…")))

    def test_AGENTS_600_usage_rows(self):
        lines = text(ui.new_state(), self.s)
        body = [l.strip("│").rstrip() for l in lines[6:14]]
        self.assertEqual(body[0], " Claude-Code   Anthropic  5h   ███▍░░░░░░░░░░░░  21.0%   3h 45m    $31.40")
        self.assertEqual(body[1].split()[0], "7d")
        self.assertEqual(body[2], "")
        self.assertEqual(body[3].split()[:3], ["Codex", "OpenAI", "7d"])  # no 5h window: one line
        self.assertEqual(body[4], " ✦ reset credit: 2 available (expires 2026-12-31 23:59)")
        self.assertEqual(body[6].split()[-3:], ["0.0%", "-", "-"])  # expired
        small = text(ui.new_state(), self.s, 54)
        self.assertIn(" ✦ credit: 2 available", small[10])
        self.assertIn("~$31", small[6])
        # The spec column widths: 46 compact, 73 standard, 81 wide (plus 2 borders).
        for cols, want in ((54, 46), (94, 73), (118, 81)):
            self.assertEqual(ui.width(text(ui.new_state(), self.s, cols)[6].strip("│").rstrip()), want)

    def test_AGENTS_600_describe(self):
        def pairs(*keys):
            return [l[1:15].strip() for l in text(press(ui.new_state(), self.s, *keys), self.s)
                    if l.startswith("│") and l.strip("│ ")]
        self.assertEqual(pairs("d"), ["Agent", "Provider", "As Of", "5h Usage", "7d Usage",
                                      "Reset Credits"])
        self.assertEqual(pairs("3", "d"), ["Ticket", "Total Runs", "7d Cost", "Today Cost",
                                           "Providers", "Models"])
        self.assertEqual(pairs("2", "enter"), ["Model", "Agent", "Provider", "Tokens", "Cost"])
        st = press(ui.new_state(), self.s, "d")
        self.assertEqual(press(st, self.s, "d"), st)
        self.assertIn("51.2% · reset 6d 6h · est $350.00 ", "".join(text(st, self.s, 54)))

    def test_AGENTS_600_scroll_keeps_selection_visible(self):
        self.s["runs"] = [a_run(i, "DEMO-%d" % i, "cc", "anthropic", "claude-opus-5-5", 1000, 99.0 - i)
                          for i in range(60)]
        st = press(ui.new_state(), self.s, "3")
        for i in range(61):
            lines = ui.frame(st, self.s, 94, 16)
            sel = ["".join(t for t, _ in l) for l in lines if any("@sel" in s for _, s in l)]
            self.assertEqual(sel[0].split()[1], "DEMO-%d" % min(i, 59))
            self.assertEqual(len(lines), 16)
            self.assertIn("tickets", "".join(t for t, _ in lines[-1]))
            st = press(st, self.s, "j")
        # Selection follows its ticket when new data moves the row.
        st = press(ui.new_state(), self.s, "3", "j", "j")
        self.s["runs"][2]["usd_7d"] = 500.0
        v = st["stack"][-1]
        self.assertEqual(ui.selected(v, ui.view_items(st, self.s, v)), 0)
        # Help text scrolls on a short screen and stops at its end.
        st = dict(press(ui.new_state(), self.s, "?"), size=(54, 12))
        end = press(st, self.s, *["j"] * 50)
        self.assertIn("quit", "".join(text(end, self.s, 54, 12)))
        self.assertNotEqual(press(end, self.s, "k"), end)

    def long_lists(self):
        """(row count, start state) of lists that are longer than a 16-row screen."""
        self.s["runs"] = [a_run(i, "DEMO-%d" % i, "cc", "anthropic", "claude-opus-5-5", 1000, 99.0 - i)
                          for i in range(40)]
        self.s["runs"] += [a_run(100 + i, "DEMO-0", "cc", "anthropic", "claude-opus-5-5", 1000, 50.0 - i)
                           for i in range(29)]
        self.s["runs"] += [a_run(200 + i, "DEMO-0", "cc", "anthropic", "model-%d" % i, 1000, 9.0)
                           for i in range(29)]
        for name, n, keys in (("tickets", 40, ("3",)), ("ticket-detail", 30, ("3", "enter")),
                              ("ticket-runs", 30, ("3", "enter", "enter"))):
            st = press(ui.new_state(), self.s, *keys)
            self.assertEqual(view_of(st), name)
            yield name, n, st

    def index(self, st):
        v = st["stack"][-1]
        return ui.selected(v, ui.view_items(st, self.s, v))

    def test_AGENTS_605_S1_down_stops_at_the_last_row(self):
        for name, n, st in self.long_lists():
            for key in ("j", "down"):
                with self.subTest(view=name, key=key):
                    last = press(st, self.s, *[key] * (n - 1))
                    self.assertEqual(self.index(last), n - 1)
                    after = press(last, self.s, key)
                    self.assertEqual(self.index(after), n - 1)
                    self.assertEqual(ui.frame(after, self.s, 94, 16), ui.frame(last, self.s, 94, 16))
                    self.assertEqual(self.index(press(after, self.s, "k")), n - 2)

    def test_AGENTS_605_S2_up_stops_at_the_first_row(self):
        for name, n, st in self.long_lists():
            for key in ("k", "up"):
                with self.subTest(view=name, key=key):
                    self.assertEqual(self.index(st), 0)
                    after = press(st, self.s, key)
                    self.assertEqual(self.index(after), 0)
                    self.assertEqual(ui.frame(after, self.s, 94, 16), ui.frame(st, self.s, 94, 16))
                    self.assertEqual(self.index(press(after, self.s, "j")), 1)

    def grouped(self, *keys, name="claude-opus-5-5"):
        """DEMO-1 opened: 3 low runs and 1 high run of one model, 2 unpriced runs of another."""
        self.s["runs"] = [a_run(1, "DEMO-1", "cc", "anthropic", name, 5000000, 9.5, True),
                          a_run(2, "DEMO-1", "cc", "anthropic", name, 300000, 1.25),
                          a_run(3, "DEMO-1", "cc", "anthropic", name, 200000, 0.5, True),
                          dict(a_run(4, "DEMO-1", "cc", "anthropic", name, 80000, 2.0), effort="high"),
                          a_run(5, "DEMO-1", "cx", "strata", "qwen4-local", 40000, None),
                          a_run(6, "DEMO-1", "cx", "strata", "qwen4-local", 2000, None),
                          a_run(7, "DEMO-2", "cc", "anthropic", name, 7000000, 30.0)]
        return press(ui.new_state(), self.s, "3", "j", "enter", *keys)

    def cells(self, state, cols=94):
        lines = text(state, self.s, cols)
        end = next(i for i, l in enumerate(lines) if l.startswith("╰"))
        return [l.strip("│").split() for l in lines[5:end] if l.strip("│ ")]

    def test_AGENTS_607_S1_one_row_per_model(self):
        st = self.grouped()
        self.assertIn("╭── models(3)[DEMO-1 · esc back]", text(st, self.s)[4])
        self.assertEqual(self.cells(st), [
            ["AGENT", "PROVIDER", "MODEL", "EFFORT", "RUNS", "LAST", "TOKENS", "COST↓"],
            ["Claude-Code", "anthropic", "claude-opus-5-5", "low", "3", "22:30", "5500.0k", "$11.25"],
            ["Claude-Code", "anthropic", "claude-opus-5-5", "high", "1", "12/09", "80.0k", "$2.00"],
            ["Codex", "strata", "qwen4-local", "low", "2", "12/09", "42.0k", "-"]])
        self.assertEqual(self.cells(st, 54)[:2], [["MODEL", "RUNS", "TOKENS", "COST↓"],
                                                  ["claude-opus-5-5", "3", "5500.0k", "$11.25"]])

    def test_AGENTS_607_S1_sums_equal_the_runs(self):
        for keys in ((), ("t",)):
            st = self.grouped(*keys)
            groups = ui.view_items(st, self.s, st["stack"][-1])
            runs = ui.run_items(self.s, st["period"], "DEMO-1")
            self.assertEqual(sum(g["runs"] for g in groups), len(runs))
            self.assertEqual(sum(g["tokens"] for g in groups), sum(r["tokens"] for r in runs))
            self.assertAlmostEqual(sum(g["usd"] or 0 for g in groups),
                                   sum(r["usd"] or 0 for r in runs))
        self.assertEqual(self.cells(st)[1:], [["Claude-Code", "anthropic", "claude-opus-5-5", "low",
                                              "2", "22:30", "2600.0k", "$5.00"]])

    def test_AGENTS_607_S1_describe_group(self):
        lines = text(self.grouped("d"), self.s)
        pairs = [l.strip("│").split(None, 1) for l in lines[5:] if l.startswith("│") and l.strip("│ ")]
        self.assertEqual([(k, v.strip()) for k, v in pairs], [
            ("Model", "claude-opus-5-5"), ("Agent", "Claude-Code"), ("Provider", "anthropic"),
            ("Effort", "low"), ("Runs", "3"), ("Last", "22:30"), ("Tokens", "5500.0k (7d)"),
            ("Cost", "$11.25 (7d)")])

    def test_AGENTS_607_S1_sort_and_filter(self):
        st = self.grouped("s", "s")
        self.assertIn("MODEL↓", text(st, self.s)[5])
        st = self.grouped("/", *"high", "enter")
        self.assertEqual([r[3] for r in self.cells(st)[1:]], ["high"])
        self.assertIn("claude-opus-5-5", text(press(st, self.s, "enter"), self.s)[4])
        self.assertEqual(press(st, self.s, "enter", "esc")["stack"][-1]["filter"], "high")

    def test_AGENTS_607_S2_enter_lists_only_the_group(self):
        def ids(state):
            return [r["key"] for r in ui.view_items(state, self.s, state["stack"][-1])]
        st = self.grouped("enter")
        self.assertEqual(view_of(st), "ticket-runs")
        self.assertEqual(ids(st), ["run1", "run2", "run3"])
        self.assertEqual(ids(self.grouped("j", "enter")), ["run4"])
        self.assertEqual(ids(self.grouped("j", "j", "enter")), ["run5", "run6"])
        self.assertIn("╭── runs(3)[DEMO-1 · claude-opus-5-5 · esc back]", text(st, self.s)[4])
        self.assertEqual(self.cells(st)[0], ["TIME", "AGENT", "PROVIDER", "MODEL", "TOKENS", "COST↓"])
        self.assertTrue(text(st, self.s)[-1].startswith(" tickets › DEMO-1 › claude-opus-5-5 "))
        self.assertEqual(ids(press(st, self.s, "t")), ["run1", "run3"])
        self.assertEqual(ids(press(st, self.s, "/", *"zzz")), [])
        self.assertEqual(ui.on_key(st, "r", self.s)[1], "refresh")
        for key in ("enter", "d"):
            run = press(st, self.s, "j", key)
            self.assertEqual(view_of(run), "describe")
            self.assertIn("$1.25 (7d)", "".join(text(run, self.s)))

    def test_AGENTS_607_S2_esc_keeps_the_selection(self):
        st = self.grouped("j")
        back = press(st, self.s, "enter", "j", "esc")
        self.assertEqual(back, st)
        sel = [l for l in ui.frame(back, self.s, 94, 30) if any("@sel" in s for _, s in l)]
        self.assertEqual(len(sel), 1)
        self.assertIn(" high ", "".join(t for t, _ in sel[0]))

    def test_AGENTS_607_S3_unpriced_group(self):
        for keys in ((), ("d",)):
            lines = text(self.grouped("j", "j", *keys), self.s)
            row = next(l for l in lines if ("Cost" if keys else "qwen4-local") in l)
            self.assertEqual(row.strip("│").split()[1 if keys else -1], "-")
            self.assertNotIn("$0.00", "".join(lines[5:]))

    def test_AGENTS_607_exact_width_with_long_model_names(self):
        for name in ("claude-opus-5-5-" + "x" * 90, "模型名稱" * 20):
            for keys in ((), ("enter",)):
                st = self.grouped(*keys, name=name)
                for cols in (54, 94, 118):
                    with self.subTest(name=name, keys=keys, cols=cols):
                        self.assertFrame(text(st, self.s, cols), cols)

    SEL_BG = {"24bit": ";48;2;22;29;43", "256": ";48;5;234"}
    ACCENT = {"24bit": {"coral": "38;2;229;122;85", "amber": "38;2;234;177;84",
                        "teal": "38;2;56;201;168", "blue": "38;2;97;175;239",
                        "violet": "38;2;198;120;221", "cyan": "38;2;86;182;194"},
              "256": {"coral": "38;5;173", "amber": "38;5;215", "teal": "38;5;43",
                      "blue": "38;5;75", "violet": "38;5;176", "cyan": "38;5;73"}}

    def drawn(self, state, cols, mode):
        """(cells, y of the selected lines): cells[y][x] is (character, SGR) from ansi()."""
        lines = ui.frame(state, self.s, cols, 30)
        screen = Screen(cols, 30)
        for y, l in enumerate(lines):
            screen.feed(("\x1b[%d;1H" % (y + 1) + ui.ansi(l, mode)).encode())
        return screen.cells, [y for y, l in enumerate(lines) if any("@sel" in s for _, s in l)]

    def selections(self):
        """(view, row, state with the row selected, state with another row selected)."""
        self.grouped()
        for name, keys, n in (("usage", (), 3), ("models", ("2",), 5), ("tickets", ("3",), 2),
                              ("ticket-detail", ("3", "j", "enter"), 3),
                              ("ticket-runs", ("3", "j", "enter", "enter"), 3)):
            st = press(ui.new_state(), self.s, *keys)
            v = st["stack"][-1]
            self.assertEqual((v["view"], len(ui.view_items(st, self.s, v))), (name, n))
            for i in range(n):
                yield (name, i, press(st, self.s, *["j"] * i),
                       press(st, self.s, *["j"] * (0 if i else 1)))

    def test_AGENTS_627_S1_text_keeps_its_colours(self):
        for name, i, st, other in self.selections():
            for cols in (54, 94, 118):
                for mode in ("24bit", "256"):
                    with self.subTest(view=name, row=i, cols=cols, mode=mode):
                        cells, ys = self.drawn(st, cols, mode)
                        before, _ = self.drawn(other, cols, mode)
                        self.assertTrue(ys)
                        for y in ys:
                            now, old = ([(c, s.split(";48;")[0]) for c, s in r[y]]
                                        for r in (cells, before))
                            self.assertEqual(now[:1] + now[2:], old[:1] + old[2:])
                        raw = "".join(ui.ansi(l, mode) for l in ui.frame(st, self.s, cols, 30))
                        self.assertNotIn("48;2;38;79;120", raw)
                        self.assertNotIn("48;5;24m", raw)

    def test_AGENTS_627_S2_marker_has_the_accent_colour(self):
        by_model = {"claude-opus": "coral", "claude-sonne": "amber", "gpt-6.1": "teal",
                    "gemini-4": "blue", "qwen4": "violet"}
        for name, i, st, _ in self.selections():
            for cols in (54, 94, 118):
                for mode in ("24bit", "256"):
                    with self.subTest(view=name, row=i, cols=cols, mode=mode):
                        cells, ys = self.drawn(st, cols, mode)
                        row = "".join(c for c, _ in cells[ys[0]])
                        want = (("coral", "teal", "blue")[i] if name == "usage" else
                                "cyan" if name == "tickets" else
                                next(c for m, c in by_model.items() if m in row))
                        for y in ys:
                            self.assertEqual(cells[y][1], (
                                "▌", "0;" + self.ACCENT[mode][want] + self.SEL_BG[mode]))
                        self.assertEqual(sum(r[1][0] == "▌" for r in cells), len(ys))

    def test_AGENTS_627_S3_background_has_no_gaps(self):
        for name, i, st, _ in self.selections():
            for cols in (54, 94, 118):
                for mode in ("24bit", "256"):
                    with self.subTest(view=name, row=i, cols=cols, mode=mode):
                        cells, ys = self.drawn(st, cols, mode)
                        for y in ys:
                            self.assertEqual([s.endswith(self.SEL_BG[mode]) for _, s in cells[y]],
                                             [False] + [True] * (cols - 2) + [False])
                            self.assertEqual((cells[y][0][0], cells[y][-1][0]), ("│", "│"))

    def test_AGENTS_627_S4_both_usage_lines_are_marked(self):
        bg = self.SEL_BG["24bit"]
        for cols in (54, 94, 118):
            with self.subTest(cols=cols):
                cells, ys = self.drawn(ui.new_state(), cols, "24bit")
                rows = ["".join(c for c, _ in cells[y]) for y in ys]
                self.assertEqual(len(ys), 2)
                self.assertIn(" 5h ", rows[0])
                self.assertIn(" 7d ", rows[1])
                for y in ys:
                    self.assertEqual(cells[y][1][0], "▌")
                    self.assertTrue(all(s.endswith(bg) for _, s in cells[y][1:-1]))
                    self.assertEqual({s for c, s in cells[y] if c == "░"},
                                     {"0;38;2;67;76;94" + bg})
                # Codex has the reset credit line.
                cells, ys = self.drawn(press(ui.new_state(), self.s, "j"), cols, "24bit")
                credit = next(y for y, r in enumerate(cells) if any(c == "✦" for c, _ in r))
                self.assertEqual(credit, ys[-1] + 1)
                self.assertEqual(cells[credit][1][0], " ")
                self.assertFalse(any(s.endswith(bg) for _, s in cells[credit]))

    def test_AGENTS_627_S5_width_does_not_change(self):
        for name, i, st, _ in self.selections():
            for cols in (54, 94, 118):
                for mode in ("24bit", "256", "none"):
                    with self.subTest(view=name, row=i, cols=cols, mode=mode):
                        lines = [re.sub(r"\x1b\[[\d;]*m", "", ui.ansi(l, mode))
                                 for l in ui.frame(st, self.s, cols, 30)]
                        self.assertFrame(lines, cols)

    def test_AGENTS_627_S6_no_color(self):
        mode = ui.colour_mode({"NO_COLOR": "1", "COLORTERM": "truecolor"})
        for cols in (54, 94, 118):
            with self.subTest(cols=cols):
                cells, ys = self.drawn(ui.new_state(), cols, mode)
                self.assertEqual([cells[y][1][0] for y in ys], ["▸", "│"])
                for y in ys:  # reset and bold only
                    self.assertLessEqual({s for _, s in cells[y]}, {"0", "0;1"})
                self.assertIn("0;1;7", {s for _, s in cells[-1]})  # the breadcrumb stays reversed

    def test_AGENTS_600_colours(self):
        self.assertEqual(ui.colour_mode({"NO_COLOR": "1", "COLORTERM": "truecolor"}), "none")
        self.assertEqual(ui.colour_mode({"COLORTERM": "24bit"}), "24bit")
        self.assertEqual(ui.colour_mode({}), "256")
        self.assertEqual(ui.sgr("white bold @sel", "24bit"),
                         "\x1b[0;1;38;2;255;255;255;48;2;22;29;43m")
        self.assertEqual(ui.sgr("coral", "256"), "\x1b[0;38;5;173;48;5;233m")
        self.assertNotRegex(ui.sgr("white @sel", "none"), r"[34]8;")

    def test_AGENTS_600_parse_keys(self):
        self.assertEqual(ui.parse_keys(b"j\x1b[A\x1bOB\r\t\x7f\x03"),
                         (["j", "up", "down", "enter", "tab", "backspace", "ctrl-c"], b""))
        self.assertEqual(ui.parse_keys(b"\x1b"), ([], b"\x1b"))
        self.assertEqual(ui.parse_keys(b"\x1b", True), (["esc"], b""))
        self.assertEqual(ui.parse_keys(b"\x1b[3~x"), (["x"], b""))  # unknown keys are dropped
        self.assertEqual(ui.parse_keys("測".encode()[:2]), ([], "測".encode()[:2]))
        self.assertEqual(ui.parse_keys("測".encode()), (["測"], b""))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.snap = os.path.join(self.d, "snap.json")
        with open(self.snap, "w") as f:
            json.dump(sample(), f)

    def main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            watchdog.main(["--db", os.path.join(self.d, "t.db"), *argv])
        return out.getvalue()

    def test_AGENTS_600_top_once(self):
        for view in ("usage", "models", "tickets", "help"):
            for w, h in ((54, 30), (94, 14), (160, 45)):
                out = self.main("top", "--once", "--snapshot", self.snap, "--view", view,
                                "--width", str(w), "--height", str(h), "--period", "today")
                lines = out.rstrip("\n").split("\n")
                self.assertLessEqual(len(lines), h)
                self.assertTrue(all(ui.width(l) <= w for l in lines))
                self.assertNotIn("\x1b", out)
                self.assertIn("╭── " + view, out)
                self.assertIn("today", out)
        self.assertNotIn("mata ()", out)
        self.assertNotIn(" 3p ", self.main("top", "--once", "--snapshot", self.snap))
        self.assertIn(" 3p ", self.main("top", "--once", "--snapshot", self.snap, "--show-3p"))

    # Output of the version before AGENTS-600 for the same database and time.
    GOLDEN = json.loads(r"""{"generated_at": "2026-12-11T22:40:00+08:00", "timezone": "Asia/Taipei", "generated_at_display":
"2026-12-11\u002022:40:00\u0020+08:00", "agents": [{"agent": "cc", "display": {"name":
"[Claude-Code]\u0020Anthropic", "short": "Claude-Code", "tag": "[Claude-Code]\u0020Anthropic"}, "windows":
[], "quota_updated_at": null}, {"agent": "cx", "display": {"name": "[Codex]\u0020OpenAI", "short":
"Codex", "tag": "[Codex]\u0020OpenAI"}, "windows": [{"window_minutes": 10080, "label": "week",
"bucket": null, "used_percent": 20.0, "expired": false, "resets_at": "2026-12-12\u002022:40",
"resets_at_epoch": 1797086400, "resets_in_minutes": 1440, "snapshot_at": "2026-12-11\u002022:39",
"est_full_usd": 50.0, "history": [[1796999600, 10.0], [1796999970, 20.0]]}], "quota_updated_at":
"2026-12-11\u002022:39"}, {"agent": "gm", "display": {"name": "[Antigravity]\u0020Google", "short":
"Antigravity", "tag": "[Antigravity]\u0020Google"}, "windows": [], "quota_updated_at": null}],
"models_7d": [{"agent": "cx", "model": "gpt-test", "tokens": 3000000, "output": 0, "usd": 15.0,
"unknown_tokens": 0, "provider": "openai"}, {"agent": "gm", "model": "gpt-test", "tokens": 200000,
"output": 0, "usd": 1.0, "unknown_tokens": 0, "provider": "google"}, {"agent": "cc", "model":
"no-price", "tokens": 500, "output": 0, "usd": null, "unknown_tokens": 500, "provider":
"anthropic"}], "usd_7d": 16.0, "models_today": [{"agent": "cx", "model": "gpt-test", "tokens":
1000000, "output": 0, "usd": 5.0, "unknown_tokens": 0, "provider": "openai"}, {"agent": "gm",
"model": "gpt-test", "tokens": 200000, "output": 0, "usd": 1.0, "unknown_tokens": 0, "provider":
"google"}, {"agent": "cc", "model": "no-price", "tokens": 500, "output": 0, "usd": null,
"unknown_tokens": 500, "provider": "anthropic"}], "usd_today": 6.0, "tickets": [{"ticket": "T-1",
"agent": "cc", "provider": "anthropic", "model": "no-price", "effort": "high", "tokens": 500,
"output": 0, "usd": null, "unknown_tokens": 500, "week_pct": null}, {"ticket": "T-1", "agent":
"cx", "provider": "openai", "model": "gpt-test", "effort": "low", "tokens": 2000000, "output": 0,
"usd": 10.0, "unknown_tokens": 0, "week_pct": 20.0}, {"ticket": "T-1", "agent": "cx", "provider":
"openai", "model": "gpt-test", "effort": "medium", "tokens": 2000000, "output": 0, "usd": 10.0,
"unknown_tokens": 0, "week_pct": 20.0}], "ticket_totals": [{"ticket": "T-1", "tokens": 4000500,
"usd": 20.0, "week_pct": 40.0}], "ticket_totals_7d": [{"ticket": "T-1", "tokens": 3000500, "usd":
15.0, "week_pct": 30.0}], "sessions_7d_unassigned": [{"agent": "gm", "session_id": "sess-4",
"title": "secret\u0020sess-4", "usd": 1.0, "tokens": 200000}], "usd_by_agent_7d": {"cc": 0.0, "cx":
15.0, "gm": 1.0, "other": 0.0}, "unassigned_usd_7d": 1.0}""")

    def test_AGENTS_600_S10_snapshot_only_adds_runs(self):
        conn = watchdog.connect(os.path.join(self.d, "s10.db"))
        self.addCleanup(conn.close)
        fill_db(conn)
        snap = json.loads(json.dumps(watchdog.snapshot(conn, PRICING, NOW)))
        runs = snap.pop("runs")
        self.assertEqual(snap, self.GOLDEN)
        self.assertEqual([(r["ticket"], r["agent"], r["provider"], r["model"], r["effort"],
                           r["last_at"], r["tokens_7d"], r["usd_7d"], r["tokens_today"],
                           r["usd_today"]) for r in runs], [
            ("T-1", "cx", "openai", "gpt-test", "low", NOW - 60, 3000000, 15.0, 1000000, 5.0),
            ("T-1", "cc", "anthropic", "no-price", "high", NOW - 100, 500, None, 500, None)])
        for private in ("secret", "/w", "sess-"):
            self.assertNotIn(private, json.dumps(runs))


class Unpriced(unittest.TestCase):
    """AGENTS-601: usage without a price is marked, never silently left out of the total."""
    NOTE = "tokens have no price, not in total"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conn = watchdog.connect(os.path.join(tmp.name, "t.db"))
        self.addCleanup(self.conn.close)
        self.pricing = watchdog.load_pricing(os.path.join(HERE, "pricing.json"))

    def use(self, name, ts, n):
        self.conn.execute("INSERT INTO usage(event_key, agent, session_id, model, ts, input, total)"
                          " VALUES(?,'cc','s',?,?,?,?)", ("%s%d" % (name, ts), name, ts, n, n))

    def quota(self, ts, pct):
        self.conn.execute("INSERT INTO quota VALUES('cc',?,10080,?,?,'x',NULL)",
                          (ts, NOW + 86400, pct))

    def snap(self):
        return watchdog.snapshot(self.conn, self.pricing, NOW)

    def screen(self, snap, period="7d", cols=94, rows=30, view="models"):
        return text(ui.new_state(view, period), snap, cols, rows)

    def test_AGENTS_601_S1_opus_5_6_is_priced(self):
        self.use("claude-opus-5-6", NOW - 60, 10**6)
        self.use("claude-sonnet-5-5", NOW - 60, 10**6)
        snap = self.snap()
        lines = self.screen(snap)
        self.assertIn("$4.00", next(l for l in lines if "claude-opus-5-6" in l))
        self.assertEqual(snap["usd_7d"], 6.0)
        self.assertIn("$6.00 ", lines[1])
        self.assertNotIn("$6.00+", lines[1])
        self.assertNotIn(self.NOTE, "".join(lines))

    def test_AGENTS_601_S2_unpriced_usage_is_marked(self):
        self.use("claude-sonnet-5-5", NOW - 60, 10**6)
        self.use("no-price", NOW - 3 * 86400, 1200000)  # in 7d, not today
        snap = self.snap()
        for cols in (54, 94, 118):
            with self.subTest(cols=cols):
                week, today = self.screen(snap, "7d", cols), self.screen(snap, "today", cols)
                self.assertIn("$2.00+ ", "".join(week[:2]))
                self.assertEqual(sum("+ 1.2M " + self.NOTE in l for l in week), 1)
                self.assertIn("$2.00 ", "".join(today[:2]))
                self.assertNotIn("$2.00+", "".join(today))
                self.assertNotIn(self.NOTE, "".join(today))
                self.assertTrue(all(ui.width(l) == cols for l in week + today))
                self.assertNotIn(self.NOTE, "".join(self.screen(snap, "7d", cols, view="usage")))
        self.use("no-price", NOW - 60, 500)
        today = self.screen(self.snap(), "today")
        self.assertIn("$2.00+ ", today[1])
        self.assertIn("+ 500 " + self.NOTE, "".join(today))

    def test_AGENTS_601_S2_short_screen_keeps_selection_and_note(self):
        for i in range(8):
            self.use("no-price-%d" % i, NOW - 60, 1000 - i)
        snap, st = self.snap(), ui.new_state("models")
        for i in range(8):
            lines = text(st, snap, 54, 12)
            sel = [l for l in ui.frame(st, snap, 54, 12) if any("@sel" in s for _, s in l)]
            self.assertEqual(len(lines), 12)
            self.assertIn("no-price-%d" % i, "".join(t for t, _ in sel[0]))
            self.assertEqual(sum("no-price-" in l for l in lines), 3)
            self.assertIn(self.NOTE, lines[-3])
            st = press(st, snap, "j")

    def test_AGENTS_601_S3_estimate_needs_a_price(self):
        self.quota(NOW - 400, 10.0)
        self.quota(NOW - 30, 20.0)
        self.use("no-price", NOW - 60, 10**6)
        points = [(NOW - 400, 10.0), (NOW - 30, 20.0)]
        self.assertIsNone(watchdog.estimate_full(self.conn, self.pricing, "cc", points))
        self.assertIsNone(watchdog.week_estimates(self.conn, self.pricing, "cc")[0][2])
        snap = self.snap()
        self.assertIsNone(snap["agents"][0]["windows"][0]["est_full_usd"])
        row = next(l for l in self.screen(snap, view="usage") if "Claude-Code" in l)
        self.assertEqual(row.strip("│").split()[-1], "-")
        self.assertNotIn("$0.00", row)
        day = watchdog.datetime.fromtimestamp
        with contextlib.redirect_stdout(io.StringIO()) as out:
            watchdog.report(self.conn, self.pricing, day(NOW - 86400), day(NOW + 86400))
        self.assertIn("(b) Capacity estimate", out.getvalue())
        self.use("claude-sonnet-5-5", NOW - 60, 10**6)  # partly priced: as before
        self.assertEqual(watchdog.estimate_full(self.conn, self.pricing, "cc", points), 20.0)


PRICING = {"gpt-test": {"input": 5, "cache_read": 0, "output": 0}}


def fill_db(conn):
    """Two runs on T-1, one old run outside 7 days, one session without a ticket."""
    rows = [("a", "cx", "sess-1", "gpt-test", NOW - 3 * 86400, 2000000, "openai", "medium"),
            ("b", "cx", "sess-1", "gpt-test", NOW - 60, 1000000, "openai", "low"),
            ("c", "cc", "sess-2", "no-price", NOW - 100, 500, None, None),
            ("d", "cx", "sess-3", "gpt-test", NOW - 9 * 86400, 1000000, "openai", "low"),
            ("e", "gm", "sess-4", "gpt-test", NOW - 50, 200000, "google", "low")]
    for key, agent, sid, name, ts, n, prov, eff in rows:
        cwd = "/other" if agent == "gm" else "/w"
        conn.execute("INSERT INTO usage(event_key, agent, session_id, model, ts, cwd, input, output,"
                     " total, provider, effort) VALUES(?,?,?,?,?,?,?,0,?,?,?)",
                     (key, agent, sid, name, ts, cwd, n, n, prov, eff))
        conn.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,?)", (agent, sid, cwd, ts))
        conn.execute("INSERT OR REPLACE INTO titles VALUES(?,?,?,1)", (agent, sid, "secret " + sid))
    for agent, eff in (("cx", None), ("cc", "high")):
        conn.execute("INSERT INTO dispatch(ticket, agent, model, label, cwd, started_at, effort)"
                     " VALUES('T-1',?,'m','l','/w',?,?)", (agent, NOW - 20 * 86400, eff))
    conn.executemany("INSERT INTO quota VALUES(?,?,?,?,?,?,?)", [
        ("cx", NOW - 400, 10080, NOW + 86400, 10.0, "x", None),
        ("cx", NOW - 30, 10080, NOW + 86400, 20.0, "x", None)])
    conn.commit()


class Screen:
    """Small terminal emulator for the sequences the UI uses. Raises on anything else."""

    def __init__(self, cols, rows):
        self.cols, self.rows, self.alt, self.cursor = cols, rows, False, True
        self.pending, self.decoder = "", codecs.getincrementaldecoder("utf-8")()
        self.x = self.y = 0
        self.clear()

    def clear(self):
        self.cells = [[(" ", "")] * self.cols for _ in range(self.rows)]
        self.style = ""

    def feed(self, data):
        s = self.pending + self.decoder.decode(data)
        self.pending = ""
        while s:
            if s[0] == "\x1b":
                m = re.match(r"\x1b\[(\??)([\d;]*)([A-Za-z])", s)
                if not m:
                    self.pending = s
                    return
                self.control(*m.groups())
                s = s[m.end():]
                continue
            w = ui.char_width(s[0])
            if w and self.x + w > self.cols:
                raise AssertionError("text past the last column in row %d" % self.y)
            if w:
                self.cells[self.y][self.x] = (s[0], self.style)
                if w == 2:
                    self.cells[self.y][self.x + 1] = ("", self.style)
            self.x += w
            s = s[1:]

    def control(self, private, args, end):
        if private:
            on = end == "h"
            if args == "1049":
                self.alt = on
            elif args == "25":
                self.cursor = on
            elif args != "7":
                raise AssertionError(args)
        elif end == "m":
            self.style = args
        elif end == "H":
            self.y, self.x = (int(n) - 1 for n in args.split(";"))
        elif end == "J":
            self.clear()
        else:
            raise AssertionError((args, end))

    def lines(self):
        return ["".join(c for c, _ in r) for r in self.cells]


# Session leader that outlives the program: macOS revokes the terminal when the leader exits.
LEADER = """
import os, signal, subprocess, sys
signal.signal(signal.SIGINT, lambda *a: None)
info, hold = int(sys.argv[1]), int(sys.argv[2])
p = subprocess.Popen([sys.executable] + sys.argv[3:])
os.write(info, b"%d\\n" % p.pid)
while True:
    try:
        code = p.wait()
        break
    except InterruptedError:
        pass
os.write(info, b"%d\\n" % code)
os.read(hold, 1)
"""


class Pty:
    """The real program in a pseudo-terminal."""

    def __init__(self, cols, rows, argv, env=None):
        self.master, self.slave = pty.openpty()
        self.screen = Screen(cols, rows)
        self.size(cols, rows)
        self.before = termios.tcgetattr(self.slave)
        self.start = time.monotonic()
        clean = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "COLORTERM")}
        self.info, info = os.pipe()
        hold, self.hold = os.pipe()
        self.p = subprocess.Popen([sys.executable, "-c", LEADER, str(info), str(hold)] + argv,
                                  pass_fds=(info, hold), stdin=self.slave, stdout=self.slave,
                                  stderr=subprocess.PIPE, cwd=HERE, start_new_session=True,
                                  preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
                                  env=dict(clean, COLORTERM="truecolor", **(env or {})))
        os.close(info)
        os.close(hold)
        self.pid = int(os.read(self.info, 64))

    def size(self, cols, rows):
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def resize(self, cols, rows):
        self.pump(0.1)
        self.screen.cols, self.screen.rows = cols, rows
        self.screen.clear()
        self.size(cols, rows)

    def pump(self, seconds):
        """Read output for the given time; return the number of bytes."""
        n, end = 0, time.monotonic() + seconds
        while select.select([self.master], [], [], max(0, end - time.monotonic()))[0]:
            data = os.read(self.master, 65536)
            self.screen.feed(data)
            if not data:
                break
            n += len(data)
        return n

    def wait(self, want, timeout=10):
        """Read until the screen contains the text; return the seconds since the start."""
        end = time.monotonic() + timeout
        while want not in "\n".join(self.screen.lines()):
            if time.monotonic() > end:
                raise AssertionError("no %r on:\n%s" % (want, "\n".join(self.screen.lines())))
            self.pump(0.02)
        return time.monotonic() - self.start

    def send(self, data):
        os.write(self.master, data)

    def finish(self, timeout=10):
        """(exit code, stderr) after the program ends; the terminal itself stays open."""
        end, code = time.monotonic() + timeout, None
        while code is None and time.monotonic() < end:
            self.pump(0.02)
            if select.select([self.info], [], [], 0)[0]:
                code = int(os.read(self.info, 64))
        self.pump(0.05)
        err = os.read(self.p.stderr.fileno(), 65536) if select.select(
            [self.p.stderr], [], [], 0)[0] else b""
        self.after = termios.tcgetattr(self.slave)
        return code, err.decode()

    def close(self):
        if not select.select([self.info], [], [], 0)[0] and not hasattr(self, "after"):
            os.kill(self.pid, signal.SIGKILL)
        os.close(self.hold)
        self.p.wait()
        self.p.stderr.close()
        for fd in (self.info, self.master, self.slave):
            os.close(fd)


class RealTerminal(Cli):
    # Inherit setUp only.
    test_AGENTS_600_top_once = test_AGENTS_600_S10_snapshot_only_adds_runs = None

    def open(self, cols=94, rows=30, code=None, env=None):
        argv = ["-c", code] if code else ["watchdog.py", "--db", os.path.join(self.d, "t.db"),
                                          "top", "--snapshot", self.snap]
        t = Pty(cols, rows, argv, env)
        self.addCleanup(t.close)
        return t

    def assertRestored(self, t):
        self.assertFalse(t.screen.alt)
        self.assertTrue(t.screen.cursor)
        self.assertEqual(t.after, t.before)

    def test_AGENTS_600_pty_session(self):
        for cols, rows in ((54, 30), (94, 30), (118, 40)):
            with self.subTest(cols=cols):
                t = self.open(cols, rows)
                t.wait("Claude-Code")
                self.assertTrue(t.screen.alt)
                self.assertFalse(t.screen.cursor)
                for keys, want in ((b"3", "tickets(3/3)"), (b"\x1b[B\r", "models(1)[DEMO-2"),
                                   (b"\r", "runs(1)[DEMO-2"), (b"\x1b", "models(1)[DEMO-2"),
                                   (b"\x1b", "tickets(3/3)"), (b":m\r", "models(5)[7d]"),
                                   (b"?", "help["), (b"\x1b", "models(5)[7d]"),
                                   (b":u\t\r", "usage(3)["), (b"d", "describe(Claude-Code)")):
                    t.send(keys)
                    t.wait("╭── " + want)
                    for i, l in enumerate(t.screen.lines()):
                        self.assertLessEqual(ui.width(l), cols)
                        if i > 4 and l.startswith("│"):
                            self.assertEqual(l.rstrip()[-1], "│")
                t.resize(60, 20)
                t.wait("● mata")
                self.assertEqual(ui.width(t.screen.lines()[4]), 60)
                t.send(b"q")
                self.assertEqual(t.finish(), (0, ""))
                self.assertRestored(t)

    def test_AGENTS_600_S1_no_subcommand(self):
        # `mata` without a command, on an empty home so no real state is read.
        t = self.open(code="import sys, watchdog; watchdog.load_snapshot = lambda *a: "
                      "__import__('json').load(open(%r)); sys.exit(watchdog.main([]))" % self.snap,
                      env={"HOME": self.d})
        t.wait("╭── usage(")
        t.wait("<1-3>")
        self.assertEqual(t.screen.lines()[-1].split("press")[0].strip(), "usage")
        t.send(b"q")
        self.assertEqual(t.finish(), (0, ""))

    def test_AGENTS_600_S7_restores_terminal(self):
        for how in (b"\x03", signal.SIGTERM, signal.SIGHUP):
            with self.subTest(how=how):
                t = self.open()
                t.wait("Claude-Code")
                self.assertNotEqual(termios.tcgetattr(t.slave), t.before)
                if isinstance(how, bytes):
                    t.send(how)
                else:
                    os.kill(t.pid, how)
                self.assertEqual(t.finish(), (0 if isinstance(how, bytes) else 128 + how, ""))
                self.assertRestored(t)
        t = self.open(code="import mata_tui as m\n"
                      "def bad(*a): raise RuntimeError('boom')\n"
                      "m.on_key = bad\nm.run(lambda: None, m.new_state())")
        t.wait("usage")
        t.send(b"x")
        code, err = t.finish()
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: boom", err)
        self.assertRestored(t)

    def test_AGENTS_600_background_load(self):
        slow = ("import json, time, mata_tui as m\nn = [0]\n"
                "def load():\n n[0] += 1\n time.sleep(1.5)\n"
                " if n[0] == 2: raise ValueError('bad data')\n return json.load(open(%r))\n"
                "m.run(load, m.new_state())" % self.snap)
        t = self.open(code=slow)
        self.assertLess(t.wait("loading"), 1.4)  # drawn before the load ends
        t.send(b"3")
        self.assertLess(t.wait("╭── tickets(0/0)"), 1.5)  # keys work during the load
        t.wait("DEMO-1")
        t.send(b"r")
        t.wait("refreshing")
        t.wait("load failed: ValueError: bad data")
        t.wait("DEMO-1")  # old data stays
        t.send(b"j")
        t.pump(0.3)
        self.assertNotIn("load failed", "".join(t.screen.lines()))
        self.assertEqual(t.pump(0.7), 0)  # idle: nothing is written
        t.send(b"q")
        self.assertEqual(t.finish(), (0, ""))

    def test_AGENTS_600_needs_a_terminal(self):
        r = subprocess.run([sys.executable, "watchdog.py", "top", "--snapshot", self.snap], cwd=HERE,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("--once", r.stderr)


if __name__ == "__main__":
    unittest.main()
