"""mata terminal UI (K9s style). Standard library only; spec: specs/AGENTS-600-tui-k9s.md.

Pure part: new_state(), on_key(state, key, snap) -> (state, action) and
frame(state, snap, cols, rows) -> lines. A line is a list of (text, style) segments; a style is
"<colour> [bold] [@<background>]" with names from COLOURS. A name from MARKS in the style makes
ansi() draw the selection marker in place of the blank first cell of a selected row.
Terminal part: ansi(), parse_keys(), Loader and run().
"""
import copy
import functools
import os
import select
import signal
import socket
import sys
import termios
import threading
import time
import tty
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

MIN_COLS, MIN_ROWS = 40, 12
COLOURS = {  # name: (24-bit RGB, 256-colour fallback)
    "bg": ((11, 14, 20), 233), "fg": ((217, 224, 238), 253), "white": ((255, 255, 255), 231),
    "dim": ((108, 118, 141), 243), "muted": ((67, 76, 94), 239),
    "border": ((86, 182, 194), 73), "cyan": ((86, 182, 194), 73),
    "coral": ((229, 122, 85), 173), "amber": ((234, 177, 84), 215),
    "teal": ((56, 201, 168), 43), "blue": ((97, 175, 239), 75),
    "violet": ((198, 120, 221), 176), "green": ((152, 195, 121), 114),
    "sel": ((22, 29, 43), 234), "crumb": ((27, 58, 75), 23), "crumbfg": ((126, 227, 242), 123),
    "prompt": ((18, 24, 38), 234)}
MARKS = {"mark1": ("▌", "▸"), "mark2": ("▌", "│")}  # first / next line: (colour, NO_COLOR)
# agent key: (AGENT, VENDOR, header label, colour of the agent and its 5h bar, 7d bar colour)
AGENTS = {"cc": ("Claude-Code", "Anthropic", "claude", "coral", "amber"),
          "cx": ("Codex", "OpenAI", "codex", "teal", "teal"),
          "gm": ("Antigravity", "Google", "gemini", "blue", "blue")}
COMMANDS = ("usage", "models", "tickets", "help", "today", "7d")
ALIASES = {"1d": "today", "?": "help", "q": "usage", "quota": "usage", "quotas": "usage"}
SORTS = ("cost", "tokens", "name")
HELP_COMMANDS = ((":u :usage", "quota windows by provider"),
                 (":m :models", "tokens and cost by model"),
                 (":t :tickets", "tickets › models › runs"),
                 (":h :help", "this page"),
                 (":7d", "period: last 7 days"),
                 (":today :1d", "period: today"),
                 (":q :quota", "same as :usage"),
                 ("Tab / →", "complete the command"))
HELP_KEYS = (("j k ↓ ↑", "move the selection"),
             ("Enter", "drill down / describe"),
             ("Esc", "close prompt, filter, view"),
             ("1 2 3", "usage / models / tickets"),
             (":  /", "command / filter"),
             ("d", "describe the selected row"),
             ("s", "sort: cost, tokens, name"),
             ("t", "switch 7d / today"),
             ("r", "refresh now"),
             ("?", "open / close help"),
             ("q  Ctrl+C", "quit"))


# ---------------------------------------------------------------- text width

def char_width(c):
    if unicodedata.category(c) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1


def width(s):
    return len(s) if s.isascii() else sum(map(char_width, s))


def clean(s):
    """Data from outside: control characters must never reach the terminal."""
    return "".join("?" if unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") else c
                   for c in str(s))


def trunc(s, w):
    if width(s) <= w:
        return s
    if w <= 1:
        return "…"[:max(0, w)]
    out, n = "", 0
    for c in s:
        n += char_width(c)
        if n > w - 1:
            break
        out += c
    return out + "…"


def fit(s, w, right=False):
    s = trunc(clean(s), w)
    gap = " " * (w - width(s))
    return gap + s if right else s + gap


def line_width(line):
    return sum(width(t) for t, _ in line)


def fit_line(line, w, style="fg"):
    """Cut or pad a line to exactly w cells."""
    out, left = [], w
    for t, s in line:
        if width(t) > left:
            t = trunc(t, left)
        if t:
            out.append((t, s))
            left -= width(t)
    return out + ([(" " * left, style)] if left else [])


# ---------------------------------------------------------------- cell text

def usd_text(u, w=99):
    if u is None:
        return "-"
    s = "$%.2f" % u
    return s if len(s) <= w else "$%.0f" % u


def token_text(n, w=99):
    n = n or 0
    s = "%.1fk" % (n / 1000) if n >= 1000 else "%d" % n
    return s if len(s) <= w else "%.1fM" % (n / 1e6)


def reset_text(w):
    m = w.get("resets_in_minutes")
    if m is None or w.get("expired"):
        return "-"
    return "%dd %dh" % (m // 1440, m % 1440 // 60) if m >= 1440 else "%dh %02dm" % (m // 60, m % 60)


def usd_style(u, style="white"):
    return "muted" if not u else style


def term_bar(pct, w, colour):
    exact = max(0.0, min(100.0, pct or 0)) / 100.0 * w
    full = int(exact)
    filled = "█" * full
    frac = round((exact - full) * 8)
    if frac and full < w:
        filled += " ▏▎▍▌▋▊▉█"[frac]
    return [(filled, colour), ("░" * (w - len(filled)), "muted")]


def agent_name(agent):
    return AGENTS[agent][0] if agent in AGENTS else agent


def agent_colour(agent, provider=None):
    if provider == "strata":
        return "violet"
    return AGENTS[agent][3] if agent in AGENTS else "fg"


def model_colour(model, provider=None):
    if provider == "strata":
        return "violet"
    for prefix, c in (("claude-sonnet", "amber"), ("claude", "coral"), ("gpt", "teal"),
                      ("gemini", "blue")):
        if (model or "").startswith(prefix):
            return c
    return "fg"


# ---------------------------------------------------------------- state

def new_state(view="usage", period="7d"):
    """Each stack entry keeps its own selection and filter, so Esc returns to the same row."""
    return {"stack": [new_view(view)], "period": period, "sort": "cost", "prompt": None,
            "text": "", "status": "", "refreshing": False, "size": (80, 24)}


def new_view(view, **kw):
    return dict({"view": view, "idx": 0, "key": None, "filter": ""}, **kw)


def match_command(raw):
    c = raw.strip().lower()
    if not c:
        return None
    return ALIASES.get(c) or next((x for x in COMMANDS if x.startswith(c)), None)


# ---------------------------------------------------------------- data for the views

def fuzzy(query, field):
    """Case-insensitive subsequence match inside one field."""
    it = iter(str(field).lower())
    return all(c in it for c in query.lower())


def quota_window(windows, minutes, third_party=False):
    for w in windows:
        bucket = w.get("bucket") or ""
        if w.get("window_minutes") == minutes and (
                bucket.startswith("3p-") if third_party
                else not bucket or bucket.startswith("gemini")):
            return w
    return None


def usage_items(snap):
    order = {a: i for i, a in enumerate(AGENTS)}
    out = []
    for ag in sorted(snap.get("agents", []), key=lambda x: order.get(x["agent"], 9)):
        a = ag["agent"]
        name, vendor, label = AGENTS.get(a, (a, "", a))[:3]
        for third in (False, True):
            ws = [(lab, quota_window(ag["windows"], m, third))
                  for lab, m in (("5h", 300), ("7d", 10080))]
            ws = [(lab, w) for lab, w in ws if w]
            if not ws:
                continue
            rc = None if third else ag.get("reset_credits")
            credit = None
            if rc and (rc.get("available_count") or 0) > 0:
                credit = "%d available" % rc["available_count"]
                if rc.get("expires_at") and rc["expires_at"] != "-":
                    credit += " (expires %s)" % rc["expires_at"]
            out.append({"key": (a, third), "agent": a, "title": name, "credit": credit,
                        "vendor": "3p" if third else vendor, "windows": ws,
                        "as_of": ag.get("quota_updated_at") or max(
                            (w.get("snapshot_at") or "-" for _, w in ws)),
                        "fields": (name, "3p" if third else vendor, label)})
    return out


def period_models(snap, period):
    return snap.get("models_7d" if period == "7d" else "models_today", [])


def unpriced_tokens(snap, period):
    """Tokens of the period that have no price, so the total leaves them out."""
    return sum(r.get("unknown_tokens") or 0 for r in period_models(snap, period)) if snap else 0


def model_items(snap, period, agent=None):
    rows = period_models(snap, period)
    total = sum(r["usd"] or 0 for r in rows)
    return [{"key": (r["agent"], r["model"]), "agent": r["agent"], "title": r["model"],
             "model": r["model"], "provider": r.get("provider") or "unknown",
             "tokens": r["tokens"], "usd": r["usd"],
             "share": None if r["usd"] is None or not total else r["usd"] * 100.0 / total,
             "fields": (agent_name(r["agent"]), r.get("provider") or "", r["model"])}
            for r in rows if agent in (None, r["agent"])]


def group_key(r):
    return r["agent"], r["provider"], r["model"], r["effort"]


def run_items(snap, period, ticket=None, group=None):
    """Highest cost first, whatever the sort order of the view."""
    p = "7d" if period == "7d" else "today"
    out = [{"key": r["id"], "agent": r["agent"], "title": r["model"], "model": r["model"],
            "provider": r["provider"], "effort": r["effort"], "ticket": r["ticket"],
            "last_at": r["last_at"], "tokens": r["tokens_" + p], "usd": r["usd_" + p],
            "fields": (agent_name(r["agent"]), r["provider"], r["model"], r["ticket"])}
           for r in snap.get("runs", [])
           if ticket in (None, r["ticket"]) and group in (None, group_key(r))
           and (p == "7d" or r["tokens_today"])]
    return sorted(out, key=by_cost)


def by_cost(x):
    return -1 * (-1 if x["usd"] is None else x["usd"]), -x["tokens"]


def known_sum(values):
    values = [v for v in values if v is not None]
    return sum(values) if values else None


def group_items(snap, period, ticket):
    """Runs of one ticket, one item per (agent, provider, model, effort)."""
    groups = {}
    for r in run_items(snap, period, ticket):
        groups.setdefault(group_key(r), []).append(r)
    return [{"key": k, "agent": k[0], "provider": k[1], "title": k[2], "model": k[2],
             "effort": k[3], "runs": len(rs), "last_at": max(r["last_at"] for r in rs),
             "tokens": sum(r["tokens"] for r in rs), "usd": known_sum(r["usd"] for r in rs),
             "fields": (agent_name(k[0]), k[1], k[2], k[3])}
            for k, rs in groups.items()]


def ticket_items(snap, period):
    groups = {}
    for r in run_items(snap, period):
        groups.setdefault(r["ticket"], []).append(r)
    return [{"key": t, "title": t, "runs": len(rs), "top": rs[0],
             "providers": ",".join(dict.fromkeys(r["provider"] for r in rs)),
             "models": ",".join(dict.fromkeys(r["model"] for r in rs)),
             "tokens": sum(r["tokens"] for r in rs), "usd": known_sum(r["usd"] for r in rs),
             "fields": tuple(dict.fromkeys(f for r in rs for f in r["fields"]))}
            for t, rs in groups.items()]


def all_items(state, snap, v):
    if snap is None:
        return []
    if v["view"] == "usage":
        return usage_items(snap)
    if v["view"] == "models":
        out = model_items(snap, state["period"], v.get("agent"))
    elif v["view"] == "tickets":
        out = ticket_items(snap, state["period"])
    elif v["view"] == "ticket-detail":
        out = group_items(snap, state["period"], v["ticket"])
    elif v["view"] == "ticket-runs":
        out = run_items(snap, state["period"], v["ticket"], v["group"])
    else:
        return []
    return sorted(out, key={"cost": by_cost, "tokens": lambda x: -x["tokens"],
                            "name": lambda x: x["title"]}[state["sort"]])


def view_items(state, snap, v):
    return [x for x in all_items(state, snap, v)
            if not v["filter"] or any(fuzzy(v["filter"], f) for f in x["fields"])]


def selected(v, items):
    """Index of the selected item: follow its key when rows move, else stay near the index."""
    return next((i for i, x in enumerate(items) if x["key"] == v["key"]),
                max(0, min(v["idx"], len(items) - 1)))


# ---------------------------------------------------------------- keys

def on_key(state, key, snap):
    """(new state, action); action is None, "quit" or "refresh". Does not change its input."""
    st = copy.deepcopy(state)
    st["status"] = ""
    if key == "ctrl-c":
        return st, "quit"
    if st["prompt"]:
        prompt_key(st, key)
        return st, None
    v = st["stack"][-1]
    items = view_items(st, snap, v)
    item = items[selected(v, items)] if items else None
    if key in ("j", "down", "k", "up"):
        step = 1 if key in ("j", "down") else -1
        if v["view"] in ("help", "describe"):
            cols, rows = st["size"]
            end = len(text_lines(st, snap, v, cols)) - body_room(v, rows)
            v["idx"] = max(0, min(v["idx"] + step, end))  # scroll
        elif items:
            v["idx"] = max(0, min(selected(v, items) + step, len(items) - 1))
            v["key"] = items[v["idx"]]["key"]
    elif key == "esc":
        if v["filter"]:
            v["filter"] = ""
        elif len(st["stack"]) > 1:
            st["stack"].pop()
    elif key == ":" or key == "/":
        if key == ":":
            st["prompt"], st["text"] = "command", ""
        elif v["view"] not in ("help", "describe"):
            st["prompt"], st["text"] = "filter", v["filter"]
    elif key == "?":
        if v["view"] == "help" and len(st["stack"]) > 1:
            st["stack"].pop()
        else:
            command(st, "usage" if v["view"] == "help" else "help")
    elif key in ("1", "2", "3"):
        command(st, COMMANDS[int(key) - 1])
    elif key == "s":
        st["sort"] = SORTS[(SORTS.index(st["sort"]) + 1) % len(SORTS)]
    elif key == "t":
        st["period"] = "today" if st["period"] == "7d" else "7d"
    elif key == "r":
        st["refreshing"] = True
        return st, "refresh"
    elif key == "q":
        return st, "quit"
    elif item and key in ("enter", "d"):
        v["idx"], v["key"] = selected(v, items), item["key"]
        if key == "enter" and v["view"] == "usage":
            st["stack"].append(new_view("models", agent=item["agent"]))
        elif key == "enter" and v["view"] == "tickets":
            st["stack"].append(new_view("ticket-detail", ticket=item["key"]))
        elif key == "enter" and v["view"] == "ticket-detail":
            st["stack"].append(new_view("ticket-runs", ticket=v["ticket"], group=item["key"],
                                        model=item["model"]))
        else:
            st["stack"].append(new_view("describe", title=item["title"], source=dict(v)))
    return st, None


def command(st, cmd):
    if cmd in ("7d", "today"):
        st["period"] = cmd
    elif cmd == "help":
        if st["stack"][-1]["view"] != "help":
            st["stack"].append(new_view("help"))
    else:
        st["stack"] = [new_view(cmd)]


def prompt_key(st, key):
    is_cmd, text = st["prompt"] == "command", st["text"]
    if key == "esc":
        st["prompt"], text = None, ""
    elif key == "enter":
        st["prompt"] = None
        if is_cmd and text.strip():
            cmd = match_command(text)
            if cmd:
                command(st, cmd)
            else:
                st["status"] = 'unknown cmd ":%s" — try :u :m :t :h :7d :today (Tab)' % text.strip()
        text = ""
    elif key == "backspace":
        text = text[:-1]
    elif key == "ctrl-u":
        text = ""
    elif is_cmd and key == "tab":
        c = text.strip().lower()
        text = (COMMANDS[0] if not c else COMMANDS[(COMMANDS.index(c) + 1) % len(COMMANDS)]
                if c in COMMANDS else match_command(c) or text)
    elif is_cmd and key == "right":
        text = match_command(text) or text
    elif len(key) == 1:
        text += key
    st["text"] = text
    if st["prompt"] == "filter":
        st["stack"][-1]["filter"] = text


# ---------------------------------------------------------------- frame: header, prompt, footer

def header(state, snap, cols, host):
    period = state["period"]
    total, stamp = "--", "--:--:--"
    pct = dict.fromkeys(AGENTS, "--")
    if snap is not None:
        total = usd_text(snap.get("usd_7d" if period == "7d" else "usd_today"))
        total += "+" * (unpriced_tokens(snap, period) > 0)
        stamp = snap["generated_at"][11:19]
        for ag in snap.get("agents", []):
            w = quota_window(ag["windows"], 10080)
            if w and ag["agent"] in pct:
                pct[ag["agent"]] = "%d%%" % round(w["used_percent"] or 0)
    usage = []
    for a, p in pct.items():
        usage += [("  ", "fg")] * bool(usage) + [("%s:%s" % (AGENTS[a][2], p), AGENTS[a][3])]
    left = [[("Context: ", "dim"), ("mata", "white bold"), (" (", "dim")],
            [("Window:  ", "dim"), (fit(period, 5), "amber bold"), (" ", "fg"),
             (total.ljust(7), "white bold"), (" @" + stamp, "muted")],
            [("Usage:   ", "dim")] + usage]
    # One column for all three right-hand groups; use this layout only when it fits.
    left_w = max(43, int(cols * 0.48), *(line_width(l) + 2 for l in left[1:]))
    if cols > 58 and left_w + 40 <= cols:
        left[0].append((trunc(clean(host), left_w - line_width(left[0]) - 3) + ")", "dim"))
        keys = ((("<1-3>", " views   "), ("<enter>", " drill   "), ("<esc>", " back")),
                (("<:>", "   cmd     "), ("</>", "     filter  "), ("<d>", "   desc")),
                (("<t>", "   7d/1d   "), ("<s>", "     sort    "), ("<?>", "   help")))
        return [fit_line(l, left_w) + [s for k, d in ks for s in ((k, "cyan"), (d, "dim"))]
                for l, ks in zip(left, keys)]
    keys = (("<:>", "cmd "), ("</>", "flt "), ("<↵>", "open "), ("<d>", "desc "), ("<?>", "help"))
    return [[("● ", "green"), ("mata", "white bold"), ("  ", "fg"), (period, "amber bold"),
             ("  ", "fg"), (total, "white bold"), ("  @" + stamp, "muted")],
            [("  ", "fg")] + usage,
            [s for k, d in keys for s in ((k, "cyan"), (d, "dim"))]]


def prompt_text(state, cols):
    """Typed text as shown: the tail when it is too long."""
    text = clean(state["text"])
    while width(text) > cols - 12:
        text = text[1:]
    return text


def prompt_line(state, cols):
    wide, flt = cols > 58, state["stack"][-1]["filter"]
    if state["prompt"]:
        text = prompt_text(state, cols)
        if state["prompt"] == "command":
            m = match_command(text)
            ghost = m[len(text):] if m and m.startswith(text.lower()) else ""
            left = [(" :", "cyan bold @prompt"), (text, "white @prompt"), (ghost, "dim @prompt")]
            if m:
                hint = "Tab 補全 · ↵ → :" + m if wide else "Tab/↵"
            else:
                hint = "u|m|t|h|7d|today (Tab 補全)" if wide else "u|m|t|h|7d (Tab)"
        else:
            left = [(" /", "amber bold @prompt"), (text, "white @prompt")]
            hint = "live filter · ↵/Esc" if wide else "live filter"
        gap = cols - line_width(left) - width(hint) - 1
        if gap > 0:
            left += [(" " * gap, "white @prompt"), (hint, "dim @prompt")]
        return fit_line(left, cols, "white @prompt")
    if state["status"]:
        return [(" ! " + trunc(clean(state["status"]), cols - 4), "coral")]
    if flt:
        return [(" /" + trunc(clean(flt), cols - 18), "amber"), (" (Esc to clear)", "dim")]
    return [(" refreshing…", "dim")] if state["refreshing"] else []


def crumbs(state, cols):
    names = [clean(v["ticket"] if v["view"] == "ticket-detail" else
                   v["model"] if v["view"] == "ticket-runs" else
                   "desc:" + v["title"] if v["view"] == "describe" else v["view"])
             for v in state["stack"]]
    cut = False
    while len(names) > 1 and sum(width(n) + 3 for n in names) + cut > cols:
        names, cut = names[1:], True
    names[-1] = trunc(names[-1], cols - 4)
    line = [("…", "muted")] if cut else []
    for i, n in enumerate(names):
        line += [("›", "muted")] * (i > 0)
        line.append((" %s " % n, "bg bold @border" if i == len(names) - 1 else
                     "crumbfg bold @crumb"))
    hints = [[("  ?:help  :u/m/t", "muted")]]
    if cols > 58:
        hints.insert(0, [("   press ", "muted"), ("?", "cyan"), (" help · ", "muted"),
                         (":u", "cyan"), ("/", "muted"), (":m", "cyan"), ("/", "muted"),
                         (":t", "cyan"), (" (Tab) · ", "muted"), ("/", "cyan"),
                         (" filter", "muted")])
    for h in hints:
        if line_width(line) + line_width(h) <= cols:
            return line + h
    return line


# ---------------------------------------------------------------- frame: views

def layout(standard, compact, cols):
    """Columns (header, width, align, min width): the standard set only when it fits. The
    compact set shrinks, last flexible column first, down to MIN_COLS."""
    inner = cols - 2
    if cols > 58 and sum(c[1] + 1 for c in standard) <= inner:
        return True, [list(c) for c in standard]
    out = [list(c) for c in compact]
    over = sum(c[1] + 1 for c in out) - inner
    for c in reversed(out):
        cut = max(0, min(over, c[1] - c[3]))
        c[1] -= cut
        over -= cut
    return False, out


def table_row(columns, cells):
    """1 leading space, 1 space between columns. A cell is (text, style) or a list of segments."""
    line = []
    for (_, w, align, _), cell in zip(columns, cells):
        line.append((" ", "fg"))
        line += cell if isinstance(cell, list) else [(fit(cell[0], w, align == "R"), cell[1])]
    return line


def table_head(columns, sort=None):
    active = {"cost": ("COST",), "tokens": ("TOKENS",), "name": ("MODEL", "TICKET")}.get(sort, ())
    done, cells = False, []
    for c in columns:
        hit = c[0] in active and not done
        done = done or hit
        cells.append((c[0] + "↓" * hit, "dim bold"))
    return table_row(columns, cells)


USAGE_STD = (("AGENT", 13, "L", 13), ("VENDOR", 10, "L", 10), ("WIN", 4, "L", 4),
             ("USAGE", 16, "L", 16), ("PCT", 6, "R", 6), ("RESET", 8, "R", 8),
             ("EST FULL", 9, "R", 9))
USAGE_COMPACT = (("AGENT", 11, "L", 9), ("WIN", 2, "L", 2), ("", 10, "L", 4), ("PCT", 4, "R", 4),
                 ("RESET", 7, "R", 7), ("EST", 6, "R", 6))
MODELS_STD = (("AGENT", 13, "L", 13), ("PROVIDER", 11, "L", 11), ("MODEL", 18, "L", 18),
              ("TOKENS", 10, "R", 10), ("COST", 10, "R", 10), ("SHARE", 7, "R", 7))
MODELS_COMPACT = (("MODEL", 22, "L", 15), ("TOKENS", 10, "R", 10), ("COST", 10, "R", 10))
TICKETS_STD = (("TICKET", 14, "L", 14), ("RUNS", 5, "R", 5), ("PROVIDERS", 24, "L", 24),
               ("TOP MODEL", 16, "L", 16), ("TOKENS", 9, "R", 9), ("COST", 9, "R", 9))
TICKETS_COMPACT = (("TICKET", 14, "L", 12), ("RUNS", 5, "R", 5), ("PROV", 13, "L", 8),
                   ("COST", 9, "R", 9))
GROUPS_STD = (("AGENT", 13, "L", 13), ("PROVIDER", 11, "L", 11), ("MODEL", 18, "L", 18),
              ("EFFORT", 7, "L", 7), ("RUNS", 5, "R", 5), ("LAST", 5, "L", 5),
              ("TOKENS", 9, "R", 9), ("COST", 9, "R", 9))
GROUPS_COMPACT = (("MODEL", 22, "L", 11), ("RUNS", 5, "R", 5), ("TOKENS", 9, "R", 9),
                  ("COST", 9, "R", 9))
RUNS_STD = (("TIME", 7, "L", 7), ("AGENT", 13, "L", 13), ("PROVIDER", 11, "L", 11),
            ("MODEL", 16, "L", 16), ("TOKENS", 10, "R", 10), ("COST", 9, "R", 9))
RUNS_COMPACT = (("PROVIDER", 10, "L", 10), ("MODEL", 14, "L", 8), ("TOKENS", 8, "R", 8),
                ("COST", 8, "R", 8))


def usage_view(items, cols):
    std, c = layout(USAGE_STD, USAGE_COMPACT, cols)
    if std and cols >= 110:
        c[3][1] = 24
    head = table_head(c)
    if not std:  # the 2-cell WIN column borrows its separator; the bar column has no header
        head = [(fit(" " + " ".join([fit("AGENT", c[0][1]), "WIN"]), c[0][1] + 5), "dim bold")] + \
            table_row(c[2:], [(x[0], "dim bold") for x in c[2:]])[1:]
    blocks = []
    for i, x in enumerate(items):
        first, d7 = agent_colour(x["agent"]), AGENTS.get(x["agent"], [0] * 4 + ["fg"])[4]
        lines = []
        for lab, w in x["windows"]:
            est, p = w.get("est_full_usd"), w["used_percent"] or 0
            name = "" if lines else x["title"]
            bar = term_bar(p, c[3 if std else 2][1], first if lab == "5h" else d7)
            bold = " bold" if lab == "7d" else ""
            if std:
                cells = [(name, first + " bold"), ("" if lines else x["vendor"], "dim"),
                         (lab, "dim"), bar, ("%.1f%%" % p, "white" + bold),
                         (reset_text(w), "dim"), (usd_text(est, 9), usd_style(est))]
            else:
                cells = [(name, first + " bold"), (lab, "dim"), bar,
                         ("%.0f%%" % p, "white" + bold), (reset_text(w), "dim"),
                         ("-" if est is None else "~$%.0f" % est if est else "$0", usd_style(est))]
            lines.append(table_row(c, cells))
        extra = []
        if x["credit"]:
            extra.append([(" ✦ %scredit: %s" % ("reset " * (cols > 58), clean(x["credit"])),
                           "green")])
        if i < len(items) - 1:
            extra.append([])
        blocks.append((lines, extra, first))
    return head, blocks


def models_view(items, cols, sort):
    std, c = layout(MODELS_STD, MODELS_COMPACT, cols)
    blocks = []
    for x in items:
        cells = [(x["model"], model_colour(x["model"], x["provider"])),
                 (token_text(x["tokens"], 10), "dim"),
                 (usd_text(x["usd"], 10), usd_style(x["usd"]))]
        if std:
            cells = [(agent_name(x["agent"]), agent_colour(x["agent"], x["provider"]) + " bold"),
                     (x["provider"], "dim")] + cells + [
                ("-" if x["share"] is None else "%.1f%%" % x["share"], "dim")]
        blocks.append(([table_row(c, cells)], [], model_colour(x["model"], x["provider"])))
    return table_head(c, sort), blocks


def tickets_view(items, cols, sort):
    std, c = layout(TICKETS_STD, TICKETS_COMPACT, cols)
    blocks = []
    for x in items:
        cells = [(x["title"], "white bold"), (x["runs"], "cyan"), (x["providers"], "dim")]
        if std:
            cells += [(x["top"]["model"], model_colour(x["top"]["model"], x["top"]["provider"])),
                      (token_text(x["tokens"], 9), "dim")]
        cells.append((usd_text(x["usd"], 9), usd_style(x["usd"], "amber bold")))
        blocks.append(([table_row(c, cells)], [], "cyan"))
    return table_head(c, sort), blocks


def run_time(snap, epoch):
    tz = ZoneInfo(snap.get("timezone") or "Asia/Taipei")
    d = datetime.fromtimestamp(epoch, tz)
    today = d.strftime("%Y-%m-%d") == snap["generated_at"][:10]
    return d.strftime("%H:%M" if today else "%m/%d")


def groups_view(items, cols, sort, snap):
    std, c = layout(GROUPS_STD, GROUPS_COMPACT, cols)
    blocks = []
    for x in items:
        name = (x["model"], model_colour(x["model"], x["provider"]))
        runs = (x["runs"], "cyan")
        cells = [(token_text(x["tokens"], 9), "dim"),
                 (usd_text(x["usd"], 9), usd_style(x["usd"], "amber bold"))]
        if std:
            cells = [(agent_name(x["agent"]), agent_colour(x["agent"], x["provider"]) + " bold"),
                     (x["provider"], "dim"), name, (x["effort"], "dim"), runs,
                     (run_time(snap, x["last_at"]), "dim")] + cells
        else:
            cells = [name, runs] + cells
        blocks.append(([table_row(c, cells)], [], name[1]))
    return table_head(c, sort), blocks


def runs_view(items, cols, sort, snap):
    std, c = layout(RUNS_STD, RUNS_COMPACT, cols)
    blocks = []
    for x in items:
        cells = [(x["provider"], "dim"), (x["model"], model_colour(x["model"], x["provider"])),
                 (token_text(x["tokens"], c[-2][1]), "dim"),
                 (usd_text(x["usd"], c[-1][1]), usd_style(x["usd"], "amber bold"))]
        if std:
            cells = [(run_time(snap, x["last_at"]), "dim"),
                     (agent_name(x["agent"]), agent_colour(x["agent"], x["provider"]) + " bold")
                     ] + cells
        blocks.append(([table_row(c, cells)], [], model_colour(x["model"], x["provider"])))
    return table_head(c, sort), blocks


def describe_pairs(state, snap, v):
    """[(key, value, style)] computed from the current data, so refresh and period apply."""
    src = v["source"]
    view, period = src["view"], state["period"]
    if view == "tickets":
        items = ticket_items(snap, "7d")
    else:
        items = all_items(state, snap, src)
    x = next((i for i in items if i["key"] == src["key"]), None)
    if x is None:
        return []
    if view == "usage":
        ws = {lab: "%.1f%% · reset %s · est %s" % (
            w["used_percent"] or 0, reset_text(w), usd_text(w.get("est_full_usd")))
            for lab, w in x["windows"]}
        return [("Agent", x["title"], agent_colour(x["agent"])), ("Provider", x["vendor"], "white"),
                ("As Of", x["as_of"], "white"), ("5h Usage", ws.get("5h", "-"), "white"),
                ("7d Usage", ws.get("7d", "-"), "white"),
                ("Reset Credits", x["credit"] or "-", "green" if x["credit"] else "white")]
    if view == "tickets":
        today = next((i["usd"] for i in ticket_items(snap, "today") if i["key"] == x["key"]), 0.0)
        return [("Ticket", x["title"], "white"), ("Total Runs", x["runs"], "white"),
                ("7d Cost", usd_text(x["usd"]), "amber"), ("Today Cost", usd_text(today), "amber"),
                ("Providers", x["providers"], "white"), ("Models", x["models"], "white")]
    out = [("Model", x["model"], model_colour(x["model"], x["provider"])),
           ("Agent", agent_name(x["agent"]), agent_colour(x["agent"], x["provider"])),
           ("Provider", x["provider"], "white")]
    use = [("Tokens", "%s (%s)" % (token_text(x["tokens"]), period), "white"),
           ("Cost", "%s (%s)" % (usd_text(x["usd"]), period), "amber")]
    effort = [("Effort", x["effort"], "white")] if "effort" in x else []
    if view == "ticket-detail":
        return out + effort + [("Runs", x["runs"], "white"),
                               ("Last", run_time(snap, x["last_at"]), "white")] + use
    return out + use + effort


def help_lines(cols):
    inner = cols - 2

    def entry(k, d, w):
        return [(" " + fit(k, 14), "cyan bold"), (" " + fit(d, max(0, w - 16)), "dim")]
    half = inner // 2
    if cols > 58 and half - 16 >= max(width(d) for _, d in HELP_COMMANDS + HELP_KEYS):
        out = [[(fit(" COMMANDS (: prefix + Tab 補全)", half), "amber bold"),
                (" KEYBINDINGS & NAVIGATION", "amber bold")]]
        for i in range(max(len(HELP_COMMANDS), len(HELP_KEYS))):
            l = entry(*HELP_COMMANDS[i], half) if i < len(HELP_COMMANDS) else [(" " * half, "fg")]
            out.append(l + (entry(*HELP_KEYS[i], inner - half) if i < len(HELP_KEYS) else []))
        return out + [[], [(" Tip: 輸入 :u 直接按 Enter 即可切換至 usage，或按 Tab 補全完整指令。",
                            "green")]]
    return ([[(" COMMANDS (: + Tab)", "amber bold")]] + [entry(k, d, inner) for k, d in HELP_COMMANDS]
            + [[], [(" KEYBINDINGS", "amber bold")]] + [entry(k, d, inner) for k, d in HELP_KEYS])


def view_title(state, v, count, total, cols):
    wide, period = cols > 58, state["period"]
    if v["view"] == "usage":
        return "usage(%d)[%s]" % (count, "↵ models · d describe · ? help" if wide else
                                  "↵ models · ? help")
    if v["view"] == "models":
        who = agent_name(v["agent"]) + " · " if v.get("agent") else ""
        return "models(%d)[%s%s]" % (count, who, period)
    if v["view"] == "tickets":
        return "tickets(%d/%d)[%s · ↵ drill]" % (count, total, period)
    if v["view"] == "ticket-detail":
        return "models(%d)[%s · esc back]" % (count, v["ticket"])
    if v["view"] == "ticket-runs":
        return "runs(%d)[%s · %s · esc back]" % (count, v["ticket"], v["model"])
    if v["view"] == "describe":
        return "describe(%s)" % v["title"]
    return "help[k9s commands & keybindings · esc/? close]" if wide else "help[esc/? close]"


def body_room(v, rows):
    """Body lines on a screen: header 3, prompt, borders 2, breadcrumb, table header, spacer."""
    return rows - 7 - (v["view"] not in ("help", "describe")) - (rows >= 20)


def text_lines(state, snap, v, cols):
    if v["view"] == "help":
        return help_lines(cols)
    pairs = describe_pairs(state, snap, v) if snap else []
    return [[(" " + fit(k, 14), "cyan"), (" " + trunc(clean(val), cols - 18), s)]
            for k, val, s in pairs] or [[(" no data for %s" % state["period"], "dim")]]


def body_lines(state, snap, cols, room):
    """(title, table header or None, [(line, marker style or "")]), at most room body lines."""
    v = state["stack"][-1]
    items = view_items(state, snap, v)
    title = view_title(state, v, len(items), len(all_items(state, snap, v)), cols)
    if v["view"] in ("help", "describe"):
        lines = text_lines(state, snap, v, cols)
        top = min(v["idx"], max(0, len(lines) - room))
        return title, None, [(l, "") for l in lines[top:top + room]]
    note = []
    if v["view"] == "models":
        n = unpriced_tokens(snap, state["period"])
        if n:  # stays below the rows, which scroll in the room that is left
            note = [([(" + %s tokens have no price, not in total" % token_text(n, 6), "amber")],
                     "")]
            room -= 1
    if v["view"] == "usage":
        head, blocks = usage_view(items, cols)
    elif v["view"] == "models":
        head, blocks = models_view(items, cols, state["sort"])
    elif v["view"] == "tickets":
        head, blocks = tickets_view(items, cols, state["sort"])
    elif v["view"] == "ticket-detail":
        head, blocks = groups_view(items, cols, state["sort"], snap)
    else:
        head, blocks = runs_view(items, cols, state["sort"], snap)
    if not blocks:
        msg = "loading…" if snap is None else "no match" if v["filter"] else "no data"
        return title, head, [([(" " + msg, "dim")], "")] + note
    sel, lines, at = selected(v, items), [], (0, 0)
    for i, (rows, extra, accent) in enumerate(blocks):
        if i == sel:
            at = (len(lines), len(lines) + len(rows))
        lines += [(l, "%s mark%d" % (accent, min(n, 2)) if i == sel else "")
                  for n, l in enumerate(rows, 1)] + [(l, "") for l in extra]
    # Scroll position follows from the selection alone: keep it near the middle.
    top = max(0, min((at[0] + at[1] - room) // 2, len(lines) - room))
    return title, head, lines[top:top + room] + note


def framed(line, cols, mark=""):
    """mark: marker style of a selected row, whose first segment is one blank cell."""
    line = fit_line(line, cols - 2)
    if mark:
        line = [(t, s + " @sel") for t, s in [(" ", mark)] + line[1:]]
    return [("│", "border")] + line + [("│", "border")]


def frame(state, snap, cols, rows, host="", fill=True):
    """Lines of one screen, each exactly cols wide. fill=False: no blank rows (top --once)."""
    if cols < MIN_COLS or rows < MIN_ROWS:
        return [[(trunc("視窗太小", cols), "fg")]]
    room = body_room(state["stack"][-1], rows)
    title, head, body = body_lines(state, snap, cols, room)
    if fill:
        body = body + [([], "")] * (room - len(body))
    title = " %s " % trunc(clean(title), cols - 6)
    out = header(state, snap, cols, host) + [prompt_line(state, cols)]
    out.append([("╭──", "border"), (title, "cyan bold"),
                ("─" * (cols - 4 - width(title)) + "╮", "border")])
    if head:
        out.append(framed(head, cols))
    out += [framed(l, cols, mark) for l, mark in body]
    out.append([("╰" + "─" * (cols - 2) + "╯", "border")])
    out += [[]] * (rows >= 20) + [crumbs(state, cols)]
    return [fit_line(l, cols) for l in out]


def plain(lines):
    return "\n".join("".join(t for t, _ in l).rstrip() for l in lines)


def cursor(state, cols):
    """(row, column), 1-based, of the text cursor while a prompt is open, else None."""
    return (4, 3 + width(prompt_text(state, cols))) if state["prompt"] else None


# ---------------------------------------------------------------- terminal output and input

def short_host():
    return socket.gethostname().split(".")[0]


def colour_mode(env):
    if env.get("NO_COLOR"):
        return "none"
    return "24bit" if env.get("COLORTERM", "").lower() in ("truecolor", "24bit") else "256"


@functools.lru_cache(maxsize=None)
def sgr(style, mode):
    parts = style.split()
    fg, bg = parts[0], next((p[1:] for p in parts if p[0] == "@"), "bg")
    codes = ["0"] + ["1"] * ("bold" in parts)
    if mode == "none":  # attributes are not colours: the active breadcrumb stays reversed
        codes += ["7"] * (bg == "border")
    else:
        for n, name in ((38, fg), (48, bg)):
            rgb, idx = COLOURS[name]
            codes.append("%d;2;%d;%d;%d" % ((n,) + rgb) if mode == "24bit" else "%d;5;%d" % (n, idx))
    return "\x1b[%sm" % ";".join(codes)


def ansi(line, mode):
    out = ""
    for t, s in line:
        mark = next((MARKS[p] for p in s.split() if p in MARKS), None)
        if t:
            out += sgr(s, mode) + (mark[mode == "none"] if mark else t)
    return out + "\x1b[0m"


KEYS = {"\r": "enter", "\n": "enter", "\t": "tab", "\x7f": "backspace", "\x08": "backspace",
        "\x03": "ctrl-c", "\x15": "ctrl-u"}
ARROWS = {"A": "up", "B": "down", "C": "right", "D": "left"}


def parse_keys(buf, final=False):
    """(keys, unused bytes). An incomplete sequence stays in the buffer until final=True."""
    keys, i = [], 0
    while i < len(buf):
        if buf[i] == 0x1b:
            if len(buf) == i + 1:
                if not final:
                    break
                keys.append("esc")
                i += 1
            elif buf[i + 1:i + 2] in (b"[", b"O"):
                j = i + 2
                while j < len(buf) and not 0x40 <= buf[j] <= 0x7e:
                    j += 1
                if j >= len(buf):
                    if not final:
                        break
                    j = len(buf) - 1
                elif chr(buf[j]) in ARROWS:
                    keys.append(ARROWS[chr(buf[j])])
                i = j + 1
            else:
                keys.append("esc")
                i += 1
            continue
        n = 1 if buf[i] < 0xc0 else 2 if buf[i] < 0xe0 else 3 if buf[i] < 0xf0 else 4
        if i + n > len(buf) and not final:
            break
        c = buf[i:i + n].decode("utf-8", "ignore")
        if c in KEYS:
            keys.append(KEYS[c])
        elif c and c.isprintable():
            keys.append(c)
        i += n
    return keys, buf[i:]


class Loader:
    """Runs load() in a daemon thread, one at a time, and writes a byte to wake_fd when done."""

    def __init__(self, load, wake_fd):
        self.load, self.wake_fd, self.busy, self.result = load, wake_fd, False, None

    def start(self):
        if not self.busy:
            self.busy = True
            threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            self.result = (self.load(), None)
        except Exception as e:
            self.result = (None, "load failed: %s: %s" % (type(e).__name__, e))
        try:
            os.write(self.wake_fd, b"\0")
        except OSError:
            pass  # the UI is gone

    def take(self):
        """(snapshot, error) once per finished load, else None."""
        r, self.result = self.result, None
        if r:
            self.busy = False
        return r


def write_all(fd, data):
    while data:
        data = data[os.write(fd, data):]


ENTER = b"\x1b[?1049h\x1b[?25l\x1b[?7l"
LEAVE = b"\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"


def run(load, state, interval=30):
    """Interactive UI until q / Ctrl+C / SIGTERM / SIGHUP. Returns the exit code."""
    fd_in, fd_out = sys.stdin.fileno(), sys.stdout.fileno()
    if not (os.isatty(fd_in) and os.isatty(fd_out)):
        print("mata: the terminal UI needs a terminal; use `mata top --once`", file=sys.stderr)
        return 2
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)
    quit_signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    old_tty = termios.tcgetattr(fd_in)
    # Python-level no-op handlers: the signal number arrives on the wake-up pipe.
    # SIGTSTP too: Ctrl+Z must not leave a stopped program with a raw terminal.
    old_signals = {s: signal.signal(s, lambda *_: None)
                   for s in quit_signals + (signal.SIGWINCH, signal.SIGTSTP)}
    old_wake = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
    try:
        tty.setcbreak(fd_in)
        write_all(fd_out, ENTER)
        return loop(load, state, max(1, interval), fd_in, fd_out, wake_r, wake_w, quit_signals)
    finally:
        try:
            write_all(fd_out, LEAVE)
        except OSError:
            pass  # terminal closed
        try:
            termios.tcsetattr(fd_in, termios.TCSAFLUSH, old_tty)
        except termios.error:
            pass
        signal.set_wakeup_fd(old_wake)
        for s, h in old_signals.items():
            signal.signal(s, h)


def loop(load, state, interval, fd_in, fd_out, wake_r, wake_w, quit_signals):
    mode, host = colour_mode(os.environ), short_host()
    loader = Loader(load, wake_w)
    snap, buf, shown, size, again = None, b"", [], None, False
    loader.start()
    due = None  # monotonic time of the next load; None while one is running
    while True:
        new_size = tuple(os.get_terminal_size(fd_out))
        out = b""
        if new_size != size:
            size, shown, out = new_size, [], b"\x1b[0m\x1b[2J"
            state = dict(state, size=size)
        rows = [ansi(l, mode) for l in frame(state, snap, *size, host=host)]
        out += b"".join(b"\x1b[%d;1H" % (i + 1) + r.encode("utf-8", "replace")
                        for i, r in enumerate(rows) if i >= len(shown) or shown[i] != r)
        at = cursor(state, size[0]) if len(rows) > 1 else None
        write_all(fd_out, out + (b"\x1b[%d;%dH\x1b[?25h" % at if at else b"\x1b[?25l"))
        shown = rows

        wait = None if due is None else max(0.0, due - time.monotonic())
        if buf:  # a lone ESC, or the first bytes of a sequence
            wait = 0.05
        ready = select.select([fd_in, wake_r], [], [], wait)[0]
        if wake_r in ready:
            got = os.read(wake_r, 512)
            for s in quit_signals:
                if s in got:
                    return 0 if s == signal.SIGINT else 128 + s
        done = loader.take()
        if done:
            due = time.monotonic() + interval
            snap = done[0] or snap
            if done[1]:
                state = dict(state, status=done[1])
            if again:
                again = False
                loader.start()
                due = None
            else:
                state = dict(state, refreshing=False)
        if fd_in in ready:
            data = os.read(fd_in, 1024)
            if not data:
                return 0
            keys, buf = parse_keys(buf + data)
        elif buf and not ready:
            keys, buf = parse_keys(buf, final=True)
        else:
            keys = []
        for k in keys:
            state, action = on_key(state, k, snap)
            if action == "quit":
                return 0
            if action == "refresh":
                again = loader.busy  # a load that already runs may miss the newest data
                loader.start()
                due = None
        if due is not None and time.monotonic() >= due:
            loader.start()
            due = None
