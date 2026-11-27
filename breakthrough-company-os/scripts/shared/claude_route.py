#!/usr/bin/env python3
"""claude_route.py: the API key switch of this computer.

WHAT IT IS
    Every resident machine on this computer (the Remote Port, the Watcher, later the Gate bots)
    runs `claude -p`. By default, and while this switch is off, that runs on the Claude
    subscription login the computer already has, exactly as before. Turned on, every run uses the
    company's own Claude Console API key instead, kept in one login Keychain item that the owner
    types at the Terminal `security` prompt (never in a chat, a file, a log or a command line).
    Claude Code fetches it itself through an `apiKeyHelper` that each machine's prepare-schedule
    writes into that machine's own Claude settings file; the key never enters an environment.

    A run is refused, before the model is asked anything, when it comes up on the other route:
    a subscription login with the switch on, a key with it off. Each run's cost, from Claude
    Code's own result line, is added to this month's file on both routes.

    This file says nothing about whether either route is allowed by Anthropic's terms; it only
    says how each one runs.

VERBS
    status     Which route this computer is on, whether the key's Keychain item is there (its
               value is never read), what blocks a run, this month's cost, and each machine.
    on         Turn the switch on. Refused until the Keychain item is there.
    off        Turn it off (the default). The Keychain item stays; delete it yourself.

    python3 claude_route.py status
    python3 claude_route.py on
    python3 claude_route.py off

    --security-bin PATH (every verb) names the program that answers for the key's item, the same
    one each machine on this computer was configured with. Leave it out on an ordinary Mac
    (/usr/bin/security, the login Keychain). On the company computer pass its fixed key reader,
    /Library/BreakthroughCompanyOS/fixed/keyfile-security, whose items are key files: the
    apiKeyHelper each prepare-schedule writes names that same program.

    After on or off: on this computer, run prepare-schedule and then check for every machine
    (the lines are printed). Until then each daemon holds its messages and says why.

EXIT
    0 ok · 2 refused, or something blocks a run (status) · 7 the key's Keychain item is not there.
    Every FAILED line is followed by a Next: line. Nothing here reads stdin.

The rules live in claude-route.json beside this file, shared with the daemons' claude-route.mjs.
"""
import argparse
import datetime
import glob
import json
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "claude-route.json")) as _fh:
    RULES = json.load(_fh)
SUBSCRIPTION, API_KEY = "subscription", "api-key"
EXIT_OK, EXIT_CONFIG, EXIT_LOGIN = 0, 2, 7


def home_dir(home=None):
    return home or os.path.expanduser("~")


def route_dir(home=None):
    return os.path.join(home_dir(home), RULES["dir"])


def read_route(home=None):
    """{name, api_key, file, dir, cost_dir, unreadable}. A file that exists and does not parse is
    `unreadable`, never read as off."""
    d = route_dir(home)
    f = os.path.join(d, RULES["route_file"])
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
    return {"name": API_KEY if on else SUBSCRIPTION, "api_key": on, "file": f, "dir": d,
            "cost_dir": os.path.join(d, RULES["cost_dir"]), "unreadable": unreadable}


def keychain_item():
    return RULES["keychain"]["service"], RULES["keychain"]["account"]


def helper_command(security_bin=None):
    service, account = keychain_item()
    return "%s find-generic-password -s %s -a %s -w" % (shlex.quote(security_bin or RULES["security_bin"]),
                                                       shlex.quote(service), shlex.quote(account))


def expected_source(route):
    return RULES["api_key_source"][route["name"]]


def type_key_line():
    return "security add-generic-password -U -s %s -a %s -w" % keychain_item()


def strip_key_env(env):
    for k in list(env):
        if k in RULES["key_env"] or k.startswith(RULES["key_env_prefix"]):
            env.pop(k)
    return env


def key_present(security_bin=None, env=None):
    """The item is there. No -w: macOS prints its attributes, never its value."""
    service, account = keychain_item()
    try:
        p = subprocess.run([security_bin or RULES["security_bin"], "find-generic-password", "-s", service, "-a", account],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0


def settings_problem(settings, route, security_bin=None):
    s = settings if isinstance(settings, dict) else {}
    keys = [k for k in (s.get("env") or {}) if k in RULES["key_env"]]
    if keys:
        return "the machine's Claude settings set %s" % ", ".join(keys)
    if route["api_key"] and s.get("apiKeyHelper") != helper_command(security_bin):
        return "the switch is on but the machine's Claude settings do not hand Claude the key"
    if not route["api_key"] and "apiKeyHelper" in s:
        return "the switch is off but the machine's Claude settings still hand Claude a key"
    return None


def user_settings_problems(route, home=None):
    """His own Claude settings, as names only: a key variable in an env block, or an apiKeyHelper
    that would take over while the switch is off."""
    out = []
    for rel in RULES["user_settings"]:
        try:
            with open(os.path.join(home_dir(home), rel)) as fh:
                s = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(s, dict):
            continue
        keys = [k for k in (s.get("env") or {}) if k in RULES["key_env"]]
        if keys:
            out.append("~/%s sets %s" % (rel, ", ".join(keys)))
        if not route["api_key"] and "apiKeyHelper" in s:
            out.append("~/%s sets apiKeyHelper" % rel)
    return out


def with_helper(settings, route, security_bin=None):
    """A machine's settings with the helper added when the switch is on (prepare-schedule)."""
    s = dict(settings)
    if route["api_key"]:
        s["apiKeyHelper"] = helper_command(security_bin)
    return s


def problems(route, settings=None, security_bin=None, home=None, env=None, check_settings=True):
    """Everything that would put a run on the wrong route, as (code, why, next), first one first."""
    out = []
    if route["unreadable"]:
        out.append(("route-file", "the API key switch file %s cannot be read" % route["file"],
                    "python3 %s off (or on) writes it again" % shlex.quote(os.path.abspath(__file__))))
        return out
    user = user_settings_problems(route, home)
    if user:
        out.append(("user-settings", "%s, which would decide the Claude login instead of the switch" % "; ".join(user),
                    "remove those entries from your Claude settings, then check again"))
    if check_settings:
        own = settings_problem(settings, route, security_bin)
        if own:
            out.append(("settings", own, "run prepare-schedule again, then check"))
    if route["api_key"] and not key_present(security_bin, env):
        out.append(("no-key", "the switch is on but the login Keychain has no item %s / %s" % keychain_item(),
                    "type the key in Terminal (it asks for it; paste it there, never into a chat): %s" % type_key_line()))
    return out


def describe(route, security_bin=None, env=None):
    """One line for configure and check: which route, and (switch on) that the key is there."""
    if route["unreadable"]:
        return "Claude route: unknown (the switch file %s cannot be read)" % route["file"]
    if not route["api_key"]:
        return "Claude route: this computer's Claude subscription login (the API key switch is off)"
    there = key_present(security_bin, env)
    return "Claude route: the company's API key, Keychain item %s / %s (switch on); the item is %s (its value was not read)" % (
        keychain_item() + ("there" if there else "NOT there",))


def month_of(at=None):
    return (at or datetime.datetime.now()).strftime("%Y-%m")


def record_cost(route, by, usd, model=None, at=None):
    """One line in <dir>/claude-cost/YYYY-MM.jsonl. Never raises."""
    try:
        os.makedirs(route["cost_dir"], mode=0o700, exist_ok=True)
        at = at or datetime.datetime.now().astimezone()
        line = {"at": at.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", "by": by,
                "route": route["name"], "usd": usd if isinstance(usd, (int, float)) and not isinstance(usd, bool) else None,
                "model": model}
        fd = os.open(os.path.join(route["cost_dir"], "%s.jsonl" % month_of(at.replace(tzinfo=None) if at.tzinfo else at)),
                     os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError:
        pass


def record_stream_cost(route, by, text, model=None):
    """The cost from a stream-json or json run's result line, recorded once."""
    usd = None
    seen = False
    for line in (text or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "result":
            seen = True
            usd = ev.get("total_cost_usd")
    if seen:
        record_cost(route, by, usd, model)


def rate_limit_reading(ev, at=None):
    """One rate_limit_event -> the reading kept on disk, or None when
    the line is not one. Only the fields claude-route.json's rate_limit block names; a window the
    event does not carry is left out, never zero; no account, uuid or session id is ever kept."""
    rl = RULES["rate_limit"]
    if not isinstance(ev, dict) or ev.get("type") != rl["event_type"] or not isinstance(ev.get(rl["info_key"]), dict):
        return None
    info = ev[rl["info_key"]]
    out = {"from": rl["event_type"], "at": (at or datetime.datetime.now().astimezone()).isoformat(timespec="seconds")}
    for k in rl["info_fields"]:
        if k in info and info[k] is not None:
            out[k] = info[k]
    wins = {}
    for name, w in (info.get(rl["windows_key"]) or {}).items():
        if isinstance(w, dict):
            kept = {k: w[k] for k in rl["window_fields"] if k in w and w[k] is not None}
            if kept:
                wins[str(name)] = kept
    out["windows"] = wins
    return out


def _epoch(at):
    try:
        return datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def record_rate_limit(route, reading):
    """Write the reading to <dir>/claude-usage.json (0644, atomically), unless the file already holds a
    newer one: two programs of one user both write here, and the newest event wins. Never raises."""
    if not reading or not route.get("dir"):
        return False
    path = os.path.join(route["dir"], RULES["rate_limit"]["file"])
    try:
        os.makedirs(route["dir"], mode=0o700, exist_ok=True)
        try:
            with open(path) as fh:
                old = json.load(fh)
        except (OSError, ValueError):
            old = None
        new_t, old_t = _epoch(reading.get("at")), _epoch((old or {}).get("at")) if isinstance(old, dict) else None
        if old_t is not None and new_t is not None and old_t > new_t:
            return False
        tmp = "%s.tmp-%d" % (path, os.getpid())
        with open(tmp, "w") as fh:
            json.dump(reading, fh)
            fh.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def record_stream_rate_limit(route, text):
    """The newest rate_limit_event of a stream-json run's output, recorded (record_rate_limit). A run
    with no such line records nothing."""
    newest = None
    for line in (text or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        r = rate_limit_reading(ev)
        if r:
            newest = r
    return record_rate_limit(route, newest) if newest else False


def month_spend(home=None, month=None):
    m = month or month_of()
    out = {"month": m, "routes": {}}
    try:
        with open(os.path.join(route_dir(home), RULES["cost_dir"], "%s.jsonl" % m)) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for l in lines:
        try:
            x = json.loads(l)
        except ValueError:
            continue
        r = out["routes"].setdefault(x.get("route") or "?", {"usd": 0.0, "runs": 0, "unknown": 0})
        r["runs"] += 1
        if isinstance(x.get("usd"), (int, float)):
            r["usd"] = round(r["usd"] + x["usd"], 6)
        else:
            r["unknown"] += 1
    return out


# [the machines on this computer, for the lines after a switch]

def machines(home=None):
    base = route_dir(home)
    out = []
    for cfg_path in sorted(glob.glob(os.path.join(base, "remote-port", "*", "config.json"))):
        out.append(("remote-port", os.path.dirname(cfg_path)))
    if os.path.exists(os.path.join(base, "watcher", "config.json")):
        out.append(("watcher", os.path.join(base, "watcher")))
    if os.path.exists(os.path.join(base, "auditor", "config.json")):
        out.append(("auditor", os.path.join(base, "auditor")))
    return out


def machine_lines(home=None):
    scripts = os.path.normpath(os.path.join(HERE, ".."))
    lines = []
    for kind, h in machines(home):
        py = os.path.join(scripts, kind, {"remote-port": "remote_port.py", "watcher": "watcher.py", "auditor": "auditor.py"}[kind])
        for verb in ("prepare-schedule", "check"):
            lines.append("  python3 %s %s --home %s" % (shlex.quote(py), verb, shlex.quote(h)))
    return lines


def write_route(route, on, by):
    os.makedirs(route["dir"], mode=0o700, exist_ok=True)
    tmp = route["file"] + ".tmp-%d" % os.getpid()
    with open(tmp, "w") as fh:
        json.dump({"api_key": bool(on), "set_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "by": by}, fh)
        fh.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, route["file"])


# [verbs]

def verb_status(args):
    route = read_route()
    print(describe(route, args.security_bin))
    if not route["api_key"]:
        print("Keychain item %s / %s: %s (not used while the switch is off)" % (keychain_item() + (
            "there" if key_present(args.security_bin) else "not there",)))
    spend = month_spend()
    if spend["routes"]:
        for name, r in sorted(spend["routes"].items()):
            print("Cost in %s, %s route: US$%.4f over %d run%s%s" % (spend["month"], name, r["usd"], r["runs"], "" if r["runs"] == 1 else "s",
                                                                    ", %d with no cost line" % r["unknown"] if r["unknown"] else ""))
    else:
        print("Cost in %s: no run recorded yet" % spend["month"])
    bad = [p for p in problems(route, security_bin=args.security_bin, check_settings=False)]
    for kind, h in machines():
        s = None
        try:
            with open(os.path.join(h, "claude-settings.json")) as fh:
                s = json.load(fh)
        except (OSError, ValueError):
            print("%s (%s): not prepared yet" % (kind, h))
            continue
        why = settings_problem(s, route, (read_cfg(h) or {}).get("security_bin"))
        print("%s (%s): %s" % (kind, h, "settings match the switch" if not why else "%s; run prepare-schedule and check" % why))
        if why:
            bad.append(("settings", "%s: %s" % (kind, why), "run prepare-schedule and check for it"))
    if bad:
        code = EXIT_LOGIN if bad[0][0] == "no-key" else EXIT_CONFIG
        return code, "FAILED: %s." % bad[0][1], bad[0][2]
    return EXIT_OK, "OK: %s route." % route["name"], None


def read_cfg(h):
    try:
        with open(os.path.join(h, "config.json")) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def verb_on(args):
    route = read_route()
    if not key_present(args.security_bin):
        return EXIT_LOGIN, "FAILED: the login Keychain has no item %s / %s for the company's Claude API key." % keychain_item(), \
            "make a key in Claude Console (console.anthropic.com > API keys), set a monthly spend limit there, then type it in " \
            "Terminal (it asks for the key; paste it there, never into a chat): %s" % type_key_line()
    user = user_settings_problems(dict(route, api_key=True, name=API_KEY))
    if user:
        return EXIT_CONFIG, "FAILED: %s." % "; ".join(user), "remove those entries from your Claude settings first, then turn the switch on."
    write_route(route, True, "claude_route.py on")
    print("The switch is on. Every machine on this computer holds its messages until its settings carry the key.")
    lines = machine_lines()
    if lines:
        print("For each machine, in this order:")
        for l in lines:
            print(l)
    return EXIT_OK, "ON: Claude runs on the company's API key on this computer.", \
        "run the lines above" if lines else "install a machine; its prepare-schedule writes the key's helper"


def verb_off(args):
    route = read_route()
    write_route(route, False, "claude_route.py off")
    print("The switch is off: Claude runs on this computer's subscription login again.")
    print("Left on purpose: the Keychain item %s / %s. Delete it yourself if you want (Keychain Access app, search %s),"
          " and revoke the key in Claude Console." % (keychain_item() + (keychain_item()[1],)))
    lines = machine_lines()
    if lines:
        print("For each machine, in this order:")
        for l in lines:
            print(l)
    return EXIT_OK, "OFF: Claude runs on the subscription login on this computer.", "run the lines above" if lines else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="The API key switch of this computer: status, on, off.")
    sub = ap.add_subparsers(dest="verb", required=True)
    for verb in ("status", "on", "off"):
        sub.add_parser(verb).add_argument(
            "--security-bin", metavar="PATH",
            help="the program that answers for the key's item, as each machine on this computer is configured "
                 "(default /usr/bin/security; on the company computer, its fixed keyfile-security)")
    args = ap.parse_args(argv)
    fn = {"status": verb_status, "on": verb_on, "off": verb_off}[args.verb]
    code, line, nxt = fn(args)
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    return code


if __name__ == "__main__":
    sys.exit(main())
