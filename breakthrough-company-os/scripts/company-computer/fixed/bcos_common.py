"""What every program on the company computer shares.

The company computer's layout lives in one file, machine.json, beside the fixed/ folder. The
company machine admin account writes it at install; it is owned by root, so neither the bot user
nor the maintenance account can change what a fixed script acts on. Every path a program here
opens and every system command it runs comes from that file, never from the environment or the
command line, which is also how dev/company-computer-accept.py points the same code at a
throwaway folder and stand-in commands.

Nothing here reads a key. The key files belong to the bot user; only keyfile-security,
run as the bot user, opens one.
"""
import datetime
import hashlib
import json
import os
import re
import subprocess
import unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
LAYOUT_VERSION = 1

# The slug rule of the registry contract's pipe_keychain block (ASCII, a short hash appended when
# a character had to be dropped). Repeated here so a fixed script never imports the bot's code.
SLUG = {"replace": r"[^a-z0-9]+", "with": "-", "strip": "-", "hash_when": r"[^\u0000-\u007f]", "hex": 6}

# Settings the maintenance account may change (one settings file that holds no key): numbers only, each in
# a range, so the file can never name a path, a command or a key. The usage warning line is fixed at 80%
# (WARN_AT_PERCENT), never a setting.
WARN_AT_PERCENT = 80
SETTINGS = {
    "key_monthly_limit_usd": (0, 0, 1000000),  # the API key route only: the Console spend limit, typed by the owner
    "gate_bot_messages_per_person_hour": (30, 1, 1000),  # what one person may send each Gate bot in an hour
    "gate_bot_breaker_failures": (5, 1, 100),            # this many failed model runs ...
    "gate_bot_breaker_minutes": (10, 1, 240),            # ... in this many minutes stop a Gate bot's model runs
}
# Settings an older install wrote that nothing reads any more, ignored without a note:
# the old usage program's two, the heartbeat interval, which never reached the
# LaunchDaemon from here (it is the kit's now, company_computer.py --heartbeat-every), and the usage
# warning line, fixed at 80% now.
RETIRED_SETTINGS = ("usage_every_minutes", "usage_stale_minutes", "heartbeat_every_seconds", "warn_at_percent")


# The Claude route switch: one switch file per OS user, {"api_key": true|false},
# absent means the subscription, a file that does not parse fails closed; one cost line per run in
# claude-cost/YYYY-MM.jsonl (local month), {at, by, route, usd, model}. On this computer the user is
# the bot user, so both live under its home. The rules are read from the switch's own claude-route.json,
# never copied: the kit installs that file into fixed/ beside this one (root-owned, so the bot user
# cannot change what a fixed script reads), and in the repo it is read from scripts/shared/.
ROUTE_RULES_FILE = "claude-route.json"


def _route_rules():
    for f in (os.path.join(HERE, ROUTE_RULES_FILE), os.path.join(HERE, "..", "..", "shared", ROUTE_RULES_FILE)):
        if os.path.isfile(f):
            with open(f) as fh:
                return json.load(fh)
    raise RuntimeError("%s is missing beside the fixed scripts; install the kit again" % ROUTE_RULES_FILE)


RULES = _route_rules()
ROUTE = {"dir": RULES["dir"], "route_file": RULES["route_file"], "cost_dir": RULES["cost_dir"],
         "keychain": (RULES["keychain"]["service"], RULES["keychain"]["account"])}
# Every variable that bills or reroutes Claude Code (the switch's key_env and its prefix), dropped
# before any claude starts here. One more on this computer only: CLAUDE_CODE_OAUTH_TOKEN, because
# claude-bot hands the bots' setup-token in itself.
KEY_ENV = tuple(RULES["key_env"]) + ("CLAUDE_CODE_OAUTH_TOKEN",)
KEY_ENV_PREFIX = RULES["key_env_prefix"]


def strip_key_env(env):
    return {k: v for k, v in env.items() if k not in KEY_ENV and not k.startswith(KEY_ENV_PREFIX)}


def read_route(lay):
    """The bot user's route switch -> {name, api_key, unreadable, file, cost_dir}."""
    d = os.path.join(lay["homes"]["bot"], ROUTE["dir"])
    f = os.path.join(d, ROUTE["route_file"])
    raw, unreadable = None, False
    try:
        with open(f) as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        unreadable = True
    if raw is not None and (not isinstance(raw, dict) or not isinstance(raw.get("api_key"), bool)):
        unreadable = True
    on = (not unreadable) and raw is not None and raw.get("api_key") is True
    return {"name": "api-key" if on else "subscription", "api_key": on, "unreadable": unreadable, "file": f,
            "cost_dir": os.path.join(d, ROUTE["cost_dir"])}


def month_spend(route, month=None):
    """This local month's cost lines -> (usd on the api-key route, runs, runs with no cost)."""
    m = month or datetime.datetime.now().strftime("%Y-%m")
    usd, runs, unknown = 0.0, 0, 0
    try:
        with open(os.path.join(route["cost_dir"], "%s.jsonl" % m)) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return usd, runs, unknown
    for line in lines:
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if not isinstance(x, dict) or x.get("route") != "api-key":
            continue
        runs += 1
        if isinstance(x.get("usd"), (int, float)) and not isinstance(x.get("usd"), bool):
            usd += float(x["usd"])
        else:
            unknown += 1
    return round(usd, 6), runs, unknown


# The subscription's usage is the newest rate_limit_event
# a bot's own Claude run saw. Every program here that runs Claude keeps it in the bot user's route
# folder (shared/claude_route.py and claude-route.mjs, record_rate_limit); login-probe, which runs
# as root and never writes in the bot user's home, keeps its own in the state folder. The fields
# are claude-route.json's rate_limit block, read here as everywhere, never copied.
RATE = RULES["rate_limit"]


def reading_paths(lay):
    return [os.path.join(lay["homes"]["bot"], ROUTE["dir"], RATE["file"]), os.path.join(lay["paths"]["state"], RATE["file"])]


def epoch_of(at):
    t = parse_iso(str(at).replace("Z", "+00:00")) if at else None
    return t.timestamp() if t and t.tzinfo else None


def newest_reading(lay):
    """The newest usage reading on this computer, or None when no run has seen one yet."""
    best = None
    for p in reading_paths(lay):
        r = read_json(p, None)
        if isinstance(r, dict) and r.get("from") == RATE["event_type"] and epoch_of(r.get("at")) is not None:
            if best is None or epoch_of(r["at"]) > epoch_of(best["at"]):
                best = r
    return best


def reading_from_stream(text, at=None):
    """The newest rate_limit_event of a stream-json run's output, as the kept reading, or None. The
    same rule as claude_route.rate_limit_reading: only the named fields, a missing window left out."""
    newest = None
    for line in (text or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        info = ev.get(RATE["info_key"]) if isinstance(ev, dict) and ev.get("type") == RATE["event_type"] else None
        if not isinstance(info, dict):
            continue
        r = {"from": RATE["event_type"], "at": iso(at)}
        r.update({k: info[k] for k in RATE["info_fields"] if info.get(k) is not None})
        wins = {}
        for name, w in (info.get(RATE["windows_key"]) or {}).items():
            kept = {k: w[k] for k in RATE["window_fields"] if isinstance(w, dict) and w.get(k) is not None}
            if kept:
                wins[str(name)] = kept
        r["windows"] = wins
        newest = r
    return newest


class Stop(Exception):
    def __init__(self, code, line, nxt=None):
        Exception.__init__(self, line)
        self.code, self.line, self.nxt = code, line, nxt


def now():
    return datetime.datetime.now().astimezone()


def iso(t=None):
    return (t or now()).isoformat(timespec="seconds")


def parse_iso(text):
    try:
        return datetime.datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def slug_of(name, empty="computer"):
    norm = unicodedata.normalize("NFC", " ".join(str(name).split()).lower())
    slug = re.sub(SLUG["replace"], SLUG["with"], norm).strip(SLUG["strip"]) or empty
    if re.search(SLUG["hash_when"], norm):
        slug += "-" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:SLUG["hex"]]
    return slug


def layout_path():
    """machine.json sits beside the fixed/ folder these programs were installed into; it is never
    taken from the environment or the command line."""
    return os.path.join(os.path.dirname(HERE), "machine.json")


def load_layout(path=None):
    path = path or layout_path()
    if not os.path.exists(path):
        raise Stop(2, "FAILED: there is no machine.json at %s: this computer has not been set up." % path,
                   "the company machine admin account runs the install kit (references/set-up-the-company-computer.md).")
    with open(path) as fh:
        lay = json.load(fh)
    if lay.get("layout_version") != LAYOUT_VERSION:
        raise Stop(2, "FAILED: machine.json at %s is not a layout this code reads (version %r)."
                   % (path, lay.get("layout_version")), "install the kit of the same repo version again.")
    lay["_path"] = path
    return lay


def read_json(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, data, mode=0o644):
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def settings(lay):
    """The maintenance account's settings file, each value checked; a bad or missing value falls back
    to its default and is named, so a typo never stops a bot."""
    raw = read_json(lay["paths"]["settings"], {}) or {}
    out, notes = {}, []
    for key, (default, lo, hi) in SETTINGS.items():
        v = raw.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            notes.append("%s=%r is not a number from %s to %s; using %s" % (key, v, lo, hi, default))
            v = default
        out[key] = v
    extra = sorted(set(raw) - set(SETTINGS) - set(RETIRED_SETTINGS))
    if extra:
        notes.append("ignored unknown setting(s): %s" % ", ".join(extra))
    return out, notes


def run(argv, timeout=60, env=None, stdin=None, cwd=None):
    """(exit code, stdout, stderr). Never raises for a command that ran; a command that could not
    start or ran out of time comes back as exit 127 or 124 with the reason in stderr."""
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=env,
                           input=stdin, cwd=cwd, stdin=None if stdin is not None else subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "did not answer within %d seconds" % timeout
    except OSError as exc:
        return 127, "", "could not be started: %s" % exc


SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")


def tool_path(lay):
    """The PATH every LaunchDaemon here runs with: the folders of the kit's lark-cli, node and
    claude first, then the system's. A claude or lark-cli installed by npm is a node script
    (`#!/usr/bin/env node`), so with the system folders alone it cannot find node. lark-cli's folder
    leads, so a bare `lark-cli` is the kit's own, never another copy beside node."""
    dirs = []
    for b in (lay.get("lark_cli"), lay.get("node"), (lay.get("claude") or {}).get("bin")):
        d = os.path.dirname(b) if b and os.sep in b else ""
        if d and d not in dirs:
            dirs.append(d)
    return ":".join(dirs + [d for d in SYSTEM_PATH if d not in dirs])


# A machine's job as launchd runs it: the keys write-install takes from the plist its prepare-schedule wrote,
# and the one rule that turns that plist into the LaunchDaemon (company_computer.py add-machine writes it;
# bcos-fixed apply-update compares it, so a new version that changes how a machine starts is never called
# taken while its LaunchDaemon still starts it the old way).
JOB_KEYS = ("Label", "ProgramArguments", "WorkingDirectory", "StandardOutPath", "StandardErrorPath", "RunAtLoad",
            "KeepAlive", "ThrottleInterval", "StartInterval", "StartCalendarInterval", "WatchPaths", "ProcessType",
            "EnvironmentVariables")
# Never part of the comparison: what the kit sets itself, and what a prepare copies from the environment of whoever
# ran it (LANG comes from the admin's Terminal at setup and from the Super Admin's own Mac through ssh later).
KIT_ENV = ("MSB_BACKUP_RERUN", "LANG")


def daemon_plist(agent, lay):
    """A prepared LaunchAgent plist -> the same job as a LaunchDaemon under the bot user."""
    bot, home = lay["users"]["bot"], lay["homes"]["bot"]
    d = {k: agent[k] for k in JOB_KEYS if k in agent}
    env = dict(d.get("EnvironmentVariables") or {})
    env.update(HOME=home, USER=bot, LOGNAME=bot)
    # the kit's node, claude and lark-cli folders first, then whatever the schedule had.
    tools = tool_path(lay).split(":")
    env["PATH"] = ":".join(tools + [x for x in str(env.get("PATH") or "").split(":") if x and x not in tools])
    # whatever a machine writes (a backup copy, a log) is the bot user's alone
    d.update(UserName=bot, GroupName=lay["users"].get("bot_group", "staff"), InitGroups=True, EnvironmentVariables=env, Umask=0o077)
    return d


def job_of(d):
    """The part of a LaunchDaemon a machine's prepare decides: its JOB_KEYS but the Label (the kit names it),
    and its environment without the kit's own lines."""
    out = {k: d.get(k) for k in JOB_KEYS if k != "Label"}
    out["EnvironmentVariables"] = {k: v for k, v in (d.get("EnvironmentVariables") or {}).items() if k not in KIT_ENV}
    return out


def as_user(lay, user, argv, timeout=120, stdin=None):
    """Run argv as `user` (the bot user, or the maintenance account in a check), from a root fixed script."""
    pre = [x.replace("{user}", user) for x in lay["bins"]["run_as"]]
    return run(pre + list(argv), timeout=timeout, stdin=stdin)


# The heartbeat's LaunchDaemon (written by company_computer.py write-install). login-probe asks it for one
# beat; accept stops and starts it for the alarm test.
HEARTBEAT_LABEL = "com.breakthrough-company-os.heartbeat"
# A machine that stopped itself and waits for a person writes this in its own state/status.json (its park
# record), and its `status` then says FAILED with the reason (support_bot.py, auditor.py, watcher.py,
# gate_bot.py). Such a machine is never "starting".
PARK_STATES = ("parked", "exited")


def heartbeat_every(lay):
    """The heartbeat's interval in seconds, as the kit wrote it into machine.json, else 60."""
    v = lay.get("heartbeat_every")
    return v if isinstance(v, int) and not isinstance(v, bool) and 30 <= v <= 3600 else 60


def park_record(m):
    """The machine's own park record (its status.json when it says parked), or None."""
    st = read_json(os.path.join(m.get("home") or "", "state", "status.json"), None)
    return st if isinstance(st, dict) and st.get("state") in PARK_STATES else None


def own_status(lay, m, as_bot=True, timeout=90):
    """A machine's own `status` (its machine entry's), read one way for every reader here: accept's restart line, the heartbeat's Running and Stopped, and self-check.
    `as_bot`: run it as the bot user (from a root script); the heartbeat already is the bot user.
    -> {code, working, said, next, parked}. `working`: exit 0, or 5 (not run yet) for a Pipe or the
    Auditor. `said`: its own result line when it is not working. `parked`: its park record says so."""
    if as_bot:
        code, so, se = as_user(lay, lay["users"]["bot"], m["status"], timeout=timeout)
    else:
        code, so, se = run(m["status"], timeout=timeout)
    working = code == 0 or (code == 5 and m.get("kind") in ("pipe", "auditor"))
    said = nxt = None
    if not working:
        said = (first_line(so) or (((so or se) or "").strip().splitlines() or ["no answer"])[-1]).strip()[:200]
        for line in (so or "").splitlines():
            if line.startswith("Next: "):
                nxt = line[len("Next: "):].strip()
    return {"code": code, "working": working, "said": said, "next": nxt,
            "parked": (not working) and park_record(m) is not None}


def last_good_of(text):
    """The `Last good ...: <when>` line a machine's own status prints (a Pipe's run, the backup's copy), or None."""
    for line in (text or "").splitlines():
        m = re.match(r"^\s*Last good [a-z ]+:\s*(.+?)\s*$", line)
        if m and m.group(1) not in ("never", "none yet"):
            return m.group(1)
    return None


def machine_view(m, s, scheduled, text="", every=None, due=None, paused=False, at=None):
    """One machine as the dashboard shows it, from its own status (own_status's reading `s` and its output
    `text`). -> {name, kind, state, words, last_good, next_due, last_activity}. state: running (a daemon
    whose status says it works), idle (a scheduled machine between runs: its last good run and when it is
    next due), failed (its status says not working, or a scheduled one is overdue), paused (bcos-fixed pause).
    `every`: a scheduled machine's interval in seconds; `due`: the backup's --if-due hours."""
    out = {"name": m.get("name"), "kind": m.get("kind"), "state": None, "words": None, "last_good": None,
           "next_due": None, "last_activity": None}
    if paused:
        out.update(state="paused", words="paused by bcos-fixed pause")
        return out
    out["last_good"] = last_good_of(text)
    for line in (text or "").splitlines():
        if line.startswith("Last run: "):
            out["last_activity"] = line[len("Last run: "):].strip()[:200]
    if not s["working"]:
        out.update(state="failed", words=reason_of(s["said"]) or "its status gave no reason")
        return out
    if not scheduled:
        # a daemon's status may answer OK and still say its daemon is not running (its beat stopped): that is down
        down = next((x.strip() for x in (text or "").splitlines() if "not running" in x), None)
        out.update(state="failed" if down else "running", words=("down: %s" % down)[:200] if down else "running")
        return out
    out.update(state="idle", words="idle")
    hours = None
    try:
        hours = float(due) if due is not None else (float(every) / 3600 if every else None)
    except (TypeError, ValueError):
        hours = None
    good = parse_iso(str(out["last_good"]).replace("Z", "+00:00")) if out["last_good"] else None
    if hours and good and good.tzinfo:
        nxt = good + datetime.timedelta(hours=hours)
        out["next_due"] = iso(nxt)
        # overdue: past its due time by more than two of its own tries (two hours at least)
        grace = max(2 * float(every or 0), 7200)
        if ((at or now()) - nxt).total_seconds() > grace:
            out.update(state="failed", words="overdue: its last good run was %s, due again by %s" % (out["last_good"], out["next_due"]))
    return out


def reason_of(said):
    """The reason in a machine's own result line, without its 'FAILED: ' and its full stop."""
    s = re.sub(r"^\s*FAILED:\s*", "", str(said or ""))
    return s.strip().rstrip(".").strip()


def machine_by_name(lay, name):
    want = " ".join(str(name).split()).lower()
    hits = [m for m in lay.get("machines", []) if m["name"].lower() == want or m["label"] == name]
    if not hits:
        raise Stop(2, "FAILED: no machine named %r on this computer." % name,
                   "see the names with: sudo bcos-fixed status")
    return hits[0]


def first_line(text, prefixes=("FAILED", "BACKED UP", "READ BACK", "SKIPPED", "NOTHING", "OK", "UP TO DATE", "COPIED",
                                "LAST RUN", "NO RUN", "NOT STARTED")):
    for line in (text or "").splitlines():
        if line.strip().startswith(prefixes):
            return line.strip()
    return ""
