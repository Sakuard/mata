#!/usr/bin/env python3
"""watchdog: local CLI-agent (cc, cx, gm) usage collector, API-equivalent cost and quota estimate.

Standard library only. Stores usage numbers, ids, timestamps, model, cwd, branch. Never text.
"""
import argparse
import glob
import json
import os
import re
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(HOME, ".local", "share", "watchdog")
DEFAULT_DB = os.path.join(STATE_DIR, "usage.db")
DEFAULT_TAP_LOG = os.path.join(STATE_DIR, "statusline-tap.jsonl")
DEFAULT_ORIGINAL = os.path.join(HOME, ".vibe-island", "bin", "vibe-island-statusline")
DEFAULT_PRICING = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pricing.json")
CC_ROOT = os.path.join(HOME, ".claude", "projects")
CX_ROOT = os.path.join(HOME, ".codex", "sessions")
GM_ROOT = os.path.join(HOME, ".gemini", "antigravity-cli")
TZ = ZoneInfo("Asia/Taipei")
TYPES = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
CC_WINDOWS = {"five_hour": 300, "seven_day": 10080}
CX_POLL_INTERVAL = 300
CX_POLL_TIMEOUT = 15
RESETS_AT_TOLERANCE = 5
CODEX_COMMON_PATHS = (
    "/opt/homebrew/bin/codex",
    "/usr/local/bin/codex",
    os.path.join(HOME, ".local", "bin", "codex"),
    os.path.join(HOME, ".npm-global", "bin", "codex"),
    os.path.join(HOME, ".cargo", "bin", "codex"),
    "/usr/bin/codex",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, offset INTEGER, size INTEGER);
CREATE TABLE IF NOT EXISTS usage(
  event_key TEXT PRIMARY KEY, agent TEXT, session_id TEXT, model TEXT, ts REAL,
  cwd TEXT, branch TEXT, input INTEGER, cache_write_5m INTEGER, cache_write_1h INTEGER,
  cache_read INTEGER, output INTEGER, total INTEGER);
CREATE INDEX IF NOT EXISTS usage_ts ON usage(agent, ts);
CREATE TABLE IF NOT EXISTS sessions(agent TEXT, session_id TEXT, cwd TEXT, started_at REAL,
  PRIMARY KEY(agent, session_id));
CREATE TABLE IF NOT EXISTS cx_state(path TEXT PRIMARY KEY, session_id TEXT, cwd TEXT,
  branch TEXT, model TEXT);
CREATE TABLE IF NOT EXISTS cx_base(session_id TEXT PRIMARY KEY, base TEXT);
CREATE TABLE IF NOT EXISTS quota(agent TEXT, ts REAL, window_minutes INTEGER,
  resets_at INTEGER, used_percent REAL, plan_type TEXT,
  PRIMARY KEY(agent, ts, window_minutes, resets_at));
CREATE TABLE IF NOT EXISTS gm_state(path TEXT PRIMARY KEY, mtime REAL, size INTEGER,
  max_idx INTEGER, last_ts REAL);
CREATE TABLE IF NOT EXISTS titles(agent TEXT, session_id TEXT, title TEXT, prio INTEGER,
  PRIMARY KEY(agent, session_id));
CREATE TABLE IF NOT EXISTS dispatch(id INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT,
  agent TEXT, model TEXT, label TEXT, cwd TEXT, started_at REAL);
CREATE TABLE IF NOT EXISTS cx_poll_state(agent TEXT PRIMARY KEY, last_attempt_at REAL,
  last_success_at REAL, in_progress_until REAL, last_error TEXT,
  reset_credits_count INTEGER, reset_credits_expires_at INTEGER);
"""


MIGRATIONS = {"usage": ("provider", "effort"), "dispatch": ("provider", "effort"),
              "cx_state": ("provider", "effort"), "quota": ("bucket",)}


def migrate(conn):
    """Add provider/effort columns to existing DBs (idempotent)."""
    for tbl, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute("PRAGMA table_info(%s)" % tbl)}
        for c in cols:
            if c not in have:
                conn.execute("ALTER TABLE %s ADD COLUMN %s TEXT" % (tbl, c))
    conn.commit()


def connect(path):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0)
    conn.executescript(SCHEMA)
    migrate(conn)
    return conn


def parse_ts(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = s.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def fmt_display(epoch):
    """2026-12-13 17:54:52 +08:00 (Asia/Taipei)."""
    d = datetime.fromtimestamp(epoch, TZ)
    z = d.strftime("%z")
    return d.strftime("%Y-%m-%d %H:%M:%S ") + z[:3] + ":" + z[3:]


def fmt_ts(epoch):
    if epoch is None:
        return "-"
    return datetime.fromtimestamp(epoch, TZ).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- incremental reader

def read_new_lines(conn, path, key=None):
    """Yield (line_offset, obj) for complete new lines; update the stored offset afterwards."""
    size = os.path.getsize(path)
    key = key or path
    row = conn.execute("SELECT offset FROM files WHERE path=?", (key,)).fetchone()
    offset = row[0] if row else 0
    if size < offset:
        offset = 0  # file shrank: re-read from 0 (dedupe keys keep it idempotent)
    if size == offset:
        return []
    out = []
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read(size - offset)
    pos = 0
    while True:
        nl = data.find(b"\n", pos)
        if nl < 0:
            break
        raw = data[pos:nl]
        line_off = offset + pos
        pos = nl + 1
        if not raw.strip():
            continue
        try:
            out.append((line_off, json.loads(raw)))
        except ValueError:
            continue
    conn.execute("INSERT OR REPLACE INTO files(path, offset, size) VALUES(?,?,?)",
                 (key, offset + pos, size))
    return out


def put_usage(conn, key, agent, sid, model, ts, cwd, branch, t, provider=None, effort=None):
    total = sum(t.get(k, 0) for k in TYPES) if "total" not in t else t["total"]
    conn.execute("INSERT OR REPLACE INTO usage(event_key, agent, session_id, model, ts, cwd,"
                 " branch, input, cache_write_5m, cache_write_1h, cache_read, output, total,"
                 " provider, effort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (key, agent, sid, model, ts, cwd, branch, t.get("input", 0),
                  t.get("cache_write_5m", 0), t.get("cache_write_1h", 0),
                  t.get("cache_read", 0), t.get("output", 0), total, provider, effort))


def note_session(conn, agent, sid, cwd, ts):
    if not sid or ts is None:
        return
    conn.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,?)", (agent, sid, cwd, ts))
    conn.execute("UPDATE sessions SET started_at=MIN(started_at, ?), cwd=COALESCE(cwd, ?) "
                 "WHERE agent=? AND session_id=?", (ts, cwd, agent, sid))


# ---------------------------------------------------------------- cc

def put_title(conn, agent, sid, title, prio):
    """Keep the newest title of the highest priority (user-set > generated)."""
    if not sid or not isinstance(title, str) or not title.strip():
        return
    conn.execute("INSERT INTO titles VALUES(?,?,?,?) ON CONFLICT(agent, session_id) DO UPDATE"
                 " SET title=excluded.title, prio=excluded.prio WHERE excluded.prio >= prio",
                 (agent, sid, " ".join(title.split()), prio))


CC_TITLES = {"agent-name": ("agentName", 2), "ai-title": ("aiTitle", 1)}


def ingest_cc(conn, path):
    n = 0
    for _, d in read_new_lines(conn, path, path + "#titles"):  # own offset: also backfills
        if d.get("type") in CC_TITLES:  # only the title field, never message content
            f, prio = CC_TITLES[d["type"]]
            put_title(conn, "cc", d.get("sessionId"), d.get(f), prio)
    for off, d in read_new_lines(conn, path):
        if d.get("type") != "assistant":
            continue
        msg = d.get("message") or {}
        u = msg.get("usage")
        model = msg.get("model")
        if not isinstance(u, dict) or model == "<synthetic>":
            continue
        ts = parse_ts(d.get("timestamp"))
        cc = u.get("cache_creation") or {}
        w5 = cc.get("ephemeral_5m_input_tokens")
        w1 = cc.get("ephemeral_1h_input_tokens")
        if w5 is None and w1 is None:  # older format: assume 5m
            w5, w1 = u.get("cache_creation_input_tokens") or 0, 0
        t = {"input": u.get("input_tokens") or 0, "cache_write_5m": w5 or 0,
             "cache_write_1h": w1 or 0, "cache_read": u.get("cache_read_input_tokens") or 0,
             "output": u.get("output_tokens") or 0}  # thinking already inside output
        mid, rid = msg.get("id"), d.get("requestId")
        key = "cc|%s|%s" % (mid, rid) if mid and rid else "cc|%s|%d" % (path, off)
        put_usage(conn, key, "cc", d.get("sessionId"), model or "unknown", ts,
                  d.get("cwd"), d.get("gitBranch"), t, provider="anthropic")
        note_session(conn, "cc", d.get("sessionId"), d.get("cwd"), ts)
        n += 1
    return n


GM_5H = re.compile(r"(^|[^0-9])5h")  # live keys: gemini-5h, 3p-5h
GM_WEEK = re.compile(r"weekly")      # live keys: gemini-weekly, 3p-weekly


def gm_window(key):
    """agy bucket key -> window_minutes, only when the key names it clearly; else None."""
    k = str(key).lower()
    if GM_5H.search(k):
        return 300
    if GM_WEEK.search(k):
        return 10080
    return None


def gm_reset(v):
    """reset_time: RFC 3339 text or epoch (s or ms) -> int epoch s."""
    if isinstance(v, dict):  # protobuf Timestamp shape
        v = v.get("seconds")
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        v = int(v)
    t = parse_ts(v)
    if t is None:
        return None
    return int(t / 1000 if t > 1e11 else t)


def gm_quota_rows(buckets):
    """quota_buckets map -> [(window_minutes, bucket, resets_at, used_percent)]."""
    out = []
    for key, b in sorted((buckets or {}).items()):
        if not isinstance(b, dict) or b.get("remaining_fraction") is None:
            continue
        used = round((1 - float(b["remaining_fraction"])) * 100, 4)
        out.append((gm_window(key), str(key), gm_reset(b.get("reset_time")), used))
    return out


def ingest_tap_log(conn, path):
    n = 0
    for _, d in read_new_lines(conn, path):
        ts = parse_ts(d.get("ts"))
        if d.get("agent") == "gm":
            for wmin, key, resets, used in gm_quota_rows(d.get("quota_buckets")):
                conn.execute("INSERT OR IGNORE INTO quota(agent, ts, window_minutes, resets_at,"
                             " used_percent, plan_type, bucket) VALUES(?,?,?,?,?,?,?)",
                             ("gm", ts, wmin, resets, used, None, key))
                n += 1
            continue
        for name, mins in CC_WINDOWS.items():
            w = (d.get("rate_limits") or {}).get(name)
            if isinstance(w, dict) and w.get("used_percentage") is not None:
                conn.execute("INSERT OR IGNORE INTO quota(agent, ts, window_minutes, resets_at, used_percent, plan_type) VALUES(?,?,?,?,?,?)",
                             ("cc", ts, mins, w.get("resets_at"),
                              float(w["used_percentage"]), None))
                n += 1
    return n


# ---------------------------------------------------------------- cx

CX_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
             "output_tokens", "total_tokens")


def scan_cx_context(conn, path, provider, effort):
    """Recover provider/effort from the already-read part of a rollout."""
    row = conn.execute("SELECT offset FROM files WHERE path=?", (path,)).fetchone()
    with open(path, "rb") as f:
        data = f.read(row[0] if row else 0)
    for raw in data.splitlines():
        if b'"session_meta"' not in raw and b'"turn_context"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        p = d.get("payload") or {}
        if d.get("type") == "session_meta":
            provider = p.get("model_provider") or provider
        elif d.get("type") == "turn_context":
            effort = p.get("effort") or effort
    return provider, effort


def ingest_cx(conn, path):
    st = conn.execute("SELECT session_id, cwd, branch, model, provider, effort FROM cx_state"
                      " WHERE path=?", (path,)).fetchone()
    sid, cwd, branch, model, provider, effort = st if st else (None,) * 6
    if st and (provider is None or effort is None):  # state from before the migration
        provider, effort = scan_cx_context(conn, path, provider, effort)
    n = 0
    for off, d in read_new_lines(conn, path):
        typ, p = d.get("type"), d.get("payload") or {}
        ts = parse_ts(d.get("timestamp"))
        if typ == "session_meta":
            sid = p.get("id") or sid
            cwd = p.get("cwd") or cwd
            branch = (p.get("git") or {}).get("branch") or branch
            provider = p.get("model_provider") or provider
            note_session(conn, "cx", sid, cwd, parse_ts(p.get("timestamp")) or ts)
        elif typ == "turn_context":
            model = p.get("model") or model
            effort = p.get("effort") or effort  # effort can change per turn
        elif typ == "event_msg" and p.get("type") == "token_count":
            rl = p.get("rate_limits") or {}
            for which in ("primary", "secondary"):
                w = rl.get(which)
                if isinstance(w, dict) and w.get("used_percent") is not None:
                    wmin = w.get("window_minutes")
                    resets = _canonical_resets_at(conn, "cx", wmin, w.get("resets_at"))
                    conn.execute("INSERT OR IGNORE INTO quota(agent, ts, window_minutes, resets_at, used_percent, plan_type) VALUES(?,?,?,?,?,?)",
                                 ("cx", ts, wmin, resets,
                                  float(w["used_percent"]), rl.get("plan_type")))
            tot = (p.get("info") or {}).get("total_token_usage")
            if not isinstance(tot, dict):
                continue
            cur = {k: int(tot.get(k) or 0) for k in CX_FIELDS}
            b = conn.execute("SELECT base FROM cx_base WHERE session_id=?", (sid,)).fetchone()
            base = json.loads(b[0]) if b else {k: 0 for k in CX_FIELDS}
            if cur["total_tokens"] < base["total_tokens"]:
                delta = None  # cumulative went down: rebaseline, count nothing
            else:
                delta = {k: max(0, cur[k] - base.get(k, 0)) for k in CX_FIELDS}
            conn.execute("INSERT OR REPLACE INTO cx_base VALUES(?,?)", (sid, json.dumps(cur)))
            if not delta or delta["total_tokens"] == 0:
                continue
            cached = min(delta["cached_input_tokens"], delta["input_tokens"])
            t = {"input": delta["input_tokens"] - cached, "cache_read": cached,
                 "cache_write_5m": delta["cache_write_input_tokens"],
                 "output": delta["output_tokens"], "total": delta["total_tokens"]}
            put_usage(conn, "cx|%s|%d" % (path, off), "cx", sid, model or "unknown", ts,
                      cwd, branch, t, provider or "unknown", effort or "unknown")
            n += 1
    conn.execute("INSERT OR REPLACE INTO cx_state(path, session_id, cwd, branch, model,"
                 " provider, effort) VALUES(?,?,?,?,?,?,?)",
                 (path, sid, cwd, branch, model, provider, effort))
    return n


def backfill_cx(conn):
    """Fill provider/effort on old cx rows from rollouts that still exist; the rest -> unknown."""
    todo = {}
    for (key,) in conn.execute("SELECT event_key FROM usage WHERE agent='cx' AND "
                               "(provider IS NULL OR effort IS NULL)"):
        path, off = key[3:].rsplit("|", 1)
        todo.setdefault(path, set()).add(int(off))
    for path, offs in todo.items():
        if os.path.exists(path):
            provider = effort = None
            pos = 0
            with open(path, "rb") as f:
                for raw in f:
                    off, pos = pos, pos + len(raw)
                    if off in offs:
                        conn.execute("UPDATE usage SET provider=?, effort=? WHERE event_key=?",
                                     (provider or "unknown", effort or "unknown",
                                      "cx|%s|%d" % (path, off)))
                        continue
                    if b'"session_meta"' not in raw and b'"turn_context"' not in raw:
                        continue
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    p = d.get("payload") or {}
                    if d.get("type") == "session_meta":
                        provider = p.get("model_provider") or provider
                    elif d.get("type") == "turn_context":
                        effort = p.get("effort") or effort
    conn.execute("UPDATE usage SET provider=COALESCE(provider,'unknown'), "
                 "effort=COALESCE(effort,'unknown') WHERE agent='cx'")


# ---------------------------------------------------------------- cx live quota (codex app-server)

_SECRET_RE = re.compile(
    r"(?i)(sk-[A-Za-z0-9_-]+|bearer\s+\S+|token\s*=\s*\S+|acct_[A-Za-z0-9_-]+|"
    r"cred_[A-Za-z0-9_-]+|auth\.json)"
)


def _sanitize_error(msg):
    s = " ".join(str(msg or "unknown error").splitlines()).strip()
    s = _SECRET_RE.sub("[redacted]", s)
    return s[:160] or "unknown error"


def _canonical_resets_at(conn, agent, wmin, resets_at):
    """Snap resets_at to an existing nearby value (<= RESETS_AT_TOLERANCE s) for the same window."""
    if resets_at is None:
        return None
    resets_at = int(resets_at)
    row = conn.execute(
        "SELECT resets_at FROM quota WHERE agent=? AND window_minutes IS ? AND bucket IS NULL "
        "AND resets_at BETWEEN ? AND ? ORDER BY ts DESC LIMIT 1",
        (agent, wmin, resets_at - RESETS_AT_TOLERANCE, resets_at + RESETS_AT_TOLERANCE),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else resets_at


def _cluster_resets(rows):
    """Group [(ts, resets_at, used_percent)] (ordered by ts) into window instances,
    merging resets_at values within RESETS_AT_TOLERANCE seconds."""
    clusters = []
    for ts, res, used in rows:
        hit = None
        for c in reversed(clusters):
            if res is None and c["resets_at"] is None:
                hit = c
                break
            if res is not None and c["resets_at"] is not None \
                    and abs(int(res) - int(c["resets_at"])) <= RESETS_AT_TOLERANCE:
                hit = c
                break
        if hit is None:
            clusters.append({"resets_at": res, "points": [(ts, used)]})
        else:
            hit["resets_at"] = res
            hit["points"].append((ts, used))
    return clusters


def find_codex_bin(explicit=None):
    """Find codex executable via explicit path, WATCHDOG_CODEX_BIN, PATH, or common install paths."""
    if explicit is not None:
        return explicit if os.path.isfile(explicit) and os.access(explicit, os.X_OK) else None
    env_bin = os.environ.get("WATCHDOG_CODEX_BIN")
    if env_bin:
        return env_bin if os.path.isfile(env_bin) and os.access(env_bin, os.X_OK) else None
    found = shutil.which("codex")
    if found:
        return found
    for p in CODEX_COMMON_PATHS:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def _terminate_proc(proc):
    """Ensure spawned codex app-server and its process group are terminated and reaped."""
    if proc is None:
        return
    try:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
    except OSError:
        pass
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                pass
    try:
        if proc.stdout and not proc.stdout.closed:
            proc.stdout.close()
    except OSError:
        pass


def query_codex_rate_limits(codex_bin, timeout=CX_POLL_TIMEOUT):
    """Query `codex app-server` via stdio JSON-RPC for account rate limits and reset credits.
    Never reads auth.json, never returns accountId or credit id, never calls consume methods."""
    proc = subprocess.Popen(
        [codex_bin, "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        start_new_session=True,
    )
    deadline = time.monotonic() + float(timeout)
    buf = b""

    def send(obj):
        proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        proc.stdin.flush()

    def wait_id(req_id):
        nonlocal buf
        fd = proc.stdout.fileno()
        while True:
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                if not raw.strip():
                    continue
                try:
                    msg = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("id") == req_id:
                    return msg
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("timeout after %gs" % timeout)
            ready, _, _ = select.select([fd], [], [], min(0.25, rem))
            if not ready:
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                raise RuntimeError("codex app-server exited before replying")
            buf += chunk

    try:
        send({"id": 1, "method": "initialize",
              "params": {"clientInfo": {"name": "mata-watchdog", "version": "0"}}})
        r1 = wait_id(1)
        if "error" in r1 or "result" not in r1:
            err_msg = (r1.get("error") or {}).get("message") if isinstance(r1.get("error"), dict) else "initialize failed"
            raise RuntimeError("initialize error: %s" % err_msg)
        send({"method": "initialized"})
        send({"id": 2, "method": "account/rateLimits/read"})
        r2 = wait_id(2)
        if "error" in r2:
            err_msg = (r2.get("error") or {}).get("message") if isinstance(r2.get("error"), dict) else "read failed"
            raise RuntimeError("rpc error: %s" % err_msg)
        res = r2.get("result")
        rl = res.get("rateLimits") if isinstance(res, dict) else None
        if not isinstance(rl, dict):
            raise ValueError("invalid response format: missing rateLimits")
        plan_type = rl.get("planType") if isinstance(rl.get("planType"), str) else None
        wins = []
        for which in ("primary", "secondary"):
            w = rl.get(which)
            if isinstance(w, dict) and w.get("usedPercent") is not None:
                wmin = w.get("windowDurationMins")
                resets = w.get("resetsAt")
                wins.append((
                    int(wmin) if wmin is not None else None,
                    int(resets) if resets is not None else None,
                    float(w["usedPercent"]),
                    plan_type,
                ))
        if not wins:
            raise ValueError("invalid response format: no rate limit windows")
        rc = res.get("rateLimitResetCredits")
        rc_count, rc_expires = 0, None
        if isinstance(rc, dict):
            cnt = rc.get("availableCount")
            if isinstance(cnt, (int, float)):
                rc_count = max(0, int(cnt))
            expiries = []
            if isinstance(rc.get("credits"), list):
                for c in rc["credits"]:
                    if isinstance(c, dict) and c.get("status", "available") == "available" \
                            and isinstance(c.get("expiresAt"), (int, float)):
                        expiries.append(int(c["expiresAt"]))
            if expiries:
                rc_expires = min(expiries)
        return {"windows": wins, "reset_credits_count": rc_count,
                "reset_credits_expires_at": rc_expires}
    finally:
        _terminate_proc(proc)


def is_cx_poll_due(conn, now=None, interval=CX_POLL_INTERVAL):
    now = float(now if now is not None else time.time())
    row = conn.execute(
        "SELECT last_attempt_at, in_progress_until FROM cx_poll_state WHERE agent='cx'"
    ).fetchone()
    if not row:
        return True
    last_att, in_prog = row
    if in_prog is not None and in_prog > now:
        return False
    if last_att is not None and (now - last_att) < interval:
        return False
    return True


def _claim_cx_poll(conn, now, interval=CX_POLL_INTERVAL, lease=30.0, force=False):
    if conn.in_transaction:
        conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        return False
    try:
        row = conn.execute(
            "SELECT last_attempt_at, in_progress_until FROM cx_poll_state WHERE agent='cx'"
        ).fetchone()
        if not force and row:
            last_att, in_prog = row
            if (in_prog is not None and in_prog > now) or \
                    (last_att is not None and (now - last_att) < interval):
                conn.commit()
                return False
        conn.execute(
            "INSERT INTO cx_poll_state(agent, last_attempt_at, in_progress_until) VALUES('cx', ?, ?) "
            "ON CONFLICT(agent) DO UPDATE SET last_attempt_at=excluded.last_attempt_at, "
            "in_progress_until=excluded.in_progress_until",
            (now, now + lease),
        )
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        return False


def poll_cx_quota(conn, codex_bin=None, now=None, timeout=CX_POLL_TIMEOUT,
                  interval=CX_POLL_INTERVAL, force=False):
    """Rate-limited, cross-process-safe live quota poll for codex. Returns True on success."""
    now = float(now if now is not None else time.time())
    lease = max(30.0, float(timeout) + 15.0)
    if not _claim_cx_poll(conn, now, interval=interval, lease=lease, force=force):
        return False
    bin_path = find_codex_bin(codex_bin)
    if not bin_path:
        err = _sanitize_error("codex not found")
        conn.execute("UPDATE cx_poll_state SET in_progress_until=NULL, last_error=? WHERE agent='cx'",
                     (err,))
        conn.commit()
        sys.stderr.write("watchdog: cx quota poll failed: %s\n" % err)
        return False
    try:
        res = query_codex_rate_limits(bin_path, timeout=timeout)
    except Exception as e:
        err = _sanitize_error(e)
        conn.execute("UPDATE cx_poll_state SET in_progress_until=NULL, last_error=? WHERE agent='cx'",
                     (err,))
        conn.commit()
        sys.stderr.write("watchdog: cx quota poll failed: %s\n" % err)
        return False
    for wmin, resets, used, plan_type in res["windows"]:
        canon = _canonical_resets_at(conn, "cx", wmin, resets)
        conn.execute(
            "INSERT OR IGNORE INTO quota(agent, ts, window_minutes, resets_at, used_percent, plan_type) "
            "VALUES(?,?,?,?,?,?)",
            ("cx", now, wmin, canon, used, plan_type),
        )
    conn.execute(
        "UPDATE cx_poll_state SET last_success_at=?, in_progress_until=NULL, last_error=NULL, "
        "reset_credits_count=?, reset_credits_expires_at=? WHERE agent='cx'",
        (now, res["reset_credits_count"], res["reset_credits_expires_at"]),
    )
    conn.commit()
    return True


def trigger_cx_poll_async(db_path, now=None, interval=CX_POLL_INTERVAL):
    """Fire-and-forget background `poll-cx` if due; never blocks UI refresh."""
    try:
        conn = connect(db_path)
        try:
            due = is_cx_poll_due(conn, now=now, interval=interval)
        finally:
            conn.close()
        if not due:
            return False
        cmd = [sys.executable, os.path.abspath(__file__), "--db", db_path, "poll-cx"]
        if now is not None:
            cmd += ["--now", str(now)]
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False

# ---------------------------------------------------------------- gm (Antigravity CLI)
# conversations/<id>.db, table gen_metadata(idx, data): one protobuf row per generation.
# data 1.4 = tokens (2 uncached input, 5 cached, 9 output, 10 thinking, 3 = 9 + 10),
# 1.19 model id, 1.21 display name "Gemini 4 Hydrogen (Low)". No timestamp: steps.metadata
# field 9 holds the same token bytes and field 1 is a Timestamp (1 seconds, 2 nanos).

def pb_varint(b, i):
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i


def pb_fields(b):
    """[(field, value)]: int for varint, bytes for length-delimited / fixed."""
    out, i = [], 0
    while i < len(b):
        key, i = pb_varint(b, i)
        f, w = key >> 3, key & 7
        if w == 0:
            v, i = pb_varint(b, i)
        elif w == 2:
            n, i = pb_varint(b, i)
            v, i = bytes(b[i:i + n]), i + n
        elif w == 1:
            v, i = bytes(b[i:i + 8]), i + 8
        elif w == 5:
            v, i = bytes(b[i:i + 4]), i + 4
        else:
            raise ValueError("wire type %d" % w)
        out.append((f, v))
    return out


def pb_get(b, *path):
    """First value at a field path, or None."""
    for f in path:
        if not isinstance(b, (bytes, bytearray)):
            return None
        b = next((v for k, v in pb_fields(b) if k == f), None)
        if b is None:
            return None
    return b


def gm_effort(display_name):
    """'Gemini 4 Hydrogen (Low)' -> 'low'; no parentheses -> 'unknown'."""
    s = (display_name or "").strip()
    if s.endswith(")") and "(" in s:
        e = s[s.rindex("(") + 1:-1].strip().lower()
        if e:
            return e
    return "unknown"


def gm_generation(data):
    """Parse one gen_metadata.data blob -> dict or None."""
    one = pb_get(data, 1)
    tok = pb_get(one, 4)
    if not isinstance(tok, bytes):
        return None
    f = {k: v for k, v in pb_fields(tok) if isinstance(v, int)}
    model = pb_get(one, 19)
    name = pb_get(one, 21)
    return {"tok": tok, "input": f.get(2, 0), "cached": f.get(5, 0), "output": f.get(9, 0),
            "thinking": f.get(10, 0), "out_total": f.get(3),
            "model": model.decode("utf-8", "replace") if isinstance(model, bytes) else "unknown",
            "effort": gm_effort(name.decode("utf-8", "replace") if isinstance(name, bytes) else "")}


def gm_steps(db):
    """[(step idx, token bytes or None, ts or None)] in idx order."""
    out = []
    for idx, m in db.execute("SELECT idx, metadata FROM steps ORDER BY idx"):
        if not m:
            continue
        try:
            t = pb_get(m, 1)
            sec, ns = pb_get(t, 1), pb_get(t, 2)
            ts = sec + (ns or 0) / 1e9 if isinstance(sec, int) else None
            tok = pb_get(m, 9)
        except (ValueError, IndexError):
            continue
        out.append((idx, tok if isinstance(tok, bytes) else None, ts))
    return out


def gm_workspaces(root):
    """conversationId -> workspace from history.jsonl (only those two keys are kept)."""
    out = {}
    try:
        with open(os.path.join(root, "history.jsonl"), "rb") as f:
            for raw in f:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("conversationId") and d.get("workspace"):
                    out.setdefault(d["conversationId"], d["workspace"])
    except OSError:
        pass
    return out


def ingest_gm(conn, path, cwd=None):
    """Incremental: skip when mtime and size are unchanged; read gen_metadata idx > stored max.
    ts = the step whose metadata field 9 equals the generation's token bytes (first such step
    after the previous match). Unmatched -> the nearest preceding timestamp (the previous
    generation's), else the conversation's first step timestamp, else the file mtime."""
    st = os.stat(path)
    row = conn.execute("SELECT mtime, size, max_idx, last_ts FROM gm_state WHERE path=?",
                       (path,)).fetchone()
    if row and row[0] == st.st_mtime and row[1] == st.st_size:
        return 0
    max_idx, last_ts = (row[2], row[3]) if row else (-1, None)
    cid = os.path.splitext(os.path.basename(path))[0]
    db = sqlite3.connect("file:%s?immutable=1&mode=ro" % path, uri=True)
    try:
        gens = db.execute("SELECT idx, data FROM gen_metadata WHERE idx > ? ORDER BY idx",
                          (max_idx,)).fetchall()
        steps = gm_steps(db) if gens else []
    except sqlite3.DatabaseError:
        db.close()
        return 0
    db.close()
    used = set()
    prev_step = -1
    if last_ts is not None:  # resume after the step of the last stored generation
        prev_step = max([s[0] for s in steps if s[2] is not None and s[2] <= last_ts] or [-1])
    n = 0
    for idx, data in gens:
        try:
            g = gm_generation(data)
        except (ValueError, IndexError):
            g = None
        max_idx = max(max_idx, idx)
        if not g or not (g["input"] or g["cached"] or g["output"] or g["thinking"]):
            continue  # unparsable or zero-token generation: nothing to bill
        hit = next((s for s in steps if s[0] > prev_step and s[1] == g["tok"]), None) \
            or next((s for s in steps if s[1] == g["tok"] and s[0] not in used), None)
        if hit and hit[2] is not None:
            ts, prev_step = hit[2], hit[0]
            used.add(hit[0])
        else:
            ts = last_ts if last_ts is not None else \
                next((s[2] for s in steps if s[2] is not None), st.st_mtime)
        last_ts = ts
        t = {"input": g["input"], "cache_read": g["cached"],
             "output": g["output"] + g["thinking"]}  # thinking is billed as output
        put_usage(conn, "gm|%s|%d" % (cid, idx), "gm", cid, g["model"], ts, cwd, None, t,
                  "google", g["effort"])
        note_session(conn, "gm", cid, cwd, ts)
        n += 1
    conn.execute("INSERT OR REPLACE INTO gm_state VALUES(?,?,?,?,?)",
                 (path, st.st_mtime, st.st_size, max_idx, last_ts))
    return n


def collect_gm(conn, root=GM_ROOT):
    files = sorted(glob.glob(os.path.join(root, "conversations", "*.db")))
    if not files:
        return 0
    ws = gm_workspaces(root)
    return sum(ingest_gm(conn, f, ws.get(os.path.splitext(os.path.basename(f))[0]))
               for f in files)


def collect_cx_titles(conn, cx_root):
    """thread_name per id from <codex home>/session_index.jsonl (newest updated_at wins)."""
    path = os.path.join(os.path.dirname(os.path.normpath(cx_root)), "session_index.jsonl")
    best = {}
    try:
        with open(path, "rb") as f:
            for raw in f:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("id") and d.get("thread_name"):
                    if d["id"] not in best or str(d.get("updated_at")) >= best[d["id"]][0]:
                        best[d["id"]] = (str(d.get("updated_at")), d["thread_name"])
    except OSError:
        return
    for sid, (_, name) in best.items():
        put_title(conn, "cx", sid, name, 1)


def collect_gm_titles(conn, root):
    """agy conversation title from conversation_summaries.db (read-only)."""
    path = os.path.join(root, "conversation_summaries.db")
    if not os.path.exists(path):
        return
    try:
        db = sqlite3.connect("file:%s?immutable=1&mode=ro" % path, uri=True)
        rows = db.execute("SELECT conversation_id, title FROM conversation_summaries").fetchall()
        db.close()
    except sqlite3.DatabaseError:
        return
    for sid, title in rows:
        put_title(conn, "gm", sid, title, 1)


def collect(conn, cc_root=CC_ROOT, cx_root=CX_ROOT, tap_log=None, gm_root=GM_ROOT):
    before = conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
    for f in sorted(glob.glob(os.path.join(cc_root, "**", "*.jsonl"), recursive=True)):
        ingest_cc(conn, f)
    for f in sorted(glob.glob(os.path.join(cx_root, "**", "*.jsonl"), recursive=True)):
        ingest_cx(conn, f)
    if tap_log and os.path.exists(tap_log):
        ingest_tap_log(conn, tap_log)
    if gm_root:
        collect_gm(conn, gm_root)
        collect_gm_titles(conn, gm_root)
    collect_cx_titles(conn, cx_root)
    backfill_cx(conn)
    conn.execute("UPDATE usage SET provider='anthropic' WHERE agent='cc' AND provider IS NULL")
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0] - before


# ---------------------------------------------------------------- cost

def cost(row, pricing):
    """API-equivalent USD for one usage row, or None when any priced-needed rate is missing."""
    p = pricing.get(row["model"])
    if not p:
        return None
    lc = p.get("long_context")
    if lc and sum(row.get(k) or 0 for k in TYPES if k != "output") > lc["threshold"]:
        p = lc
    usd = 0.0
    for k in TYPES:
        n = row.get(k) or 0
        if not n:
            continue
        if p.get(k) is None:
            return None
        usd += n * p[k] / 1e6
    return usd


def load_pricing(path):
    with open(path) as f:
        data = json.load(f)
    return {k: v for k, v in data.items() if not k.startswith("_")}


# ---------------------------------------------------------------- tickets

def attribute_full(conn):
    """{(agent, session_id): dispatch dict}: same agent and cwd, session start >= dispatch start,
    latest wins."""
    out = {}
    cols = ("ticket", "agent", "cwd", "started_at", "provider", "effort")
    disp = [dict(zip(cols, r)) for r in
            conn.execute("SELECT %s FROM dispatch" % ", ".join(cols))]
    for agent, sid, cwd, start, *_ in conn.execute("SELECT * FROM sessions"):
        best = None
        for d in disp:
            if d["agent"] == agent and d["cwd"] == cwd and start is not None \
                    and start >= d["started_at"]:
                if best is None or d["started_at"] > best["started_at"]:
                    best = d
        if best:
            out[(agent, sid)] = best
    return out


def attribute(conn):
    """{(agent, session_id): ticket}."""
    return {k: d["ticket"] for k, d in attribute_full(conn).items()}


def ticket_usage(conn, pricing, since=None):
    """Aggregate per (ticket, agent, provider, model, effort).
    cc: provider defaults to anthropic, effort comes from the dispatch record (else unknown).
    cx: provider and effort come from the rollout (per event)."""
    att = attribute_full(conn)

    def key(r):
        d = att[(r["agent"], r["session_id"])]
        if r["agent"] == "cc":
            prov = d.get("provider") or r["provider"] or "anthropic"
            eff = d.get("effort") or "unknown"
        else:
            prov, eff = r["provider"] or "unknown", r["effort"] or "unknown"
        return (d["ticket"], r["agent"], prov, r["model"], eff)
    rows = [r for r in (rows_between(conn, "1=1", ()) if since is None else
                        rows_between(conn, "ts >= ?", (since,)))
            if (r["agent"], r["session_id"]) in att]
    agg = aggregate(rows, pricing, key)
    est = {ag: week_estimates(conn, pricing, ag) for ag in {r["agent"] for r in rows}}
    pct = {}
    for r in rows:
        c = cost(r, pricing)
        e = week_est_at(est[r["agent"]], r["ts"])
        if c is not None and e:
            pct[key(r)] = pct.get(key(r), 0.0) + c * 100.0 / e
    for k, a in agg.items():
        a["week_pct"] = None if usd_or_none(a) is None or k not in pct else round(pct[k], 4)
    return agg


def week_estimates(conn, pricing, agent):
    """[(start, end, est_full_usd|None)] per week window instance, newest last."""
    rows = conn.execute(
        "SELECT ts, resets_at, used_percent FROM quota WHERE agent=? AND window_minutes=10080 "
        "AND (bucket IS NULL OR bucket NOT LIKE '3p-%') ORDER BY ts", (agent,)
    ).fetchall()
    out = []
    for c in _cluster_resets(rows):
        res, pts = c["resets_at"], c["points"]
        t1, t2 = pts[0][0], pts[-1][0]
        start = (res - 10080 * 60) if res is not None else t1
        out.append((start, res if res is not None else t2,
                    estimate_full(conn, pricing, agent, pts) or None))
    return out


def week_est_at(insts, ts):
    """Inverse capacity: est of the week instance containing ts, else the newest est."""
    for start, end, e in insts:
        if e and start <= ts <= end:
            return e
    return next((e for _, _, e in reversed(insts) if e), None)


def pct_text(p):
    """WEEK % cell: 3.0%, <0.1%, or — when unknown."""
    if p is None:
        return "—"
    return "<0.1%" if 0 < p < 0.1 else "%.1f%%" % p


# ---------------------------------------------------------------- report

def num(n):
    return "{:,}".format(int(n or 0))


def table(headers, rows, left=2):
    w = [max(len(str(x)) for x in col) for col in zip(headers, *rows)] if rows else \
        [len(h) for h in headers]
    line = lambda r: "  ".join(str(x).ljust(w[i]) if i < left else str(x).rjust(w[i])
                               for i, x in enumerate(r))
    print(line(headers))
    print("  ".join("-" * x for x in w))
    for r in rows:
        print(line(r))


def rows_between(conn, where, args):
    q = ("SELECT agent, model, session_id, input, cache_write_5m, cache_write_1h, cache_read,"
         " output, total, provider, effort, ts FROM usage WHERE " + where)
    for r in conn.execute(q, args):
        yield dict(zip(("agent", "model", "session_id") + TYPES
                       + ("total", "provider", "effort", "ts"), r))


def aggregate(rows, pricing, keyf):
    agg = {}
    for r in rows:
        a = agg.setdefault(keyf(r), {k: 0 for k in TYPES + ("total",)} |
                           {"usd": 0.0, "unknown": 0, "models": set()})
        for k in TYPES + ("total",):
            a[k] += r[k] or 0
        a["models"].add(r["model"])
        c = cost(r, pricing)
        if c is None:
            a["unknown"] += r["total"] or 0
        else:
            a["usd"] += c
    return agg


def usd_cell(a):
    if a["unknown"] and not a["usd"]:
        return "unknown"
    if a["unknown"]:
        return "%.2f + unknown" % a["usd"]
    return "%.2f" % a["usd"]


EMPTY = lambda: {k: 0 for k in TYPES + ("total",)} | {"usd": 0.0, "unknown": 0, "models": set()}


def min_delta(agent):
    """Smallest Δ% worth an estimate: cc/cx report whole percents, agy 4-decimal fractions."""
    return 0.25 if agent == "gm" else 1.0


def segments(points):
    """Split [(ts, used%)] wherever used% decreases (agy's weekly bucket is rolling)."""
    segs = []
    for t, u in points:
        if segs and u >= segs[-1][-1][1]:
            segs[-1].append((t, u))
        else:
            segs.append([(t, u)])
    return segs


def estimate_full(conn, pricing, agent, points):
    """est full USD from the newest segment with enough Δ%, else None."""
    for seg in reversed(segments(points)):
        dp = seg[-1][1] - seg[0][1]
        if dp >= min_delta(agent):
            a = aggregate(rows_between(conn, "agent=? AND ts > ? AND ts <= ?",
                                       (agent, seg[0][0], seg[-1][0])),
                          pricing, lambda r: 0).get(0, EMPTY())
            return a["usd"] * 100.0 / dp
    return None


def window_instance(conn, pricing, agent, wmin, resets, t1, t2):
    """(first %, last %, delta %, aggregate of usage in (t1, t2]) for one window instance."""
    q = ("SELECT used_percent FROM quota WHERE agent=? AND window_minutes IS ? "
         "AND resets_at IS ? AND ts=? AND (bucket IS NULL OR bucket NOT LIKE '3p-%')")
    p1 = conn.execute(q, (agent, wmin, resets, t1)).fetchone()[0]
    p2 = conn.execute(q, (agent, wmin, resets, t2)).fetchone()[0]
    a = aggregate(rows_between(conn, "agent=? AND ts > ? AND ts <= ?", (agent, t1, t2)),
                  pricing, lambda r: 0).get(0, EMPTY())
    return p1, p2, p2 - p1, a


def report(conn, pricing, since, until):
    s, u = since.timestamp(), until.timestamp()
    print("(a) Usage by agent x model, %s .. %s (Asia/Taipei), USD = API-equivalent"
          % (since.strftime("%Y-%m-%d"), until.strftime("%Y-%m-%d")))
    agg = aggregate(rows_between(conn, "ts >= ? AND ts < ?", (s, u)), pricing,
                    lambda r: (r["agent"], r["model"]))
    hdr = ("agent", "model", "input", "cw5m", "cw1h", "cache_read", "output", "total", "USD")
    rows, tot_usd, tot_tok, unk = [], 0.0, 0, 0
    for (agent, model), a in sorted(agg.items()):
        rows.append((agent, model) + tuple(num(a[k]) for k in TYPES + ("total",)) + (usd_cell(a),))
        tot_usd += a["usd"]
        tot_tok += a["total"]
        unk += a["unknown"]
    rows.append(("TOTAL", "", "", "", "", "", "", num(tot_tok), "%.2f" % tot_usd))
    table(hdr, rows)
    if unk:
        print("  %s tokens have no official price: cost unknown, excluded from USD totals."
              % num(unk))

    print()
    print("(b) Capacity estimate per quota window instance (latest 3 per agent x window length)")
    hdr = ("agent", "window", "resets (TPE)", "snaps", "used", "d%", "USD used",
           "est full USD", "est full tokens")
    rows = []
    groups = conn.execute(
        "SELECT agent, window_minutes, resets_at, COUNT(*), MIN(ts), MAX(ts) FROM quota "
        "WHERE ts >= ? AND ts < ? GROUP BY agent, window_minutes, resets_at "
        "ORDER BY agent, window_minutes, MAX(ts) DESC", (s, u)).fetchall()
    shown = {}
    for agent, wmin, resets, cnt, t1, t2 in groups:
        k = (agent, wmin)
        if shown.get(k, 0) >= 3:
            continue
        shown[k] = shown.get(k, 0) + 1
        p1, p2, dp, a = window_instance(conn, pricing, agent, wmin, resets, t1, t2)
        base = (agent, "%dm" % (wmin or 0), fmt_ts(resets), cnt,
                "%g%%->%g%%" % (p1, p2), "%g" % dp, usd_cell(a))
        if dp < 1:
            rows.append(base + ("insufficient data", ""))
        else:
            f = 100.0 / dp
            est = "%.2f" % (a["usd"] * f) + (" (+unknown)" if a["unknown"] else "")
            toks = " ".join("%s=%s" % (k, num(a[k] * f)) for k in TYPES if a[k])
            rows.append(base + (est, toks or "0"))
    table(hdr, rows)
    print("  Caveat: usage from other devices or claude.ai/ChatGPT counts toward the quota but is"
          " not in local logs, so these estimates are an upper bound.")

    print()
    print("(c) Usage per ticket (dispatch records, all time)")
    agg = ticket_usage(conn, pricing)
    rows, last = [], None
    for k, a in sorted(agg.items()):
        if last and k[0] != last:
            rows.append(ticket_total(last, agg))
        last = k[0]
        rows.append(k + (num(a["total"]), num(a["output"]), usd_cell(a), pct_text(a["week_pct"])))
    if last:
        rows.append(ticket_total(last, agg))
    table(("ticket", "agent", "provider", "model", "effort", "tokens", "output", "USD", "week%"),
          rows, 5)


def ticket_total(ticket, agg):
    t, w = EMPTY(), []
    for k, a in agg.items():
        if k[0] == ticket:
            for f in ("total", "output", "usd", "unknown"):
                t[f] += a[f]
            if a.get("week_pct") is not None:
                w.append(a["week_pct"])
    return (ticket, "TOTAL", "", "", "", num(t["total"]), num(t["output"]), usd_cell(t),
            pct_text(sum(w) if w else None))


# ---------------------------------------------------------------- snapshot (shared by top + menu bar)

WINDOW_LABEL = {300: "5h", 10080: "week"}


def usd_or_none(a):
    return None if a["unknown"] and not a["usd"] else round(a["usd"], 4)


def gm_label(wmin, bucket):
    """cc/cx: 5h / week.  gm: the agy bucket key itself, e.g. `gemini-5h`, `3p-weekly`."""
    return bucket if bucket else WINDOW_LABEL.get(wmin, "%dm" % wmin)


def primary(w):
    """Window that drives the menu bar: cc/cx all; gm only `gemini-*` buckets (not `3p-*`)."""
    return not w.get("bucket") or w["bucket"].startswith("gemini")


def windows(conn, pricing, agent, now):
    """Windows this agent actually has in the quota table, latest snapshot each.
    One window per (window_minutes, bucket); bucket is NULL for cc/cx, the agy key for gm."""
    out = []
    for wmin, bk in conn.execute(
            "SELECT DISTINCT window_minutes, bucket FROM quota WHERE agent=? "
            "ORDER BY window_minutes IS NULL, bucket LIKE '3p-%', window_minutes, bucket",
            (agent,)).fetchall():
        rows = conn.execute(
            "SELECT ts, resets_at, used_percent FROM quota WHERE agent=? AND window_minutes IS ? "
            "AND bucket IS ? ORDER BY ts", (agent, wmin, bk)).fetchall()
        if not rows:
            continue
        clusters = _cluster_resets(rows)
        latest = clusters[-1]
        ts, used = latest["points"][-1]
        resets = latest["resets_at"]
        expired = resets is not None and resets <= now
        est = None
        is_primary = wmin is not None and not (bk or "").startswith("3p-")
        if is_primary:
            for c in reversed(clusters[-5:]):
                e = estimate_full(conn, pricing, agent, c["points"])
                if e is not None:
                    est = round(e, 2)
                    break
        out.append({"window_minutes": wmin, "label": gm_label(wmin, bk), "bucket": bk,
                    "used_percent": 0.0 if expired else used, "expired": expired,
                    "resets_at": fmt_ts(resets), "resets_at_epoch": resets,
                    "resets_in_minutes": None if resets is None else
                    max(0, int((resets - now) // 60)),
                    "snapshot_at": fmt_ts(ts), "est_full_usd": est,
                    "history": [] if expired else [[int(t), u] for t, u in latest["points"]]})
    return out


def cx_reset_credits(conn):
    """Return available free reset credits summary for cx (never includes credit id), or None."""
    row = conn.execute(
        "SELECT reset_credits_count, reset_credits_expires_at FROM cx_poll_state WHERE agent='cx'"
    ).fetchone()
    if not row or not row[0] or row[0] <= 0:
        return None
    cnt, exp = int(row[0]), (int(row[1]) if row[1] is not None else None)
    return {"available_count": cnt, "expires_at": fmt_ts(exp) if exp is not None else None,
            "expires_at_epoch": exp}


# (tool, provider). User-visible text never shows the cc/cx/gm keys: tag = `[tool] Provider`.
AGENT_DISPLAY = {"cc": ("Claude-Code", "Anthropic"),
                 "cx": ("Codex", "OpenAI"),
                 "gm": ("Antigravity", "Google")}
NO_QUOTA = {"gm"}  # QUOTA card / menu % only once the agy statusline-tap logged buckets


def display(agent):
    tool, prov = AGENT_DISPLAY.get(agent, (agent, ""))
    tag = ("[%s] %s" % (tool, prov)).rstrip()
    return {"name": tag, "short": tool, "tag": tag}


def is_3p(w):
    return (w.get("bucket") or "").startswith("3p-")


def hide_3p(snap):
    """Drop agy `3p-*` buckets (still logged in the DB); opt in with `top --show-3p`."""
    for ag in snap.get("agents", []):
        ag["windows"] = [w for w in ag["windows"] if not is_3p(w)]
    return snap


def model_rows(conn, pricing, since):
    rows = list(rows_between(conn, "ts >= ?", (since,)))
    agg = aggregate(rows, pricing, lambda r: (r["agent"], r["model"]))
    prov = {}
    for r in rows:
        p = "anthropic" if r["agent"] == "cc" else (r["provider"] or "unknown")
        c = prov.setdefault((r["agent"], r["model"]), {})
        c[p] = c.get(p, 0) + (r["total"] or 0)
    rows = [{"agent": ag, "model": m, "tokens": a["total"], "output": a["output"],
             "usd": usd_or_none(a), "unknown_tokens": a["unknown"],
             "provider": max(prov[(ag, m)].items(), key=lambda kv: kv[1])[0]}
            for (ag, m), a in sorted(agg.items(), key=lambda kv: -kv[1]["usd"])]
    return rows, round(sum(a["usd"] for a in agg.values()), 4)


def snapshot(conn, pricing, now=None, show_3p=False):
    now = now or time.time()
    today = datetime.fromtimestamp(now, TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    agents = sorted({r[0] for r in conn.execute("SELECT DISTINCT agent FROM quota UNION "
                                                "SELECT DISTINCT agent FROM usage")})
    m7, usd7 = model_rows(conn, pricing, now - 7 * 86400)
    m1, usd1 = model_rows(conn, pricing, today.timestamp())
    def roll(usage):
        tick = [{"ticket": k[0], "agent": k[1], "provider": k[2], "model": k[3], "effort": k[4],
                 "tokens": a["total"], "output": a["output"], "usd": usd_or_none(a),
                 "unknown_tokens": a["unknown"], "week_pct": a["week_pct"]}
                for k, a in sorted(usage.items())]
        totals = {}
        for t in tick:
            x = totals.setdefault(t["ticket"], {"ticket": t["ticket"], "tokens": 0, "usd": 0.0,
                                                "week_pct": None})
            x["tokens"] += t["tokens"]
            x["usd"] = round(x["usd"] + (t["usd"] or 0), 4)
            if t["week_pct"] is not None:
                x["week_pct"] = round((x["week_pct"] or 0) + t["week_pct"], 4)
        return tick, sorted(totals.values(), key=lambda x: -x["usd"])
    tick, totals = roll(ticket_usage(conn, pricing))
    _, totals7 = roll(ticket_usage(conn, pricing, now - 7 * 86400))
    att = attribute(conn)
    rows7 = [r for r in rows_between(conn, "ts >= ?", (now - 7 * 86400,))]
    titles = {(a, s): t for a, s, t in conn.execute("SELECT agent, session_id, title FROM titles")}
    sess = []
    for (ag, sid), a in aggregate([r for r in rows7 if (r["agent"], r["session_id"]) not in att],
                                  pricing, lambda r: (r["agent"], r["session_id"])).items():
        sess.append({"agent": ag, "session_id": sid,
                     "title": titles.get((ag, sid)) or "%s %s" % (ag, (sid or "")[:8]),
                     "usd": round(a["usd"], 4), "tokens": a["total"]})
    sess.sort(key=lambda x: -x["usd"])
    unassigned = round(sum(x["usd"] for x in sess), 4)
    by_agent = {k: round(sum(a["usd"] for (ag, _), a in aggregate(
        rows7, pricing, lambda r: (r["agent"], 0)).items() if ag == k), 4) for k in ("cc", "cx", "gm")}
    by_agent["other"] = round(max(0.0, usd7 - sum(by_agent.values())), 4)
    agent_list = []
    for ag in agents:
        ws = windows(conn, pricing, ag, now)
        ts_row = conn.execute("SELECT MAX(ts) FROM quota WHERE agent=?", (ag,)).fetchone()
        updated_at = fmt_ts(ts_row[0]) if ts_row and ts_row[0] is not None else None
        item = {"agent": ag, "display": display(ag), "windows": ws,
                "quota_updated_at": updated_at}
        if ag == "cx":
            rc = cx_reset_credits(conn)
            if rc is not None:
                item["reset_credits"] = rc
        agent_list.append(item)
    snap = {"generated_at": datetime.fromtimestamp(now, TZ).isoformat(timespec="seconds"),
            "timezone": "Asia/Taipei",
            "generated_at_display": fmt_display(now),
            "agents": agent_list,
            "models_7d": m7, "usd_7d": usd7, "models_today": m1, "usd_today": usd1,
            "tickets": tick,
            "ticket_totals": totals, "ticket_totals_7d": totals7,
            "sessions_7d_unassigned": sess, "usd_by_agent_7d": by_agent,
            "unassigned_usd_7d": unassigned}
    return snap if show_3p else hide_3p(snap)


# ---------------------------------------------------------------- top (curses)
# A frame is a list of lines; a line is a list of (text, style) segments.
# Styles: "" plain, "bold", "dim", "green", "yellow", "red", "grey", "cc", "cx", "gm",
# "strata", "border". Plain text = join of the texts (used by `top --once`).

EFFORT_STYLE = {"low": "green", "medium": "yellow", "high": "red"}
PROVIDER_STYLE = {"anthropic": "cc", "openai": "cx", "strata": "strata", "google": "gm"}


def row_style(r):
    """Agent colour, except a strata-provider row is purple."""
    return "strata" if r.get("provider") == "strata" else r["agent"]


def color_for(pct):
    """1 green (<=50), 2 yellow (<=80), 3 red."""
    return 1 if pct <= 50 else (2 if pct <= 80 else 3)


def bar_style(agent, pct):
    c = color_for(pct or 0)
    return agent if c == 1 else ("yellow" if c == 2 else "red")


def effort_style(effort):
    return EFFORT_STYLE.get((effort or "").lower(), "grey")


def hm(minutes):
    """top / window format: 3h 45m, 150h 05m."""
    if minutes is None:
        return "-"
    return "%dh %02dm" % (minutes // 60, minutes % 60)


def title_rule(snap):
    """Menu bar title (mirrored in WatchdogBar.swift): dot colour from the highest 5h %,
    then per agent its 5h % (or week % with a `w` suffix when it has no 5h window)."""
    parts, fives = [], []
    for ag in snap.get("agents", []):
        ws = {}
        for w in ag["windows"]:  # gm: only the gemini buckets (label 5h / week)
            if primary(w):
                ws.setdefault(w["window_minutes"], w)
        if 300 in ws:
            p = ws[300]["used_percent"] or 0
            fives.append(p)
            parts.append((ag["agent"], "%d%%" % round(p)))
        elif 10080 in ws:
            parts.append((ag["agent"], "%d%%w" % round(ws[10080]["used_percent"] or 0)))
    hi = max(fives) if fives else 0
    return {"dot": ("green", "yellow", "red")[color_for(hi) - 1], "parts": parts}


def bar(pct, width):
    n = max(0, min(width, int(round((pct or 0) * width / 100.0))))
    return "█" * n + "░" * (width - n)


def seg_len(line):
    return sum(len(t) for t, _ in line)


def clip(line, width):
    out, n = [], 0
    for t, s in line:
        if n >= width:
            break
        t = t[:width - n]
        out.append((t, s))
        n += len(t)
    return out


def pad(line, width):
    line = clip(line, width)
    return line + [(" " * (width - seg_len(line)), "")]


def fit(text, n, right=False):
    text = str(text)[:n]
    return text.rjust(n) if right else text.ljust(n)


def boxed(title, right, body, width):
    """Box with title on the top border and optional text on its right."""
    inner = width - 4
    t = "─ " + title + " "
    r = (" " + right + " ─") if right else ""
    fill = max(0, width - 2 - len(t) - len(r))
    out = [[("╭", "border"), ("─ ", "border"), (title, "bold"), (" " + "─" * fill, "border"),
            (r[:-2], "bold"), (" ─" if r else "", "border"), ("╮", "border")]]
    for b in body:
        out.append([("│ ", "border")] + pad(b, inner) + [(" │", "border")])
    out.append([("╰" + "─" * (width - 2) + "╯", "border")])
    return [clip(l, width) for l in out]


def usd_text(u):
    return "unknown" if u is None else "$%.2f" % u


def quota_block(ag, width):
    a = ag["agent"]
    updated = ag.get("quota_updated_at") or max(
        (w.get("snapshot_at") for w in ag["windows"] if w.get("snapshot_at")), default=None)
    hdr = [(" %s " % ag.get("display", display(a))["name"], a)]
    if updated and updated != "-":
        hdr.append((" as of %s" % updated, "dim"))
    lines = [hdr]
    lw = min(14, max([5] + [len(w["label"]) + 1 for w in ag["windows"]]))
    barw = max(4, min(20, width - 51 - lw))
    for w in ag["windows"]:
        p = w["used_percent"] or 0
        est = "-" if w["est_full_usd"] is None else "$%.2f" % w["est_full_usd"]
        lines.append([(fit(w["label"], lw), a), ("[", ""), (bar(p, barw), bar_style(a, p)),
                      ("] ", ""), ("%5.1f%%" % p, bar_style(a, p)),
                      ("  resets in %-8s" % hm(w["resets_in_minutes"]), ""),
                      ("  est full %s" % est, "")])
    if not ag["windows"]:
        lines.append([("no quota data", "dim")])
    rc = ag.get("reset_credits")
    if isinstance(rc, dict) and (rc.get("available_count") or 0) > 0:
        exp = rc.get("expires_at")
        msg = "reset credits: %d available" % rc["available_count"]
        if exp and exp != "-":
            msg += " (expires %s)" % exp
        lines.append([(msg, "green")])
    return lines


def top_frame(snap, period, width, height):
    width, height = max(20, width), max(1, height)
    inner = width - 4
    keys = "[q] Quit  [r] Refresh  [t] Today/7d"
    ts = snap.get("generated_at_display") or snap["generated_at"]
    left = [("● ", "green"), ("watchdog", "bold"), ("  " + ts, "dim")]
    gap = width - seg_len(left) - len(keys)
    head = left + ([(" " * gap, ""), (keys, "dim")] if gap >= 2 else [])
    F = [clip(head, width), []]

    # QUOTA: side by side when each column has room, else stacked.
    qa = [ag for ag in snap["agents"] if ag["agent"] not in NO_QUOTA or ag["windows"]]
    blocks = [quota_block(ag, (inner - 2) // 2) for ag in qa]
    colw = (inner - 2) // 2
    body = []
    if len(blocks) >= 2 and colw >= 62:  # pairs side by side (cc|cx, then gm)
        blocks = [quota_block(ag, colw) for ag in qa]
        for j in range(0, len(blocks), 2):
            pair = blocks[j:j + 2]
            if j:
                body.append([])
            for i in range(max(len(x) for x in pair)):
                l = pair[0][i] if i < len(pair[0]) else []
                r = pair[1][i] if len(pair) > 1 and i < len(pair[1]) else []
                body.append(pad(l, colw) + ([("  ", "")] + r if r else []))
    else:
        blocks = [quota_block(ag, inner) for ag in qa]
        for i, b in enumerate(blocks):
            body += ([[]] if i else []) + b
    F += boxed("QUOTA", "", body, width) + [[]]

    # LAST 7 DAYS / TODAY BY AGENT/MODEL
    rows = snap["models_7d"] if period == "7d" else snap["models_today"]
    usd = snap["usd_7d"] if period == "7d" else snap["usd_today"]
    top_usd = max([r["usd"] for r in rows if r["usd"]] or [0])
    modw = max(8, min(28, inner - 24 - 1 - 26))
    room = inner - 24 - modw - 1 - 26
    barw = min(30, room - 2)
    body = []
    for r in rows:
        a = row_style(r)
        l = [(fit(display(r["agent"])["tag"], 24), a), (fit(r["model"], modw) + " ", "")]
        if barw >= 4:
            frac = (r["usd"] or 0) / top_usd * 100 if top_usd and r["usd"] is not None else 0
            l += [("[", ""), (bar(frac, barw), a), ("]", ""), (" " * (room - barw - 2), "")]
        else:
            l += [(" " * max(0, room), "")]
        l += [(fit(num(r["tokens"]), 15, True), ""), (fit(usd_text(r["usd"]), 11, True), "")]
        body.append(l)
    F += boxed("LAST 7 DAYS BY AGENT/MODEL" if period == "7d" else "TODAY BY AGENT/MODEL",
               "total $%.2f" % usd, body, width) + [[]]

    # TICKETS
    n = len({t["ticket"] for t in snap["tickets"]})
    modw = max(8, inner - 13 - 14 - 11 - 8 - 8 - 13 - 9)
    hdr = [(fit("TICKET", 13) + fit("AGENT", 14) + fit("PROVIDER", 11) + fit("MODEL", modw)
            + fit("EFFORT", 8) + fit("WEEK %", 8, True) + fit("TOKENS", 13, True) + fit("COST", 9, True), "bold")]
    body = [hdr]
    for t in snap["tickets"]:
        e = (t["effort"] or "unknown").upper()
        body.append([(fit(t["ticket"], 13), ""), (fit("[%s]" % display(t["agent"])["short"], 14), row_style(t)),
                     (fit(t["provider"], 11), PROVIDER_STYLE.get(t["provider"], "")),
                     (fit(t["model"], modw), ""), (fit(e, 8), effort_style(t["effort"])),
                     (fit(pct_text(t.get("week_pct")), 8, True), ""),
                     (fit(num(t["tokens"]), 13, True), ""),
                     (fit(usd_text(t["usd"]), 9, True), "")])
    F += boxed("TICKETS", "%d tickets" % n, body, width)
    return [clip(l, width) for l in F[:height]]


def frame_text(frame):
    return "\n".join("".join(t for t, _ in l).rstrip() for l in frame)


def top_lines(snap, period, width=160, height=200):
    """[(text, colour pair)] kept for callers that want whole lines."""
    pair = {"green": 1, "yellow": 2, "red": 3}
    return [("".join(t for t, _ in l), next((pair[s] for _, s in l if s in pair), 0))
            for l in top_frame(snap, period, width, height)]


def load_snapshot(db, pricing_path, show_3p=False):
    conn = connect(db)
    try:
        collect(conn, tap_log=DEFAULT_TAP_LOG)
        snap = snapshot(conn, load_pricing(pricing_path), show_3p=show_3p)
    finally:
        conn.close()
    trigger_cx_poll_async(db)
    return snap


def top(db, pricing_path, interval=30, show_3p=False):
    import curses

    def run(scr):
        curses.curs_set(0)
        attr = {}
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            rich = curses.COLORS >= 256
            spec = {"green": curses.COLOR_GREEN, "yellow": curses.COLOR_YELLOW,
                    "red": curses.COLOR_RED, "grey": 244 if rich else curses.COLOR_WHITE,
                    "cc": 173 if rich else curses.COLOR_RED,
                    "cx": 73 if rich else curses.COLOR_CYAN,
                    "gm": 33 if rich else curses.COLOR_BLUE,
                    "strata": 141 if rich else curses.COLOR_MAGENTA,
                    "border": 240 if rich else curses.COLOR_BLUE,
                    "dim": 250 if rich else curses.COLOR_WHITE}
            for i, (k, c) in enumerate(spec.items(), 1):
                curses.init_pair(i, c, -1)
                attr[k] = curses.color_pair(i)
        attr["bold"] = curses.A_BOLD
        scr.timeout(1000)
        period, snap, last = "7d", None, 0
        while True:
            if snap is None or time.time() - last >= interval:
                snap, last = load_snapshot(db, pricing_path, show_3p), time.time()
            scr.erase()
            h, w = scr.getmaxyx()
            for y, line in enumerate(top_frame(snap, period, w - 1, h)):
                x = 0
                for text, style in line:
                    try:
                        scr.addnstr(y, x, text, max(0, w - 1 - x), attr.get(style, 0))
                    except curses.error:
                        pass
                    x += len(text)
            scr.refresh()
            k = scr.getch()
            if k in (ord("q"), ord("Q")):
                return
            if k in (ord("r"), ord("R")):
                snap = None
            if k in (ord("t"), ord("T")):
                period = "today" if period == "7d" else "7d"
    curses.wrapper(run)


# ---------------------------------------------------------------- statusline tap

def tap(data, cmd, log_path, agent="cc"):
    """Log quota from statusline JSON, then pass identical stdin to cmd; return its stdout.
    cc: `rate_limits`.  gm (agy): `quota_buckets`; no cmd -> print nothing, because agy's
    `stack_with_default: true` already draws its own statusline."""
    try:
        d = json.loads(data.decode("utf-8"))
        key = "quota_buckets" if agent == "gm" else "rate_limits"
        q = (d.get("quota") or d.get("quota_buckets")) if agent == "gm" else d.get(key)
        if q and (agent != "gm" or gm_quota_rows(q)):
            rec = {"ts": datetime.now(timezone.utc).isoformat(), key: q}
            if agent == "gm":
                rec["agent"] = "gm"
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "a") as f:
                f.write(json.dumps(rec) + "\n")
    except Exception:
        pass
    if not cmd:
        return b""
    try:
        return subprocess.run(cmd, input=data, stdout=subprocess.PIPE, timeout=30).stdout
    except Exception:
        return b""


# ---------------------------------------------------------------- CLI

def day(s):
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=TZ)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="watchdog")
    ap.add_argument("--db", default=DEFAULT_DB)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--cc-root", default=CC_ROOT)
    c.add_argument("--cx-root", default=CX_ROOT)
    c.add_argument("--tap-log", default=DEFAULT_TAP_LOG)
    c.add_argument("--gm-root", default=GM_ROOT)
    r = sub.add_parser("report")
    r.add_argument("--pricing", default=DEFAULT_PRICING)
    r.add_argument("--since", type=day, help="YYYY-MM-DD, Asia/Taipei (default: 7 days ago)")
    r.add_argument("--until", type=day, help="YYYY-MM-DD exclusive (default: tomorrow)")
    d = sub.add_parser("record-dispatch")
    d.add_argument("--ticket", required=True)
    d.add_argument("--agent", required=True, choices=("cc", "cx", "gm"))
    d.add_argument("--model", required=True)
    d.add_argument("--label", required=True)
    d.add_argument("--cwd", required=True)
    d.add_argument("--started-at", help="ISO time (default: now)")
    d.add_argument("--provider", help="e.g. anthropic, openai, strata")
    d.add_argument("--effort", help="e.g. low, medium")
    sn = sub.add_parser("snapshot")
    sn.add_argument("--json", action="store_true", required=True)
    sn.add_argument("--pricing", default=DEFAULT_PRICING)
    sn.add_argument("--no-collect", action="store_true")
    tp = sub.add_parser("top")
    tp.add_argument("--pricing", default=DEFAULT_PRICING)
    tp.add_argument("--interval", type=int, default=30)
    tp.add_argument("--once", action="store_true", help="print one plain-text frame and exit")
    tp.add_argument("--width", type=int, default=160)
    tp.add_argument("--height", type=int, default=45)
    tp.add_argument("--period", choices=("7d", "today"), default="7d")
    tp.add_argument("--snapshot", help="render this snapshot JSON file (no collect)")
    tp.add_argument("--show-3p", action="store_true",
                    help="also show agy 3p-* quota buckets (hidden by default)")
    t = sub.add_parser("statusline-tap")
    t.add_argument("--log", default=DEFAULT_TAP_LOG)
    t.add_argument("--agent", choices=("cc", "gm"), default="cc",
                   help="cc: Claude Code rate_limits; gm: agy quota_buckets")
    t.add_argument("original", nargs="*",
                   help="original command (cc default vibe-island-statusline; gm default none)")
    pc = sub.add_parser("poll-cx")
    pc.add_argument("--force", action="store_true")
    pc.add_argument("--timeout", type=float, default=CX_POLL_TIMEOUT)
    pc.add_argument("--interval", type=float, default=CX_POLL_INTERVAL)
    pc.add_argument("--now", type=float, default=None)
    pc.add_argument("--codex-bin", default=None)
    a = ap.parse_args(argv)

    if a.cmd == "statusline-tap":
        try:
            data = sys.stdin.buffer.read()
            cmd = a.original or ([] if a.agent == "gm" else [DEFAULT_ORIGINAL])
            sys.stdout.buffer.write(tap(data, cmd, a.log, a.agent))
            sys.stdout.buffer.flush()
        except Exception:
            pass
        return 0
    if a.cmd == "top":
        if a.once:
            if a.snapshot:
                with open(a.snapshot) as f:
                    snap = json.load(f)
            else:
                snap = load_snapshot(a.db, a.pricing, a.show_3p)
            if not a.show_3p:
                hide_3p(snap)
            print(frame_text(top_frame(snap, a.period, a.width, a.height)))
        else:
            top(a.db, a.pricing, a.interval, a.show_3p)
        return 0
    conn = connect(a.db)
    if a.cmd == "poll-cx":
        ok = poll_cx_quota(conn, codex_bin=a.codex_bin, now=a.now,
                           timeout=a.timeout, interval=a.interval, force=a.force)
        conn.close()
        return 0 if ok else 1
    if a.cmd == "snapshot":
        if not a.no_collect:
            collect(conn, tap_log=DEFAULT_TAP_LOG)
            trigger_cx_poll_async(a.db)
        print(json.dumps(snapshot(conn, load_pricing(a.pricing)), ensure_ascii=False))
    elif a.cmd == "collect":
        t0 = time.time()
        added = collect(conn, a.cc_root, a.cx_root, a.tap_log, a.gm_root)
        n = conn.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
        print("collect: +%d usage rows (total %d) in %.1fs" % (added, n, time.time() - t0))
    elif a.cmd == "report":
        today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        until = a.until or today + timedelta(days=1)
        since = a.since or until - timedelta(days=7)
        report(conn, load_pricing(a.pricing), since, until)
    elif a.cmd == "record-dispatch":
        st = parse_ts(a.started_at) if a.started_at else time.time()
        conn.execute("INSERT INTO dispatch(ticket, agent, model, label, cwd, started_at,"
                     " provider, effort) VALUES(?,?,?,?,?,?,?,?)",
                     (a.ticket, a.agent, a.model, a.label, os.path.abspath(a.cwd), st,
                      a.provider, a.effort))
        conn.commit()
        print("recorded %s %s %s at %s" % (a.ticket, a.agent, a.cwd, fmt_ts(st)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
