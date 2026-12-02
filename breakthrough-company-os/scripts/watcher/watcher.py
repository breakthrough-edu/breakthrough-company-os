#!/usr/bin/env python3
"""The Watcher on this computer: install, pair, check, schedule, remove.

One Watcher app and one daemon per computer, for every Watcher on it; one Machine
Registry row per Channel. The Chief's half (registry rows, stamps, the app, sharing) is
my-second-brain's references/add-a-watcher.md; this script is the company side.

USAGE
    python3 watcher.py configure --machine "<computer>" --app-id cli_... --registry-state <file> [--owner <slug>]
    python3 watcher.py add-watcher --home <home> --spec <watcher.json>
    python3 watcher.py groups --home <home>                    (WhatsApp group ids and names, to tick)
    python3 watcher.py pair --home <home> --person <slug> --name "<name>" [--owner]
    python3 watcher.py check --home <home>
    python3 watcher.py status --home <home>
    python3 watcher.py prepare-schedule --home <home>          (writes the plist, loads nothing)
    python3 watcher.py remove --home <home> [--person <slug>]
    python3 watcher.py preflight --home <home>                 (the daemon's registry check; JSON)

EXIT
    0 ok · 2 usage, config or registration · 3 lark-cli refused or did not answer · 4 schema
    version mismatch · 7 a login is missing or holds more than the five Base scopes · 9 the
    drafting cage does not hold. Every FAILED line is followed by a Next: line.

The App Secret is read from the login Keychain by this program and piped straight into lark-cli
(`profile add --app-secret-stdin`): it is never on a command line, never in a file,
never printed, never logged.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import plistlib
import random
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def daemon_running(home):
    """By the process, not the clock: the lock is there and the heartbeat's pid is alive."""
    hb = rp.read_json(os.path.join(home, "state", "heartbeat.json")) or {}
    if not os.path.exists(os.path.join(home, "state", "daemon.lock")) or not hb.get("pid"):
        return False
    try:
        os.kill(int(hb["pid"]), 0)
        return True
    except PermissionError:
        return False  # another user's process, never this daemon
    except (OSError, ValueError):
        return False


def _load(name, *candidates):
    """pipe.py and remote_port.py, by path (by design: the Python files are not moved). In this repo they sit beside
    this folder; once installed, prepare-schedule copies them under <home>/code/."""
    for c in candidates:
        p = os.path.normpath(os.path.join(HERE, c))
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    sys.stdout.write("FAILED: %s is missing next to watcher.py.\nNext: install breakthrough-company-os again.\n" % name)
    sys.exit(2)


pipe = _load("pipe", "../pipe/pipe.py", "pipe/pipe.py")
rp = _load("remote_port", "../remote-port/remote_port.py", "remote-port/remote_port.py")
ms = _load("machine_status", "../shared/machine_status.py", "shared/machine_status.py")

# Every name this script takes from the two, in one place. dev/watcher-accept.py fails if either
# file stops defining one of them, so a rename there cannot break the Watcher silently.
FROM_PIPE = ("Stop", "Lark", "table_rows", "text_of", "first", "read_actions", "protected_part", "keychain_rule", "slug_of")
FROM_REMOTE_PORT = ("Stop", "read_secret", "token", "app_env", "parse", "find_key", "lark_app", "error_report", "lark_said",
                    "READY_RE", "SOCKET_LIMIT", "socket_bytes", "write_json", "read_json", "daemon_alive", "load_schema",
                    "BACKUP_LABEL", "lark_dir_of", "route", "lark_api")
_lost = ["pipe.py: %s" % n for n in FROM_PIPE if not hasattr(pipe, n)] + \
        ["remote_port.py: %s" % n for n in FROM_REMOTE_PORT if not hasattr(rp, n)]
if _lost:
    sys.stderr.write("FAILED: watcher.py takes names that are no longer defined (%s).\n"
                     "Next: rename them in watcher.py too (FROM_PIPE / FROM_REMOTE_PORT and their uses).\n" % ", ".join(_lost))
    sys.exit(2)

DAEMON = os.path.join(HERE, "daemon")
SHARED = os.path.normpath(os.path.join(HERE, "..", "shared"))
DAEMON_FILES = ("watcher.mjs", "draft.mjs", "draft-system.md", "batch-cards.mjs", "writer.mjs", "ledger.mjs", "scopes.json")
SOURCE_FILES = ("whatsapp-desktop.mjs", "lark-chat.mjs", "intake-table.mjs")
SHARED_FILES = ("util.mjs", "lark.mjs", "claude-run.mjs", "material.mjs", "logins.mjs", "card-core.mjs",
                "claude-route.mjs", "claude-route.json", "claude_route.py", "lark_api.py",
                "person-base.mjs", "ledger.mjs", "heartbeat.mjs", "registry.mjs", "requests.mjs",
                "registry_rules.py", "machine_status.py", "drafting.mjs", "pairing.mjs", "lock.mjs")
PIPE_FILES = ("pipe.py", "adapters.py", "xlsx_reader.py", "registry-schema.json")
CODE_PACKAGE = '{"type": "module", "private": true, "imports": {"#shared/*": "./shared/*"}}\n'
LABEL = "com.breakthrough-company-os.watcher"
LARK_DIR_ROOT = "~/.breakthrough-w"
LARK_DIR_MARK = ".breakthrough-w-lark-config"
LOGIN_MARK = ".breakthrough-w-login"
def _scopes():
    """The one list of scopes, shared with the daemon (daemon/scopes.json; beside this file once installed)."""
    for c in (os.path.join(HERE, "daemon", "scopes.json"), os.path.join(HERE, "scopes.json")):
        if os.path.exists(c):
            with open(c) as fh:
                return json.load(fh)
    sys.stdout.write("FAILED: scopes.json is missing next to watcher.py.\nNext: install breakthrough-company-os again.\n")
    sys.exit(2)


_SCOPES = _scopes()
FIVE_SCOPES = tuple(_SCOPES["five"])
# Lark's own housekeeping scopes (identity, refresh), added to every user login by Lark itself:
# tolerated when granted, never asked for.
LARK_OWN_SCOPES = tuple(_SCOPES["lark_own"])
WA_CONTAINER = "~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared"
WA_COLUMNS = {
    "ZWAMESSAGE": ("Z_PK", "ZCHATSESSION", "ZGROUPMEMBER", "ZMEDIAITEM", "ZMESSAGETYPE", "ZGROUPEVENTTYPE", "ZISFROMME",
                   "ZMESSAGEDATE", "ZFROMJID", "ZPUSHNAME", "ZSTANZAID", "ZTEXT"),
    "ZWACHATSESSION": ("Z_PK", "ZCONTACTJID", "ZPARTNERNAME", "ZSESSIONTYPE"),
    "ZWAGROUPMEMBER": ("Z_PK", "ZMEMBERJID", "ZCONTACTNAME", "ZFIRSTNAME"),
    "ZWAMEDIAITEM": ("Z_PK", "ZMEDIALOCALPATH", "ZTITLE", "ZFILESIZE"),
}
EXIT_OK, EXIT_CONFIG, EXIT_LARK, EXIT_SCHEMA, EXIT_LOGIN, EXIT_BREACH = 0, 2, 3, 4, 7, 9
Stop = rp.Stop


# [paths and config]

def default_home():
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/watcher")


def default_lark_dir(home):
    return os.path.expanduser("%s/%s" % (LARK_DIR_ROOT, hashlib.sha256(home.encode()).hexdigest()[:8]))


def keychain_item(machine, schema):
    """The Watcher app's Keychain item: one per computer, slug from the Machine (watcher_keychain)."""
    rule = schema["watcher_keychain"]
    slug_rule = {"slug": dict(schema["pipe_keychain"]["slug"], empty=rule["slug_empty"])}
    return rule["service"], rule["account"].format(slug=pipe.slug_of(machine, slug_rule))


def load_config(home):
    cfg = rp.read_json(os.path.join(home, "config.json"))
    if not cfg:
        raise Stop(EXIT_CONFIG, "FAILED: no Watcher is configured in %s." % home,
                   "configure it first: python3 watcher.py configure ...")
    cfg["home"] = home
    return cfg


def save_config(cfg):
    rp.write_json(os.path.join(cfg["home"], "config.json"), {k: v for k, v in cfg.items() if k != "home"})


def home_of(args):
    return os.path.abspath(os.path.expanduser(getattr(args, "home", None) or default_home()))


def person_env(cfg, slug):
    env = {"HOME": os.environ.get("HOME", os.path.expanduser("~")), "USER": os.environ.get("USER", ""),
           "LOGNAME": os.environ.get("LOGNAME", os.environ.get("USER", "")), "SHELL": "/bin/zsh",
           "PATH": cfg["path"], "LANG": os.environ.get("LANG", "en_US.UTF-8"),
           "LARKSUITE_CLI_CONFIG_DIR": os.path.join(cfg["home"], "logins", slug),
           "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1", "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1"}
    env.update(cfg.get("test_env") or {})
    return env


def person_cli(cfg, slug, args, timeout=60, stdin=None):
    try:
        p = subprocess.run([cfg["lark_bin"]] + list(args), capture_output=True, text=True, env=person_env(cfg, slug),
                           timeout=timeout, stdin=stdin if stdin is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, None, ""
    return p.returncode, rp.parse(p.stdout) or rp.parse(p.stderr), p.stderr


def find_str(obj, pattern):
    rx = re.compile(pattern)
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and rx.match(k):
                return v
        for v in obj.values():
            hit = find_str(v, pattern)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_str(v, pattern)
            if hit:
                return hit
    return None


def granted_scopes(obj):
    """The scopes an `auth status --json` answer says the login holds, whatever its shape: a list
    under scope/scopes/granted_scopes, or one space-separated string. None when it names none."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if re.match(r"^(scope|scopes|granted_scopes)$", k):
                    if isinstance(v, str):
                        found.extend(x for x in re.split(r"[\s,]+", v) if x)
                    elif isinstance(v, list):
                        found.extend(str(x) for x in v if isinstance(x, (str, int)))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return found or None


# [configure]

def verb_configure(args):
    schema = rp.load_schema(args.schema_path)
    if not re.match(r"^cli_[0-9a-z]+$", args.app_id or ""):
        return EXIT_CONFIG, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the App ID."
    if args.login_app_id and not re.match(r"^cli_[0-9a-z]+$", args.login_app_id):
        return EXIT_CONFIG, "FAILED: --login-app-id is an App ID (cli_...).", "pass the App ID, or leave it out to use --app-id."
    home = home_of(args)
    st = rp.read_json(args.registry_state)
    if not st or not st.get("complete", True) or "machine" not in st.get("tables", {}):
        return EXIT_CONFIG, "FAILED: the registry in %s is not finished or has no Machine Registry yet." % args.registry_state, \
            "the Chief runs registry.py add-registry machine first (add-a-watcher.md, section 3)."
    node = os.path.abspath(args.node_bin or shutil.which("node") or "/usr/local/bin/node")
    lark = os.path.abspath(args.lark_bin or shutil.which("lark-cli") or "lark-cli")
    claude = os.path.abspath(args.claude_bin or shutil.which("claude") or "claude")
    python = os.path.abspath(args.python_bin or "/usr/bin/python3")
    log_dir = os.path.expanduser(args.log_dir or "~/Library/Logs/breakthrough-company-os")
    lark_dir = os.path.abspath(os.path.expanduser(args.lark_config_dir or default_lark_dir(home)))
    for label, p in (("the home folder", home), ("lark-cli's folder", lark_dir), ("node", node), ("lark-cli", lark),
                     ("claude", claude), ("the log folder", log_dir)):
        hit = pipe.protected_part(p)
        if hit:
            return EXIT_CONFIG, "FAILED: %s (%s) is inside %s, which a schedule cannot open." % (label, p, hit), \
                "choose a place outside ~/Documents, ~/Desktop and ~/Downloads."
    n = rp.socket_bytes(lark_dir, args.app_id)
    if n >= rp.SOCKET_LIMIT:
        return EXIT_CONFIG, "FAILED: lark-cli's folder %s is too deep: its event socket path would be %d bytes, and macOS " \
            "allows at most 103." % (lark_dir, n), "pass --lark-config-dir with a shorter folder, for example %s/w." % LARK_DIR_ROOT
    for label, p in (("node", node), ("lark-cli", lark), ("claude", claude)):
        if not os.access(p, os.X_OK):
            return EXIT_CONFIG, "FAILED: %s is not at %s." % (label, p), "pass --%s-bin with the path `command -v %s` prints." % (
                label.split("-")[0], label)
    path_dirs = []
    # lark-cli's own folder first: a command that names a bare `lark-cli` runs the one configured
    # here, never another copy beside node (a system-wide one in /usr/local/bin, say).
    for p in (lark, node, claude):
        if os.path.dirname(p) not in path_dirs:
            path_dirs.append(os.path.dirname(p))
    machine = " ".join(args.machine.split())
    service, account = keychain_item(machine, schema)
    old = rp.read_json(os.path.join(home, "config.json")) or {}
    cfg = dict(old)
    cfg.update({
        "machine": machine, "app_id": args.app_id, "login_app_id": args.login_app_id or old.get("login_app_id") or args.app_id,
        "lang": args.lang, "node_bin": node, "lark_bin": lark, "claude_bin": claude, "python_bin": python,
        "path": ":".join(path_dirs + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "keychain_service": service, "keychain_account": account,
        "log_file": os.path.join(log_dir, "watcher.log"), "log_dir": log_dir, "lark_config_dir": lark_dir,
        "registry": {"base": st["registry_base"]["token"], "info_table": st["tables"]["info"],
                     "machine_table": st["tables"]["machine"], "table_table": st["tables"]["table"]},
        "data_hub": st["data_hub_base"]["token"], "intake_base": (st.get("intake_base") or {}).get("token"),
        "model_draft": args.model_draft, "model_check": args.model_check,
        "people": old.get("people", {}), "watchers": old.get("watchers", []),
        "owner": args.owner or old.get("owner") or "owner",
    })
    if args.model_check == args.model_draft:
        return EXIT_CONFIG, "FAILED: the second read of a money record must be a different model.", \
            "pass --model-check different from --model-draft."
    for key in ("security_bin", "token_url", "schema_path", "wa_db", "wa_media"):
        if getattr(args, key, None):
            cfg[key] = getattr(args, key)
    if args.test_env:
        cfg["test_env"] = json.loads(args.test_env)
    if args.timing:
        cfg["timing"] = json.loads(args.timing)
    for d in (home, lark_dir, os.path.join(home, "logins"), os.path.join(home, "state")):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    with open(os.path.join(lark_dir, LARK_DIR_MARK), "w") as fh:
        fh.write("lark-cli's working folder for the Watcher (home %s). remove clears it.\n" % home)
    cfg["home"] = home
    save_config(cfg)
    print("lark-cli's working folder: %s (its event socket path is %d bytes; macOS allows 103)" % (lark_dir, n))
    print("Keychain item for the App Secret: %s / %s" % (service, account))
    print("The owner types it in Terminal (it asks for the Secret; paste it there, never into a chat):")
    print("  security add-generic-password -U -s %s -a %s -w" % (service, account))
    print("Drafting model %s; the second read of a money record %s." % (args.model_draft, args.model_check))
    print(rp.route.describe(rp.route.read_route(), cfg.get("security_bin")))
    return EXIT_OK, "CONFIGURED: the Watcher of %s in %s." % (machine, home), \
        "python3 watcher.py pair --home %s --person %s --name \"<owner's name>\" --owner" % (shlex.quote(home), cfg["owner"])


# [add-watcher] one Channel, from a spec the add-a-watcher conversation wrote.

BATCH_RE = re.compile(r"^\s*(?:at\s+)?((?:\d{1,2}:\d{2}\s*,?\s*)+)$|^\s*every\s+(\d+)\s*$|^\s*each\s*$", re.I)


def parse_batch(text):
    m = BATCH_RE.match(text or "")
    if not m:
        return None
    if m.group(1):
        times = sorted({"%02d:%s" % (int(t.split(":")[0]), t.split(":")[1]) for t in re.findall(r"\d{1,2}:\d{2}", m.group(1))})
        if any(int(t[:2]) > 23 or int(t[3:]) > 59 for t in times):
            return None
        return {"kind": "at", "times": times}
    if m.group(2):
        return {"kind": "every", "n": max(1, int(m.group(2)))}
    return {"kind": "each"}


def verb_add_watcher(args):
    home = home_of(args)
    cfg = load_config(home)
    spec = rp.read_json(args.spec)
    if not isinstance(spec, dict):
        return EXIT_CONFIG, "FAILED: %s is not a JSON object." % args.spec, "write the spec as add-a-watcher.md shows."
    name = " ".join(str(spec.get("name") or "").split())
    if not name.lower().endswith("watcher"):
        return EXIT_CONFIG, "FAILED: a Watcher's Name is '<Channel> watcher'; got %r." % name, "use the Machine Registry row's Name."
    route = spec.get("route")
    if route not in ("whatsapp", "lark", "intake"):
        return EXIT_CONFIG, "FAILED: route is whatsapp, lark or intake; got %r." % route, "fix the spec."
    batch = parse_batch(spec.get("batch") or "")
    if not batch:
        return EXIT_CONFIG, "FAILED: batch %r reads as none of: 'at 11:00, 17:00' · 'every 20' · 'each'." % spec.get("batch"), \
            "write the owner's words as one of the three, read it back to him, and add it again."
    groups = [g for g in spec.get("groups") or [] if re.match(r"^[^@\s]+@g\.us$", str(g))]
    if route == "whatsapp" and (not groups or len(groups) != len(spec.get("groups") or [])):
        return EXIT_CONFIG, "FAILED: a WhatsApp Watcher reads group ids only (…@g.us); a one-to-one chat is never read.", \
            "tick the group from `watcher.py groups`."
    people = cfg.get("people", {})
    for role in ("confirmer", "backup"):
        slug = spec.get(role)
        if slug and slug not in people:
            return EXIT_CONFIG, "FAILED: the %s '%s' is not paired on this computer yet." % (role, slug), \
                "python3 watcher.py pair --home %s --person %s --name \"<name>\"" % (shlex.quote(home), slug)
    if not spec.get("confirmer"):
        return EXIT_CONFIG, "FAILED: a Watcher needs its Confirmer.", "name the person the roster card names."
    if spec.get("backup") and spec["backup"] == spec["confirmer"]:
        return EXIT_CONFIG, "FAILED: the Backup confirmer is the Confirmer.", "name someone else, or none."
    tables = spec.get("tables") or []
    if not tables:
        return EXIT_CONFIG, "FAILED: the spec names no table.", "add each table it creates, with its Table ID."
    for t in tables:
        if not re.match(r"^tbl\w+$", str(t.get("table_id") or "")) or not t.get("table"):
            return EXIT_CONFIG, "FAILED: each table needs its name and its Table ID (tbl...).", "fix the spec."
        bad = [c for c in t.get("classes") or [] if c not in ("money", "outward", "approve")]
        if bad:
            return EXIT_CONFIG, "FAILED: class %s is not money, outward or approve." % ", ".join(bad), "fix the spec."
    w = {"name": name, "channel": spec.get("channel") or name[:-len("watcher")].strip(), "route": route,
         "confirmer": spec["confirmer"], "backup": spec.get("backup"), "overdue_hours": int(spec.get("overdue_hours") or 24),
         "batch": batch, "empty_line": spec.get("empty_line") or "daily", "tables": tables}
    if route == "whatsapp":
        w["groups"] = groups
    if route == "intake":
        if not cfg.get("intake_base"):
            return EXIT_CONFIG, "FAILED: the registry state has no Intake Base.", "the Chief runs registry.py add-intake, then configure again."
        if not re.match(r"^tbl\w+$", str(spec.get("intake_table") or "")):
            return EXIT_CONFIG, "FAILED: an Intake Watcher needs its Intake Table's id (tbl...).", "fix the spec."
        w.update({"intake_table": spec["intake_table"], "mapping": spec.get("mapping") or {}, "split": spec.get("split") or []})
    if spec.get("forward"):
        cfg["forward_watcher"] = name
    cfg["watchers"] = [x for x in cfg.get("watchers", []) if x["name"].casefold() != name.casefold()] + [w]
    save_config(cfg)
    print("Batch, read back to the owner: %s" % (
        "at %s" % ", ".join(batch["times"]) if batch["kind"] == "at" else
        "every %d drafts" % batch["n"] if batch["kind"] == "every" else "each one, as it is drafted"))
    return EXIT_OK, "ADDED: %s (%s)." % (name, route), "python3 watcher.py check --home %s" % shlex.quote(home)


# [groups] the ids and names of WhatsApp groups, to tick. Group sessions only, never a message.

def wa_path(cfg):
    return os.path.expanduser(cfg.get("wa_db") or os.path.join(WA_CONTAINER, "ChatStorage.sqlite"))


def wa_open(cfg):
    p = wa_path(cfg)
    return sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=5)


def verb_groups(args):
    cfg = load_config(home_of(args))
    try:
        db = wa_open(cfg)
        rows = db.execute("SELECT ZCONTACTJID, ZPARTNERNAME FROM ZWACHATSESSION WHERE ZCONTACTJID LIKE '%@g.us' "
                          "ORDER BY ZPARTNERNAME").fetchall()
        db.close()
    except sqlite3.Error as exc:
        return EXIT_CONFIG, "FAILED: WhatsApp Desktop's database could not be opened (%s)." % exc.__class__.__name__, \
            "open WhatsApp Desktop once on this Mac, and give Terminal Full Disk Access for this listing."
    for jid, nm in rows:
        print("%s  %s" % (jid, nm or ""))
    return EXIT_OK, "LISTED: %d groups. Only the ones the owner ticks are ever read." % len(rows), None


# [pair] A: the six-digit code in a private chat with the bot (the bot's open_id and chat);
#        B: the person's own Base login, five scopes only, in their own lark-cli folder.

def pair_code(cfg, secret, tok, code, timeout):
    env = rp.app_env(cfg, secret, tok)
    try:
        proc = subprocess.Popen([cfg["lark_bin"], "event", "consume", "im.message.receive_v1", "--as", "bot",
                                 "--max-events", "200", "--timeout", "%ds" % timeout],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    except OSError as exc:
        raise Stop(EXIT_CONFIG, "FAILED: lark-cli could not be started (%s)." % exc.__class__.__name__, "configure again with --lark-bin.")
    import threading
    said, ready = [], threading.Event()

    def read_err():
        for line in proc.stderr:
            said.append(line)
            if rp.READY_RE.search(line):
                ready.set()
    threading.Thread(target=read_err, daemon=True).start()
    started = time.time()
    while not ready.wait(0.2):
        if proc.poll() is not None or time.time() - started > 30:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()
            err = rp.error_report("".join(said))
            raise Stop(EXIT_LARK, "FAILED: lark-cli stopped listening before it was ready (%s)." % (
                rp.lark_said(err, secret, tok) if err else "no error report"),
                "check the App ID, the Secret in the Keychain and that the app version is published; then pair again.")
    print("Send this code to the Watcher bot in Lark, from that person's phone, in a private chat: %s" % code)
    print("(Waiting up to %d minutes. Nothing else sent is read.)" % (timeout // 60))
    sys.stdout.flush()
    found = None
    try:
        for line in proc.stdout:
            ev = rp.parse(line)
            if not ev:
                continue
            sender = ev.get("sender_id") if isinstance(ev.get("sender_id"), str) else (ev.get("sender_id") or {}).get("open_id")
            if ev.get("chat_type") == "p2p" and ev.get("message_type") == "text" and (ev.get("content") or "").strip() == code \
                    and ev.get("sender_type") in (None, "", "user") and sender and ev.get("chat_id"):
                found = {"open_id": sender, "chat_id": ev["chat_id"]}
                break
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        proc.wait()
    if not found:
        raise Stop(EXIT_CONFIG, "FAILED: no private message with the code %s arrived." % code,
                   "check that the app's latest version is published with im.message.receive_v1 on a long connection and "
                   "is available to that person, then pair again.")
    return found


def add_profile(cfg, slug):
    """The person's profile on the login app, in their own folder. The Secret goes from the Keychain
    straight into lark-cli's stdin: two processes and a pipe, never a variable here."""
    d = os.path.join(cfg["home"], "logins", slug)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    with open(os.path.join(d, LOGIN_MARK), "w") as fh:
        fh.write("lark-cli's folder for %s's Base login, on the Watcher app. remove --person %s clears it.\n" % (slug, slug))
    sec = subprocess.Popen([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                            "-a", cfg["keychain_account"], "-w"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL)
    try:
        p = subprocess.run([cfg["lark_bin"], "profile", "add", "--name", "watcher-%s" % slug, "--app-id", cfg["login_app_id"],
                            "--app-secret-stdin", "--brand", "lark"], stdin=sec.stdout, capture_output=True, text=True,
                           env=person_env(cfg, slug), timeout=60)
    finally:
        sec.stdout.close()
        sec.wait()
    if sec.returncode != 0:
        raise Stop(EXIT_CONFIG, "FAILED: the login Keychain has no item '%s / %s'." % (cfg["keychain_service"], cfg["keychain_account"]),
                   "the owner types the Secret in Terminal: security add-generic-password -U -s %s -a %s -w"
                   % (cfg["keychain_service"], cfg["keychain_account"]))
    obj = rp.parse(p.stdout) or rp.parse(p.stderr)
    if p.returncode != 0 or (obj and obj.get("ok") is False):
        err = (obj or {}).get("error") or {}
        raise Stop(EXIT_LARK, "FAILED: lark-cli could not add the profile for %s (%s)." % (slug, err.get("type") or err.get("code") or
                                                                                          "exit %s" % p.returncode),
                   "check the App ID; then pair again.")


def login(cfg, slug, timeout):
    """The device flow, five scopes only. The QR is printed here; the person scans it with their phone."""
    prof = "watcher-%s" % slug
    rc, obj, _ = person_cli(cfg, slug, ["auth", "login", "--profile", prof, "--scope", " ".join(FIVE_SCOPES), "--no-wait", "--json"])
    url = find_str(obj, r"^verification_ur[il](_complete)?$")
    device = find_str(obj, r"^device_code$")
    if rc != 0 or not url or not device:
        raise Stop(EXIT_LARK, "FAILED: lark-cli did not start the sign-in for %s." % slug,
                   "check that the app's user permissions are exactly the five Base ones and that a version is published.")
    print("%s: scan this with Lark on your phone and press agree (Base only, five permissions):" % slug)
    try:
        qr = subprocess.run([cfg["lark_bin"], "auth", "qrcode", url, "--ascii"], capture_output=True, text=True,
                            env=person_env(cfg, slug), timeout=30, stdin=subprocess.DEVNULL)
        if qr.returncode == 0 and qr.stdout.strip():
            print(qr.stdout.rstrip("\n"))
    except (OSError, subprocess.TimeoutExpired):
        pass
    print(url)
    sys.stdout.flush()
    rc3, done, _ = person_cli(cfg, slug, ["auth", "login", "--profile", prof, "--device-code", device, "--json"], timeout=timeout)
    if rc3 != 0:
        raise Stop(EXIT_LOGIN, "FAILED: %s's sign-in was not finished." % slug, "pair again and scan within ten minutes.")
    return status_of(cfg, slug)


def status_of(cfg, slug):
    rc, obj, _ = person_cli(cfg, slug, ["auth", "status", "--json", "--profile", "watcher-%s" % slug])
    if rc != 0 or not obj:
        raise Stop(EXIT_LOGIN, "FAILED: %s's Base login could not be read." % slug, "pair that person again.")
    return {"scopes": granted_scopes(obj), "open_id": login_id_of(obj)}


# The login's own open_id. lark-cli 1.0.97 gives it camelCase at identities.user.openId (a live
# test: a snake-case-only read stored None for every person, and every write then read back as "Created by
# is not the person who pressed"). The snake forms are kept for other versions; only the user
# identity is looked in, never another one (the app's). Same rule as the daemon's loginIdOf.
LOGIN_ID_KEY = r"^(openId|open_id|userOpenId|user_open_id)$"


def login_id_of(obj):
    if not isinstance(obj, dict):
        return None
    ids = obj.get("identities")
    if ids is None and isinstance(obj.get("data"), dict):
        ids = obj["data"].get("identities")
    if isinstance(ids, dict):
        return find_str(ids["user"], LOGIN_ID_KEY) if isinstance(ids.get("user"), dict) else None
    return find_str(obj.get("data") if isinstance(obj.get("data"), dict) else obj, LOGIN_ID_KEY)


# Where a person takes back a grant Lark remembers for them on this app (a live test: an old grant's
# docs and wiki scopes came back on every new login until the person revoked it there).
def revoke_help(slug, cfg=None):
    """REVOKE_HELP for one person, its publish sentence read from the schema (scope_check.publish_rule)."""
    try:
        schema = rp.load_schema((cfg or {}).get("schema_path"))
    except (OSError, ValueError):
        schema = None
    return REVOKE_HELP % (slug, rp.lark_api.publish_rule(schema))


REVOKE_HELP = ("if the app's user permissions in the developer console are already only the five, the extras are a grant "
               "Lark remembers for %s on this app: they revoke it themselves in Lark's Account Security Center, App "
               "authorization management (on the web: accounts-<region>.larksuite.com/accounts/security/page/apply_authorization/; "
               "the Lark app's own Settings has no such page), then pair again. Otherwise take the app's user permissions "
               "back to the five Base ones, then: %s Then pair again.")


def scope_problem(scopes):
    """None when the login holds the five Base scopes and nothing else but Lark's own two."""
    if scopes is None:
        return "lark-cli did not say which permissions the login holds"
    extra = sorted(set(scopes) - set(FIVE_SCOPES) - set(LARK_OWN_SCOPES))
    if extra:
        return "the login holds more than the five Base permissions: %s" % " ".join(extra)
    lack = sorted(set(FIVE_SCOPES) - set(scopes))
    if lack:
        return "the login lacks %s" % " ".join(lack)
    return None


def verb_pair(args):
    home = home_of(args)
    cfg = load_config(home)
    if daemon_running(home):
        return EXIT_CONFIG, "FAILED: the Watcher daemon is running, and it holds the bot's messages.", \
            "stop it first (launchctl bootout gui/$(id -u)/%s), pair, then start it again." % LABEL
    slug = args.person
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,30}$", slug or ""):
        return EXIT_CONFIG, "FAILED: --person is a short id in lowercase letters, digits and dashes.", "for example: alex, mei-ling."
    rp.lark_dir_of({**cfg, "lark_config_dir": cfg["lark_config_dir"]})
    secret = rp.read_secret(cfg)
    tok = rp.token(cfg, secret)
    code = args.code or "%06d" % random.SystemRandom().randrange(0, 1000000)
    found = pair_code(cfg, secret, tok, code, args.timeout)
    add_profile(cfg, slug)
    who = login(cfg, slug, args.timeout)
    problem = scope_problem(who["scopes"])
    if problem:
        # The login that holds too much is not kept: its folder (the Watcher's own, marked) goes.
        d = os.path.join(cfg["home"], "logins", slug)
        if os.path.exists(os.path.join(d, LOGIN_MARK)) and not os.path.islink(d):
            shutil.rmtree(d, ignore_errors=True)
        return EXIT_LOGIN, "FAILED: %s: %s; that login was not kept." % (slug, problem), revoke_help(slug, cfg)
    if not who["open_id"]:
        # Fail closed: without the login's own id no write could be proven to be this person's.
        d = os.path.join(cfg["home"], "logins", slug)
        if os.path.exists(os.path.join(d, LOGIN_MARK)) and not os.path.islink(d):
            shutil.rmtree(d, ignore_errors=True)
        return EXIT_LOGIN, "FAILED: %s signed in, but lark-cli did not say whose login it is (no open_id); that login was not kept." % slug, \
            "run `lark-cli --version` and report it with this line; do not pair this person again until it is fixed."
    people = cfg.setdefault("people", {})
    people[slug] = {"name": " ".join(args.name.split()), "open_id": found["open_id"], "chat_id": found["chat_id"],
                    "login_open_id": who["open_id"], "paired_at": datetime.datetime.now().isoformat(timespec="seconds")}
    if args.owner:
        cfg["owner"] = slug
    save_config(cfg)
    words = "配对好了。Watcher 的卡会发到这里。" if cfg.get("lang") != "en" else "Paired. The Watcher's cards come here."
    env = rp.app_env(cfg, secret, tok)
    sent = rp.lark_app(cfg, env, ["im", "+messages-send", "--chat-id", found["chat_id"], "--text", words])
    mid = rp.find_key(sent, "message_id")
    back = rp.lark_app(cfg, env, ["im", "+messages-mget", "--message-ids", mid or "none", "--no-reactions"]) if mid else {}
    if not mid or mid not in json.dumps(back):
        return EXIT_LARK, "FAILED: paired, but the confirmation did not read back.", "check the app's send-as-bot permission, then run check."
    return EXIT_OK, "PAIRED: %s (cards to their private chat; writes under their own Base login, five permissions)." % slug, \
        "python3 watcher.py check --home %s" % shlex.quote(home)


# [the registry, read the Pipe's way]

class _Tok:
    def __init__(self, app_id, tok):
        self.app_id, self._t = app_id, tok

    def get(self):
        return self._t


def registry_view(cfg):
    """{ok, code, why, next, watchers: {name: {ok, why, next, tables, confirmer_open_id, overdue_hours}}}."""
    schema = rp.load_schema(cfg.get("schema_path"))
    secret = rp.read_secret(cfg)
    tok = rp.token(cfg, secret)
    lk = pipe.Lark({"lark_cmd": [cfg["lark_bin"]], "home": cfg["home"], "retry_sleep": (cfg.get("timing") or {}).get("retry_sleep", 2)},
                   _Tok(cfg["app_id"], tok))
    os.environ.update(cfg.get("test_env") or {})
    reg = cfg["registry"]
    _n, _t, info, _z = pipe.table_rows(lk, reg["base"], reg["info_table"])
    if len(info) != 1:
        return {"ok": False, "code": EXIT_CONFIG, "why": "Registry Info should hold exactly one row and holds %d" % len(info),
                "next": "the Chief runs registry.py check from their Session"}
    row = info[0][1]
    try:
        theirs = int(float(pipe.text_of(row.get("Schema version"))))
    except ValueError:
        theirs = None
    if theirs != schema["schema_version"]:
        return {"ok": False, "code": EXIT_SCHEMA, "why": "the registry is at schema %s, this Watcher expects %s" % (theirs, schema["schema_version"]),
                "next": "update whichever side is older (my-second-brain's registry, or breakthrough-company-os here)"}
    if pipe.text_of(row.get("Data Hub base")).strip() != cfg["data_hub"]:
        return {"ok": False, "code": EXIT_CONFIG, "why": "the registry describes another Data Hub",
                "next": "configure again with this company's registry state file"}
    _n, _t, machines, _z = pipe.table_rows(lk, reg["base"], reg["machine_table"])
    _n, _t, tables, _z = pipe.table_rows(lk, reg["base"], reg["table_table"])
    by_id = {pipe.text_of(r.get("Table ID")).strip(): r for _id, r in tables}
    out = {}
    people = cfg.get("people", {})
    for w in cfg.get("watchers", []):
        out[w["name"]] = one_watcher(w, machines, by_id, people)
    return {"ok": True, "watchers": out}


def user_ids(v):
    vals = v if isinstance(v, list) else [v]
    return [x.get("id") or x.get("open_id") for x in vals if isinstance(x, dict) and (x.get("id") or x.get("open_id"))]


def one_watcher(w, machines, by_id, people):
    norm = lambda s: " ".join(str(s).split()).casefold()
    rows = [r for _id, r in machines if norm(pipe.text_of(r.get("Name"))) == norm(w["name"])]
    nope = lambda why, nxt: {"ok": False, "why": why, "next": nxt}
    if len(rows) != 1:
        return nope("the Machine Registry has %d rows named '%s'" % (len(rows), w["name"]),
                    "the Chief registers it: registry.py register-machine --kind Watcher (add-a-watcher.md)")
    me = rows[0]
    if pipe.text_of(me.get("Removed on")).strip():
        return nope("it was removed on %s; a removed Watcher does not run" % pipe.text_of(me.get("Removed on"))[:10],
                    "take it off this computer (remove-a-watcher.md). It stays removed.")
    if pipe.text_of(pipe.first(me.get("Kind"))) != "Watcher":
        return nope("its row is of kind %s, not Watcher" % pipe.text_of(pipe.first(me.get("Kind"))), "the Chief corrects the row")
    raw = [ln.strip() for ln in pipe.text_of(me.get("Actions")).splitlines() if ln.strip()]
    grants = pipe.read_actions("\n".join(raw))
    if len(grants) != len(raw) or any(g["action"] != "creates" or "field" in g for g in grants):
        return nope("its Actions hold a line that is not 'creates <Table>' (a Watcher only adds rows)",
                    "the Chief fixes the Actions cell: one 'creates <Table>' per line")
    can = {norm(g["table"]) for g in grants}
    tables = {}
    for t in w["tables"]:
        reg = by_id.get(t["table_id"])
        if not reg:
            return nope("%s is not in the Table Registry" % t["table_id"], "the Chief registers it: registry.py register-table --role Source")
        if pipe.text_of(pipe.first(reg.get("Role"))) != "Source":
            return nope("%s is a %s table; a Watcher adds rows only to tables born in the Data Hub" % (
                pipe.text_of(reg.get("Table")), pipe.text_of(pipe.first(reg.get("Role"))) or "unregistered"),
                "write that step by hand or through its software, or keep the record in the Data Hub")
        name = pipe.text_of(reg.get("Table")).strip()
        if norm(name) not in can:
            return nope("its Actions have no 'creates %s'" % name, "the Chief adds the line to the Actions cell")
        approval = [ln for ln in pipe.text_of(reg.get("Approval")).splitlines() if ln.strip()]
        needs = any(re.match(r"^\s*creates\b", ln) for ln in approval) or any(
            not re.match(r"^\s*(creates|changes)\b", ln) for ln in approval)   # a bad line needs approval
        approver = (user_ids(reg.get("Approver")) or [None])[0]
        if needs and approver and not any(p.get("open_id") == approver for p in people.values()):
            return nope("new rows in %s need %s's approval, and that person is not paired on this computer" % (name, approver),
                        "pair the Approver: python3 watcher.py pair --person <id> --name \"<name>\"")
        # The Backup approver gets the same approval card at twice the table's Overdue hours (none on a
        # Free plan, whose Table Registry has no such column): read, and refused unpaired, as the Approver is.
        backup = (user_ids(reg.get("Backup approver")) or [None])[0]
        if needs and backup and backup != approver and not any(p.get("open_id") == backup for p in people.values()):
            return nope("new rows in %s go to %s as Backup approver, and that person is not paired on this computer" % (name, backup),
                        "pair the Backup approver: python3 watcher.py pair --person <id> --name \"<name>\"")
        try:
            overdue = int(float(pipe.text_of(reg.get("Overdue hours")) or 0)) or None
        except ValueError:
            overdue = None
        tables[t["table_id"]] = {"approval": bool(needs), "approver": approver, "backup": backup if needs else None, "overdue_hours": overdue}
    conf = user_ids(me.get("Confirmer"))
    mine = (people.get(w["confirmer"]) or {}).get("open_id")
    if not conf:
        return nope("its Confirmer cell is empty", "the Chief fills it: registry.py register-machine --confirmer")
    if mine not in conf:
        return nope("the Machine Registry names a different Confirmer than this computer paired (%s)" % w["confirmer"],
                    "pair the person the row names, or the Chief corrects the row")
    try:
        hours = int(float(pipe.text_of(me.get("Overdue hours")) or 24))
    except ValueError:
        hours = 24
    return {"ok": True, "tables": tables, "confirmer_open_id": mine, "overdue_hours": hours}


def verb_preflight(args):
    home = home_of(args)
    try:
        cfg = load_config(home)
        view = registry_view(cfg)
    except (Stop, pipe.Stop) as stop:
        view = {"ok": False, "code": stop.code, "why": stop.line.replace("FAILED: ", "").rstrip("."), "next": stop.nxt}
    sys.stdout.write(json.dumps(view, ensure_ascii=False) + "\n")
    return None


# [check]

def wa_problem(cfg):
    if not any(w["route"] == "whatsapp" for w in cfg.get("watchers", [])):
        return None
    try:
        db = wa_open(cfg)
        missing = []
        for table, cols in WA_COLUMNS.items():
            have = [r[1] for r in db.execute("PRAGMA table_info(%s)" % table).fetchall()]
            missing += ["%s.%s" % (table, c) for c in cols if c not in have]
        db.close()
    except sqlite3.Error as exc:
        return "WhatsApp Desktop's database could not be opened (%s)" % exc.__class__.__name__
    if missing:
        return "WhatsApp Desktop's database changed (missing %s)" % ", ".join(missing[:4])
    return None


def verb_check(args):
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("lark-cli's folder", cfg["lark_config_dir"]), ("the log folder", cfg["log_dir"])):
        if pipe.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    if not cfg.get("people", {}).get(cfg.get("owner"), {}).get("chat_id"):
        return EXIT_CONFIG, "FAILED: the owner is not paired yet.", "python3 watcher.py pair --home %s --person %s --name \"<name>\" --owner" % (
            shlex.quote(home), cfg.get("owner"))
    if not cfg.get("watchers"):
        return EXIT_CONFIG, "FAILED: no Watcher is added yet.", "python3 watcher.py add-watcher --home %s --spec <file>" % shlex.quote(home)
    # The Keychain item: existence only (no -w: nothing is read out).
    p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                        "-a", cfg["keychain_account"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        return EXIT_CONFIG, "FAILED: the login Keychain has no item %s / %s." % (cfg["keychain_service"], cfg["keychain_account"]), \
            "the owner types the Secret in Terminal: security add-generic-password -U -s %s -a %s -w" % (cfg["keychain_service"], cfg["keychain_account"])
    print("Keychain item: there")
    # The Claude route: which login drafting runs on, and nothing that would put a run on
    # the other one. The key's item is looked up without -w: its value is never read.
    r = rp.route.read_route()
    print(rp.route.describe(r, cfg.get("security_bin")))
    have = rp.read_json(os.path.join(home, "claude-settings.json"))
    for code, why, nxt in rp.route.problems(r, have, cfg.get("security_bin"), check_settings=have is not None):
        return (EXIT_LOGIN if code == "no-key" else EXIT_CONFIG), "FAILED: %s." % why, \
            nxt if code != "settings" else "python3 watcher.py prepare-schedule --home %s, then check again" % shlex.quote(home)
    view = registry_view(cfg)
    if not view["ok"]:
        return view["code"], "FAILED: %s." % view["why"], view["next"]
    bad = 0
    for name, r in view["watchers"].items():
        print("%s: %s" % (name, "ok" if r["ok"] else "OFF, %s. Next: %s" % (r["why"], r["next"])))
        bad += 0 if r["ok"] else 1
    used = {cfg["owner"]} | {w["confirmer"] for w in cfg["watchers"]} | {w["backup"] for w in cfg["watchers"] if w.get("backup")}
    for slug in sorted(used):
        if not os.path.isdir(os.path.join(home, "logins", slug)):
            print("%s: no Base login on this computer. Next: python3 watcher.py pair --home %s --person %s" % (slug, shlex.quote(home), slug))
            bad += 1
            continue
        try:
            who = status_of(cfg, slug)
        except Stop as stop:
            print("%s: %s" % (slug, stop.line))
            bad += 1
            continue
        problem = scope_problem(who["scopes"])
        if problem:
            # Refused, plainly: a card waiting on this person stays orange until the app is fixed.
            return EXIT_LOGIN, "FAILED: %s: %s." % (slug, problem), revoke_help(slug, cfg) + " Until then nothing is written for them."
        person = cfg["people"].get(slug) or {}
        if not who["open_id"]:
            print("%s: lark-cli does not say whose this Base login is (no open_id); nothing is written for them. Next: run "
                  "`lark-cli --version` and report it with this line." % slug)
            bad += 1
            continue
        if not person.get("login_open_id"):
            # Paired before the login's own id was read right: filled from their own profile, no new scan.
            person["login_open_id"] = who["open_id"]
            save_config(cfg)
            print("%s: the login's own id was missing; filled from this computer's login (no new scan needed)" % slug)
        elif person["login_open_id"] != who["open_id"]:
            print("%s: the Base login on this computer is someone else's account; nothing is written for them. Next: "
                  "python3 watcher.py pair --home %s --person %s, and %s scans the code on their own phone." % (
                      slug, shlex.quote(home), slug, slug))
            bad += 1
            continue
        print("%s: Base login holds the five permissions, nothing else" % slug)
    waw = wa_problem(cfg)
    if waw:
        print("WhatsApp: %s. Next: open WhatsApp Desktop; give node Full Disk Access (prepare-schedule says how)." % waw)
        bad += 1
    if bad:
        return EXIT_CONFIG, "FAILED: %d thing%s above to fix." % (bad, "" if bad == 1 else "s"), "fix them in the order printed, then run check again."
    rp.write_json(os.path.join(home, "state", "check-passed.json"), {"at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return EXIT_OK, "CHECKED: every Watcher on this computer can run.", "python3 watcher.py prepare-schedule --home %s" % shlex.quote(home)


# [status]

def verb_status(args):
    home = home_of(args)
    cfg = load_config(home)
    st = rp.read_json(os.path.join(home, "state", "status.json")) or {}
    hb = rp.read_json(os.path.join(home, "state", "heartbeat.json")) or {}
    if not st:
        # On the company computer it is started with bcos-fixed resume, by the kit's name
        return EXIT_CONFIG, "NOT STARTED: the daemon has written no status yet.", ms.start_words(cfg.get("security_bin"), home, "watcher")
    print("State: %s since %s" % (st.get("state"), st.get("since")))
    for k in ("last_read", "last_draft", "last_card", "last_write"):
        print("%s: %s" % (k.replace("_", " ").capitalize(), st.get(k) or "never"))
    for name, s in (st.get("watchers") or {}).items():
        print("%s: %s" % (name, s))
    for route, s in (st.get("routes") or {}).items():
        print("Route %s: %s" % (route, s))
    if hb:
        print("Heartbeat: %s, %s messages waiting to be read" % (hb.get("at"), hb.get("waiting")))
    if st.get("state") in ("parked", "paused"):
        return int(st.get("exit_code") or EXIT_CONFIG), "FAILED: %s." % st.get("reason"), st.get("next")
    if not rp.daemon_alive(home):
        print("The heartbeat is old: the daemon is not running, or this computer is asleep.")
    return EXIT_OK, "OK", None


# [prepare-schedule]

def plist_for(cfg):
    home = cfg["home"]
    return {"Label": LABEL,
            "ProgramArguments": [cfg["node_bin"], "--disable-warning=ExperimentalWarning", os.path.join(home, "code", "watcher.mjs"), "--home", home],
            "WorkingDirectory": home,
            "StandardOutPath": os.path.join(cfg["log_dir"], "watcher.launchd.log"),
            "StandardErrorPath": os.path.join(cfg["log_dir"], "watcher.launchd.log"),
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "ProcessType": "Interactive",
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


def code_plan():
    """What install writes into <home>/code today: the daemon, its sources, the shared code, and the Python it
    runs for the registry check (this script with pipe.py and remote_port.py beside it). install_code and
    code-status read this one list."""
    pdir = os.path.dirname(os.path.abspath(pipe.__file__))
    return ([(f, os.path.join(DAEMON, f)) for f in DAEMON_FILES]
            + [(os.path.join("sources", f), os.path.join(DAEMON, "sources", f)) for f in SOURCE_FILES]
            + [(os.path.join("shared", f), os.path.join(SHARED, f)) for f in SHARED_FILES]
            + [(os.path.join("pipe", f), os.path.join(pdir, f)) for f in PIPE_FILES]
            + [(os.path.join("remote-port", "remote_port.py"), os.path.abspath(rp.__file__)),
               ("watcher.py", os.path.abspath(__file__)),
               ("package.json", ("text", CODE_PACKAGE))])


def install_code(home):
    """The code plan into <home>/code, with the record of what was written."""
    return mc().write_plan(code_plan(), os.path.join(home, "code"))


def write_launch_files(home, cfg):
    """The drafting settings and the plist, from this computer's config: prepare-schedule and apply-code."""
    rp.write_json(os.path.join(home, "claude-settings.json"), draft_settings(cfg))
    os.makedirs(cfg["log_dir"], exist_ok=True)
    path = os.path.join(home, "%s.plist" % LABEL)
    with open(path, "wb") as fh:
        plistlib.dump(plist_for(cfg), fh)
    return path


def machine(home):
    """What apply-code needs to know about this computer's Watcher."""
    cfg = load_config(home)

    def busy():
        hb = mc().live_beat(home) or {}  # a stopped machine's last beat never reads as busy
        if hb.get("drafting") or (hb.get("waiting") or 0) > 0:
            return "is drafting cards from messages that came in (or has some waiting to be drafted)"
        return None
    return {"home": home, "name": "Watcher on %s" % cfg.get("machine", "this computer"), "kind": "watcher",
            "labels": [LABEL], "daemon": True, "plan": code_plan(), "busy": busy, "lock": None,
            "regenerate": lambda: write_launch_files(home, cfg),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "check_note": "it reads each watched source and the tables it writes to, and sends nothing.",
            "log_file": cfg.get("log_file")}


# The drafting runs' own settings: no hook of his ever runs inside one (a hook that waits for the
# GUI never returns under launchd), and no tool is allowed by any rule.
DRAFT_SETTINGS = {"disableAllHooks": True, "permissions": {"deny": ["Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Glob", "Grep"]}}


def draft_settings(cfg):
    """DRAFT_SETTINGS, with the API key switch's helper when this computer's switch is on."""
    return rp.route.with_helper(DRAFT_SETTINGS, rp.route.read_route(), cfg.get("security_bin"))


def verb_prepare(args):
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("node", cfg["node_bin"]), ("the log folder", cfg["log_dir"])):
        if pipe.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    if not cfg.get("people", {}).get(cfg.get("owner"), {}).get("chat_id"):
        return EXIT_CONFIG, "FAILED: the owner is not paired yet.", "python3 watcher.py pair --home %s --person %s --owner ..." % (
            shlex.quote(home), cfg.get("owner"))
    install_code(home)
    path = write_launch_files(home, cfg)
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    route_a = any(w["route"] == "whatsapp" for w in cfg.get("watchers", []))
    print("Prepared, loaded nothing. In this order:")
    if route_a:
        print("  1. Full Disk Access for node (WhatsApp Desktop's database is in a folder macOS guards):")
        print("     System Settings > Privacy & Security > Full Disk Access > + > Cmd+Shift+G > %s" % cfg["node_bin"])
        print("     (A node upgrade can undo it; the Watcher then says it cannot read WhatsApp.)")
    print("  2. Start the Watcher (it starts again after a reboot):")
    print("     cp %s %s" % (shlex.quote(path), agent))
    print("     launchctl bootstrap gui/$(id -u) %s" % agent)
    print("  3. Watch %s for 'daemon.start'." % cfg["log_file"])
    if not os.path.exists(os.path.expanduser("~/Library/LaunchAgents/%s.plist" % rp.BACKUP_LABEL)):
        print("  4. The daily backup: this computer has none yet. Run my-second-brain's backup.py prepare-schedule and its lines too.")
    print("Stop: launchctl bootout gui/$(id -u)/%s, then move %s out of ~/Library/LaunchAgents (that is what survives a reboot)." % (LABEL, agent))
    return EXIT_OK, "PREPARED: %s" % path, None


# [remove]

def verb_remove(args):
    home = home_of(args)
    cfg = load_config(home)
    if args.watcher:
        name = " ".join(args.watcher.split())
        keep = [w for w in cfg.get("watchers", []) if w["name"].casefold() != name.casefold()]
        if len(keep) == len(cfg.get("watchers", [])):
            return EXIT_CONFIG, "FAILED: no Watcher named %r on this computer." % name, "status lists them."
        cfg["watchers"] = keep
        if (cfg.get("forward_watcher") or "").casefold() == name.casefold():
            cfg.pop("forward_watcher", None)
            print("Forwarding into the bot now goes to no Watcher: a forwarded message is dropped until add-watcher names one with forward.")
        save_config(cfg)
        return EXIT_OK, "REMOVED: %s from this computer's list; its cards and ledger stay." % name, \
            "restart the Watcher (launchctl kickstart -k gui/$(id -u)/%s), then the Chief runs registry.py remove-machine --name \"%s\"." % (LABEL, name)
    if args.person:
        slug = args.person
        d = os.path.join(home, "logins", slug)
        if slug not in cfg.get("people", {}):
            return EXIT_CONFIG, "FAILED: %s is not paired on this computer." % slug, "check the id with status."
        in_use = [w["name"] for w in cfg.get("watchers", []) if slug in (w["confirmer"], w.get("backup"))]
        if in_use:
            return EXIT_CONFIG, "FAILED: %s still confirms for %s." % (slug, ", ".join(in_use)), \
                "the Chief names someone else in the Machine Registry, add-watcher again with them, then remove this person."
        if os.path.isdir(d) and os.path.exists(os.path.join(d, LOGIN_MARK)):
            shutil.rmtree(d)
        cfg["people"].pop(slug, None)
        save_config(cfg)
        print("%s's Base login on this computer is gone (their folder under logins/)." % slug)
        return EXIT_OK, "REMOVED: %s." % slug, \
            "the Watcher app's Secret is reset only when the Machine Registry's Secret seen by names them (handover.py leave says " \
            "which); then the owner resets it in the developer console and types the new one: " \
            "security add-generic-password -U -s %s -a %s -w" % (cfg["keychain_service"], cfg["keychain_account"])
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    print("To stop the Watcher on this computer (the owner runs these):")
    print("  launchctl bootout gui/$(id -u)/%s" % LABEL)
    print("  mv %s %s   (moved out, so a reboot does not start it again)" % (agent, shlex.quote(home)))
    print("Then, for each Watcher: the Chief runs registry.py remove-machine --name \"<Name>\" (it dates the row).")
    print("Left on purpose: the Keychain item %s / %s, the people's logins under %s/logins, and the ledger of what was written."
          % (cfg["keychain_service"], cfg["keychain_account"], home))
    ld = cfg.get("lark_config_dir")
    if ld and os.path.isdir(ld) and os.path.exists(os.path.join(ld, LARK_DIR_MARK)):
        if daemon_running(home):
            return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", "stop it with the lines above, then run remove again."
        shutil.rmtree(ld, ignore_errors=True)
        print("Cleared lark-cli's working folder %s (its event bus only; no key was in it)." % ld)
    return EXIT_OK, "REMOVAL LINES PRINTED.", None


def main(argv=None):
    ap = argparse.ArgumentParser(description="The Watcher on this computer.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--machine", required=True)
    p.add_argument("--app-id", required=True)
    p.add_argument("--login-app-id", help="the app the Confirmers sign in to (default: --app-id)")
    p.add_argument("--registry-state", required=True)
    p.add_argument("--owner", help="the owner's short id (default: owner)")
    p.add_argument("--lang", choices=["zh", "en"], default="zh")
    p.add_argument("--model-draft", default="sonnet")
    p.add_argument("--model-check", default="opus")
    for b in ("node", "lark", "claude", "python"):
        p.add_argument("--%s-bin" % b)
    p.add_argument("--log-dir", help=argparse.SUPPRESS)
    p.add_argument("--lark-config-dir")
    for hidden in ("--security-bin", "--token-url", "--schema-path", "--test-env", "--timing", "--wa-db", "--wa-media"):
        p.add_argument(hidden, help=argparse.SUPPRESS)
    a = sub.add_parser("add-watcher")
    a.add_argument("--home")
    a.add_argument("--spec", required=True)
    q = sub.add_parser("pair")
    q.add_argument("--home")
    q.add_argument("--person", required=True)
    q.add_argument("--name", required=True)
    q.add_argument("--owner", action="store_true")
    q.add_argument("--timeout", type=int, default=600)
    q.add_argument("--code", help=argparse.SUPPRESS)
    r = sub.add_parser("remove")
    r.add_argument("--home")
    r.add_argument("--person")
    r.add_argument("--watcher")
    for verb in ("check", "status", "prepare-schedule", "groups", "preflight"):
        sub.add_parser(verb).add_argument("--home")
    if mc():
        mc().add_verbs(sub, home_required=False)
    args = ap.parse_args(argv)
    if args.verb in ("code-status", "apply-code"):
        return mc().run_verb(args, HERE, home_of(args), "watcher.py", machine, (Stop, pipe.Stop))
    fn = {"configure": verb_configure, "add-watcher": verb_add_watcher, "pair": verb_pair, "check": verb_check,
          "status": verb_status, "prepare-schedule": verb_prepare, "remove": verb_remove, "groups": verb_groups,
          "preflight": verb_preflight}[args.verb]
    try:
        res = fn(args)
    except (Stop, pipe.Stop) as stop:
        res = (stop.code, stop.line, stop.nxt)
    if res is None:
        return EXIT_OK
    code, line, nxt = res
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    if mc():
        mc().tail(args, HERE, home_of(args), code_plan, ("check", "pair", "add-watcher", "remove", "preflight"))
    return code


if __name__ == "__main__":
    sys.exit(main())
