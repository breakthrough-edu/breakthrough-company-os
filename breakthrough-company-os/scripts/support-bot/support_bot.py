#!/usr/bin/env python3
"""The Support bot on this computer: configure, check, schedule, status, remove.

One Support bot per company (registry-schema support_bot_keychain: register-machine refuses a
second), with its own Lark app. No model: it runs no `claude`. The Chief's half (the app, the
Machine Registry row, sharing the registry and the Operations Base with the app) is
references/add-the-support-bot.md; this script is the computer's side.

USAGE
    python3 support_bot.py configure --machine "<computer>" --app-id cli_... --registry-state <file>
                                     [--name "Support bot"] [--lang zh|en] [--digest-at 09:00]
    python3 support_bot.py check --home <home>
    python3 support_bot.py status --home <home>
    python3 support_bot.py prepare-schedule --home <home>       (writes the plist, loads nothing)
    python3 support_bot.py remove --home <home>                 (prints the stop lines)

EXIT
    0 ok · 2 usage, config or registration · 3 lark-cli refused or did not answer · 4 schema
    version mismatch. Every FAILED line is followed by a Next: line.

The App Secret is read from the login Keychain (or the company computer's key file) by the daemon
and by `check`, only to fetch the app's own token: it is never on a command line, never in a file
this script writes, never printed, never logged.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
DAEMON = os.path.join(HERE, "daemon")
SHARED = os.path.normpath(os.path.join(HERE, "..", "shared"))
SCHEMA_PATH = os.path.normpath(os.path.join(HERE, "..", "pipe", "registry-schema.json"))


def _load(name, path):
    if not os.path.exists(path):
        sys.stdout.write("FAILED: %s is missing (%s).\nNext: install breakthrough-company-os again.\n" % (name, path))
        sys.exit(2)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rp = _load("remote_port", os.path.normpath(os.path.join(HERE, "..", "remote-port", "remote_port.py")))
RR = _load("registry_rules", os.path.join(SHARED, "registry_rules.py"))
MS = _load("machine_status", os.path.join(SHARED, "machine_status.py"))
APP_SCOPES = _load("app_scopes", os.path.join(SHARED, "app_scopes.py"))

# The names this script takes from remote_port.py, in one place: dev/support-bot-accept.py fails if
# one stops being defined there, so a rename cannot break the Support bot silently.
FROM_REMOTE_PORT = ("Stop", "read_secret", "token", "app_env", "lark_app", "socket_bytes", "SOCKET_LIMIT",
                    "protected_part", "write_json", "read_json", "load_schema", "find_key")
_lost = [n for n in FROM_REMOTE_PORT if not hasattr(rp, n)]
if _lost:
    sys.stderr.write("FAILED: support_bot.py takes names remote_port.py no longer defines (%s).\n"
                     "Next: rename them here too (FROM_REMOTE_PORT and their uses).\n" % ", ".join(_lost))
    sys.exit(2)

KIND = "Support bot"
DAEMON_FILES = ("support-bot.mjs", "tickets.mjs", "judge.mjs", "words.mjs")
# Every file of scripts/shared (shared/README.md: each machine's install copies them all).
SHARED_FILES = ("util.mjs", "lark.mjs", "claude-run.mjs", "material.mjs", "logins.mjs", "card-core.mjs",
                "claude-route.mjs", "claude-route.json", "claude_route.py", "lark_api.py", "app_scopes.py",
                "person-base.mjs", "ledger.mjs", "heartbeat.mjs", "registry.mjs", "requests.mjs",
                "registry_rules.py", "machine_status.py", "drafting.mjs", "pairing.mjs", "lock.mjs")
CODE_PACKAGE = '{"type": "module", "private": true, "imports": {"#shared/*": "./shared/*"}}\n'
LABEL = "com.breakthrough-company-os.support-bot"
LARK_DIR_ROOT = "~/.breakthrough-s"
LARK_DIR_MARK = ".breakthrough-s-lark-config"
EXIT_OK, EXIT_CONFIG, EXIT_LARK, EXIT_SCHEMA = 0, 2, 3, 4
Stop = rp.Stop
EVENTS = ("im.message.receive_v1", "card.action.trigger")


# [paths, the key rule, config]

def default_home():
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/support-bot")


def default_lark_dir(home):
    return os.path.expanduser("%s/%s" % (LARK_DIR_ROOT, hashlib.sha256(home.encode()).hexdigest()[:8]))


def slug_of(name, schema):
    """support_bot_keychain: pipe_keychain's slug rule over the Name, with this block's own empty."""
    s = dict(schema["pipe_keychain"]["slug"], empty=schema["support_bot_keychain"]["slug_empty"])
    norm = unicodedata.normalize("NFC", " ".join(name.split()).lower())
    slug = re.sub(s["replace"], s["with"], norm).strip(s["strip"]) or s["empty"]
    if s.get("hash_when") and re.search(s["hash_when"], norm):
        h = s["hash"]
        slug += h["join"] + hashlib.new(h["algorithm"], norm.encode("utf-8")).hexdigest()[:h["hex_chars"]]
    return slug


def keychain_item(name, schema):
    rule = schema["support_bot_keychain"]
    return rule["service"], rule["account"].format(slug=slug_of(name, schema))


def home_of(args):
    return os.path.abspath(os.path.expanduser(getattr(args, "home", None) or default_home()))


def load_config(home):
    cfg = rp.read_json(os.path.join(home, "config.json"))
    if not cfg:
        raise Stop(EXIT_CONFIG, "FAILED: no Support bot is configured in %s." % home,
                   "configure it first: python3 support_bot.py configure ...")
    cfg["home"] = home
    return cfg


def save_config(cfg):
    rp.write_json(os.path.join(cfg["home"], "config.json"), {k: v for k, v in cfg.items() if k != "home"})


# [configure]

def verb_configure(args):
    schema = rp.load_schema(args.schema_path or SCHEMA_PATH)
    if not re.match(r"^cli_[0-9A-Za-z]+$", args.app_id or ""):
        return EXIT_CONFIG, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the App ID."
    if args.digest_at and not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", args.digest_at):
        return EXIT_CONFIG, "FAILED: --digest-at is a time of day like 09:00.", "pass it as HH:MM."
    home = home_of(args)
    st = rp.read_json(args.registry_state)
    tables = (st or {}).get("tables") or {}
    if not st or not st.get("complete", True) or not tables.get("machine") or not tables.get("staff"):
        return EXIT_CONFIG, "FAILED: the registry in %s has no Machine Registry or no Staff Roster yet." % args.registry_state, \
            "the Chief runs registry.py add-registry staff (and machine) first (add-the-support-bot.md, section 1)."
    reg = RR.registry_from_state(st)
    ops = reg["operations"]
    if not (ops["base"] and ops["requests"] and ops["health"]):
        return EXIT_CONFIG, "FAILED: the state file %s has no Operations Base (Requests and Machine Health)." % args.registry_state, \
            "the Chief runs org.py add-operations first, then configure again with the same state file."
    ops = dict(ops, url=((st.get("operations_base") or {}).get("url") or None))
    node = os.path.abspath(args.node_bin or shutil.which("node") or "/usr/local/bin/node")
    lark = os.path.abspath(args.lark_bin or shutil.which("lark-cli") or "lark-cli")
    log_dir = os.path.expanduser(args.log_dir or "~/Library/Logs/breakthrough-company-os")
    lark_dir = os.path.abspath(os.path.expanduser(args.lark_config_dir or default_lark_dir(home)))
    for label, p in (("the home folder", home), ("lark-cli's folder", lark_dir), ("node", node), ("lark-cli", lark), ("the log folder", log_dir)):
        hit = rp.protected_part(p)
        if hit:
            return EXIT_CONFIG, "FAILED: %s (%s) is inside %s, which a schedule cannot open." % (label, p, hit), \
                "choose a place outside ~/Documents, ~/Desktop and ~/Downloads."
    n = rp.socket_bytes(lark_dir, args.app_id)
    if n >= rp.SOCKET_LIMIT:
        return EXIT_CONFIG, "FAILED: lark-cli's folder %s is too deep: its event socket path would be %d bytes, and macOS " \
            "allows at most 103." % (lark_dir, n), "pass --lark-config-dir with a shorter folder, for example %s/s." % LARK_DIR_ROOT
    for label, p in (("node", node), ("lark-cli", lark)):
        if not os.access(p, os.X_OK):
            return EXIT_CONFIG, "FAILED: %s is not at %s." % (label, p), "pass --%s-bin with the path `command -v %s` prints." % (
                label.split("-")[0], label)
    path_dirs = []
    # lark-cli's own folder first: a command that names a bare `lark-cli` runs the one configured
    # here, never another copy beside node (a system-wide one in /usr/local/bin, say).
    for p in (lark, node):
        if os.path.dirname(p) not in path_dirs:
            path_dirs.append(os.path.dirname(p))
    name = " ".join((args.name or KIND).split())
    service, account = keychain_item(name, schema)
    old = rp.read_json(os.path.join(home, "config.json")) or {}
    cfg = dict(old)
    cfg.update({
        "machine": " ".join(args.machine.split()), "name": name, "app_id": args.app_id, "lang": args.lang,
        "digest_at": args.digest_at or old.get("digest_at") or "09:00",
        "node_bin": node, "lark_bin": lark, "path": ":".join(path_dirs + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "keychain_service": service, "keychain_account": account,
        "log_file": os.path.join(log_dir, "support-bot.log"), "log_dir": log_dir, "lark_config_dir": lark_dir,
        "registry": {"base": reg["base"], "tables": reg["tables"]}, "data_hub": reg.get("data_hub") or reg.get("dataHub"), "operations": ops,
    })
    for key in ("security_bin", "token_url", "schema_path"):
        if getattr(args, key, None):
            cfg[key] = getattr(args, key)
    if args.test_env:
        cfg["test_env"] = json.loads(args.test_env)
    if args.timing:
        cfg["timing"] = json.loads(args.timing)
    for d in (home, lark_dir, os.path.join(home, "state")):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    with open(os.path.join(lark_dir, LARK_DIR_MARK), "w") as fh:
        fh.write("lark-cli's working folder for the Support bot (home %s). remove clears it.\n" % home)
    cfg["home"] = home
    save_config(cfg)
    print("Machine Registry name: %s (the Chief registers it with this exact Name, Kind \"%s\")" % (name, KIND))
    print("lark-cli's working folder: %s (its event socket path is %d bytes; macOS allows 103)" % (lark_dir, n))
    print("Key item for the App Secret: %s / %s" % (service, account))
    print("Next for the key: %s." % MS.key_line(cfg.get("security_bin"), service, account))
    print("Daily digest of open knowledge change requests at %s; the usage line is %d%%." % (cfg["digest_at"], 80))
    return EXIT_OK, "CONFIGURED: the Support bot of %s in %s." % (cfg["machine"], home), \
        "python3 support_bot.py check --home %s" % shlex.quote(home)


# [check]

def _runner(cfg, env):
    def run(args):
        return rp.lark_api.reply_data(rp.lark_app(cfg, env, args))
    return run


def _field_names(run, base, table):
    d = run(["base", "+field-list", "--base-token", base, "--table-id", table])
    items = rp.lark_api.list_of(d, "fields", "items")
    return {(f.get("field_name") or f.get("name")) for f in items if isinstance(f, dict)}


def verb_check(args):
    home = home_of(args)
    cfg = load_config(home)
    schema = rp.load_schema(cfg.get("schema_path") or SCHEMA_PATH)
    for label, p in (("the home folder", home), ("lark-cli's folder", cfg["lark_config_dir"]), ("the log folder", cfg["log_dir"])):
        if rp.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    # The key: first whether the item is there (no -w: nothing is read out), then read once, only
    # to fetch the app's own token; never printed.
    try:
        p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                            "-a", cfg["keychain_account"]], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
        there = p.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        there = False
    if not there:
        return EXIT_CONFIG, "FAILED: there is no key item %s / %s for the Support bot's App Secret." % (cfg["keychain_service"], cfg["keychain_account"]), \
            MS.key_line(cfg.get("security_bin"), cfg["keychain_service"], cfg["keychain_account"]) + "."
    secret = rp.read_secret(cfg)
    print("Keychain item: there")
    tok = rp.token(cfg, secret)
    env = rp.app_env(cfg, secret, tok)
    run = _runner(cfg, env)
    reg = {"base": cfg["registry"]["base"], "tables": cfg["registry"]["tables"]}
    view = RR.read_registry(run, reg, schema, cfg["name"], KIND, data_hub=cfg.get("data_hub"), staff=True)
    if not view["ok"]:
        return int(view.get("exit") or EXIT_CONFIG), "FAILED: %s." % view["why"], view["next"]
    print("Machine Registry: '%s' is a live %s row" % (cfg["name"], KIND))
    if view["actions"]["bad"]:
        print("Its Actions cell holds %d line(s); a Support bot has no Actions, so they are ignored (the Chief may empty the cell)."
              % len(view["actions"]["bad"]))
    staff = view["staff"] or []
    sa = RR.super_admins(staff)
    founders = [r for r in staff if RR.text_of(RR.first(r["fields"].get("Status"))).strip() == "Active"
                and RR.role_name(r["fields"].get("Role")) == "Chief" and RR.person_of(r)]
    if len(sa) != 1 or not RR.person_of(sa[0]):
        return EXIT_CONFIG, "FAILED: the Staff Roster has %d Active Super Admin row(s) with a Person; it must have exactly one." % len(sa), \
            "the Chief ticks Super Admin on one Active row (the Chief's own, unless a Lead was named)."
    if not founders:
        return EXIT_CONFIG, "FAILED: the Staff Roster has no Active Chief row with a Person.", \
            "the Chief adds themself first: org.py people-add (add-the-support-bot.md, section 1)."
    print("Staff Roster: %d Active, Super Admin %s, Chief %s" % (
        sum(1 for r in staff if RR.text_of(RR.first(r["fields"].get("Status"))).strip() == "Active"),
        RR.text_of(sa[0]["fields"].get("Name")) or "?", RR.text_of(founders[0]["fields"].get("Name")) or "?"))
    ops = cfg["operations"]
    for key, label in (("requests", "requests"), ("health", "health")):
        spec = schema["operations_tables"][label]
        try:
            have = _field_names(run, ops["base"], ops[key])
        except (Stop,) as stop:
            return EXIT_LARK, "FAILED: the app cannot read %s in the Operations Base (%s)." % (spec["table_name"], stop.line), \
                "the Chief shares the Operations Base with the app: org.py share-to-app --kind \"Support bot\" (edit)."
        missing = [f["name"] for f in spec["fields"] if f["name"] not in have]
        if missing:
            return EXIT_CONFIG, "FAILED: %s in the Operations Base has no column %s." % (spec["table_name"], ", ".join(missing)), \
                "the Chief runs registry.py check (or org.py add-operations again) from their Session."
        print("%s: readable, every column there" % spec["table_name"])
    if not ops.get("url"):
        print("Note: the state file holds no URL for the Operations Base, so messages name a row by its id instead of linking it.")
    # In the console card.action.trigger is a Callback, on its own tab with its own subscription mode
    print("The app must subscribe to (developer console, Events & Callbacks, each on a long connection): the event %s "
          "(Event Configuration) and the callback %s (Callback Configuration, its own tab and subscription mode)" % EVENTS)
    # The app held to the Support list: its tenant scopes, as Lark itself lists them (shared/app_scopes.py), asked as the app.
    verdict, lines, _ = APP_SCOPES.check("support", schema, lambda: rp.lark_app(cfg, env, APP_SCOPES.ARGS, timeout=60), Stop)
    if verdict == "fail":
        for x in lines[:-2]:
            print(x)
        return EXIT_CONFIG, lines[-2], lines[-1].replace("Next: ", "", 1)
    print(lines[0])
    rp.write_json(os.path.join(home, "state", "check-passed.json"), {"at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return EXIT_OK, "CHECKED: the Support bot can run.", "python3 support_bot.py prepare-schedule --home %s" % shlex.quote(home)


# [status]

def verb_status(args):
    home = home_of(args)
    cfg = load_config(home)
    st = MS.read_status(home) or {}
    hb = MS.read_beat(home) or {}
    if not st:
        return EXIT_CONFIG, "NOT STARTED: the daemon has written no status yet.", start_words(cfg)
    print("State: %s since %s" % (st.get("state"), st.get("since")))
    for k in ("last_ticket", "last_requests", "last_health", "last_digest"):
        print("%s: %s" % (k.replace("_", " ").capitalize(), st.get(k) or "never"))
    if hb:
        print("Heartbeat: %s, %s ticket card(s) waiting, %s alert(s) open" % (hb.get("at"), hb.get("tickets_pending", 0), hb.get("alerts_active", 0)))
    if st.get("state") == "parked":
        return int(st.get("exit_code") or EXIT_CONFIG), "FAILED: %s." % st.get("reason"), st.get("next")
    if not MS.daemon_running(home):
        print("The daemon is not running, or this computer is asleep.")
        return EXIT_CONFIG, "STOPPED", start_words(cfg)
    return EXIT_OK, "OK", None


def start_words(cfg):
    """How it is started again: on the company computer it is a LaunchDaemon that
    bcos-fixed starts, named as the kit names it, never by its registry Name;
    prepare-schedule's launchctl lines are for a personal Mac's LaunchAgent."""
    if MS.on_company_computer(cfg.get("security_bin")):
        return MS.start_words(cfg["security_bin"], cfg.get("home"), "support-bot")
    return "start it with prepare-schedule's lines."


# [prepare-schedule]

def plist_for(cfg):
    home = cfg["home"]
    return {"Label": LABEL,
            "ProgramArguments": [cfg["node_bin"], "--disable-warning=ExperimentalWarning", os.path.join(home, "code", "support-bot.mjs"), "--home", home],
            "WorkingDirectory": home,
            "StandardOutPath": os.path.join(cfg["log_dir"], "support-bot.launchd.log"),
            "StandardErrorPath": os.path.join(cfg["log_dir"], "support-bot.launchd.log"),
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "ProcessType": "Background",
            "EnvironmentVariables": {"PATH": cfg["path"], "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("USER", ""),
                                     "SHELL": "/bin/zsh", "LANG": os.environ.get("LANG", "en_US.UTF-8")}}


def mc():
    """The skill's machine_code.py (shared/), or None in an installed copy, which never judges itself."""
    path = os.path.normpath(os.path.join(HERE, "..", "shared", "machine_code.py"))
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("machine_code", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_plan(schema_path=None):
    """What install writes into <home>/code today; install_code and code-status read this one list."""
    return ([(f, os.path.join(DAEMON, f)) for f in DAEMON_FILES]
            + [(os.path.join("shared", f), os.path.join(SHARED, f)) for f in SHARED_FILES]
            + [("registry-schema.json", schema_path or SCHEMA_PATH), ("package.json", ("text", CODE_PACKAGE))])


def install_code(home, schema_path=None):
    """The code plan into <home>/code, with the record of what was written."""
    return mc().write_plan(code_plan(schema_path), os.path.join(home, "code"))


def write_launch_files(home, cfg):
    """The plist, from this computer's config: prepare-schedule and apply-code."""
    os.makedirs(cfg["log_dir"], exist_ok=True)
    path = os.path.join(home, "%s.plist" % LABEL)
    with open(path, "wb") as fh:
        plistlib.dump(plist_for(cfg), fh)
    return path


def machine(home):
    """What apply-code needs to know about this computer's Support bot."""
    cfg = load_config(home)
    return {"home": home, "name": cfg.get("name") or "Support bot", "kind": "support-bot", "labels": [LABEL],
            "daemon": True, "plan": code_plan(cfg.get("schema_path")), "lock": None,
            # nothing it does runs longer than a moment; its ticket cards and open alerts wait in state/ and are kept
            "busy": lambda: None,
            "regenerate": lambda: write_launch_files(home, cfg),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "check_note": "it reads the tables and the roster it works from and writes nothing. Ticket cards and "
                          "open alerts are kept.",
            "log_file": cfg.get("log_file")}


def verb_prepare(args):
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("node", cfg["node_bin"]), ("the log folder", cfg["log_dir"])):
        if rp.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    if not os.path.exists(os.path.join(home, "state", "check-passed.json")):
        return EXIT_CONFIG, "FAILED: check has not passed on this computer yet.", "python3 support_bot.py check --home %s" % shlex.quote(home)
    install_code(home, cfg.get("schema_path"))
    path = write_launch_files(home, cfg)
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    print("Prepared, loaded nothing. On a company computer, company_computer.py, from the admin account's own copy, installs it instead (set-up-the-company-computer.md).")
    print("On this Mac, the owner starts it (it starts again after a reboot):")
    print("  cp %s %s" % (shlex.quote(path), agent))
    print("  launchctl bootstrap gui/$(id -u) %s" % agent)
    print("Then watch %s for 'daemon.start', and send the bot a private message from a roster member's Lark." % cfg["log_file"])
    print("Stop: launchctl bootout gui/$(id -u)/%s, then move %s out of ~/Library/LaunchAgents (that is what survives a reboot)." % (LABEL, agent))
    return EXIT_OK, "PREPARED: %s" % path, None


# [remove]

def verb_remove(args):
    home = home_of(args)
    cfg = load_config(home)
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    print("To stop the Support bot on this computer (the owner runs these):")
    print("  launchctl bootout gui/$(id -u)/%s" % LABEL)
    print("  mv %s %s   (moved out, so a reboot does not start it again)" % (agent, shlex.quote(home)))
    print("Then the Chief runs registry.py remove-machine --name \"%s\" (it dates the row; the row is never deleted)." % cfg["name"])
    print("Left on purpose: the Keychain item %s / %s (the Chief resets the app's Secret in the developer console the day "
          "the app is retired), and the Requests rows it wrote." % (cfg["keychain_service"], cfg["keychain_account"]))
    ld = cfg.get("lark_config_dir")
    if ld and os.path.isdir(ld) and os.path.exists(os.path.join(ld, LARK_DIR_MARK)):
        if MS.daemon_running(home):
            return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", "stop it with the lines above, then run remove again."
        shutil.rmtree(ld, ignore_errors=True)
        print("Cleared lark-cli's working folder %s (its event bus only; no key was in it)." % ld)
    return EXIT_OK, "REMOVAL LINES PRINTED.", None


def main(argv=None):
    ap = argparse.ArgumentParser(description="The Support bot on this computer.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--machine", required=True, help="this computer's name, as the Machine Registry's Machine column says it")
    p.add_argument("--name", help="the Machine Registry Name (default: Support bot)")
    p.add_argument("--app-id", required=True)
    p.add_argument("--registry-state", required=True)
    p.add_argument("--lang", choices=["zh", "en"], default="zh")
    p.add_argument("--digest-at", help="local time of the daily knowledge CR digest (default 09:00)")
    for b in ("node", "lark"):
        p.add_argument("--%s-bin" % b)
    p.add_argument("--lark-config-dir")
    p.add_argument("--security-bin", help="on the company computer: /Library/BreakthroughCompanyOS/fixed/keyfile-security")
    for hidden in ("--log-dir", "--token-url", "--schema-path", "--test-env", "--timing"):
        p.add_argument(hidden, help=argparse.SUPPRESS)
    for verb in ("check", "status", "prepare-schedule", "remove"):
        sub.add_parser(verb).add_argument("--home")
    if mc():
        mc().add_verbs(sub, home_required=False)
    args = ap.parse_args(argv)
    if args.verb in ("code-status", "apply-code"):
        return mc().run_verb(args, HERE, home_of(args), "support_bot.py", machine, Stop)
    fn = {"configure": verb_configure, "check": verb_check, "status": verb_status, "prepare-schedule": verb_prepare,
          "remove": verb_remove}[args.verb]
    try:
        res = fn(args)
    except Stop as stop:
        res = (stop.code, stop.line, stop.nxt)
    code, line, nxt = res
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    if mc():
        mc().tail(args, HERE, home_of(args), code_plan, ("check", "remove"))
    return code


if __name__ == "__main__":
    sys.exit(main())
