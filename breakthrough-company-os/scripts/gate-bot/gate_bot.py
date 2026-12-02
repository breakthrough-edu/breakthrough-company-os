#!/usr/bin/env python3
"""A Gate bot on this computer: configure, check, schedule, logins, remove.

One Gate bot per purpose, each its own Lark app, its own group and its own menu (the Actions lines of
its Machine Registry row). The Chief's half (the app, the group, the roster, stamps, the registry
row, the shares) is my-second-brain's references/add-a-gate-bot.md; this script is the company side,
run as the bot user on the company computer (or under the Chief's own user, to try it on a Mac).

USAGE
    python3 gate_bot.py configure --name "<Name>" --machine "<computer>" --app-id cli_... --registry-state <file>
    python3 gate_bot.py check --home <home>
    python3 gate_bot.py check --chief --profile <Chief's lark-cli profile> --registry-state <file> --name "<Name>" --app-id cli_...
                                [--export <the console's Export of the app>]   (compared with the Gate list)
    python3 gate_bot.py status --home <home>
    python3 gate_bot.py prepare-schedule --home <home>          (writes the plist, loads nothing)
    python3 gate_bot.py logins --home <home> [--remove <person id> | --remove-all]
    python3 gate_bot.py remove --home <home>                     (prints the removal order; changes nothing but its own lark-cli folder)

EXIT
    0 ok · 2 usage, config or registration · 3 lark-cli refused or did not answer · 4 schema version
    mismatch · 7 a key is missing or a person's login holds more than it may · 9 a model run broke the
    cage. Every FAILED line is followed by a Next: line.

The App Secret is read by the daemon from the key store (the login Keychain, or the company computer's
key files through --security-bin) and piped straight into lark-cli: never on a command line, never in
a file, never printed, never logged. This script only checks that the item is there (no -w).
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

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, *candidates):
    """pipe.py, remote_port.py and the shared Python readers, by path: beside this folder in the repo,
    under <home>/code once installed."""
    for c in candidates:
        p = os.path.normpath(os.path.join(HERE, c))
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    sys.stdout.write("FAILED: %s is missing next to gate_bot.py.\nNext: install breakthrough-company-os again.\n" % name)
    sys.exit(2)


pipe = _load("pipe", "../pipe/pipe.py", "pipe/pipe.py")
rp = _load("remote_port", "../remote-port/remote_port.py", "remote-port/remote_port.py")
rr = _load("registry_rules", "../shared/registry_rules.py", "shared/registry_rules.py")
ms = _load("machine_status", "../shared/machine_status.py", "shared/machine_status.py")
la = _load("lark_api", "../shared/lark_api.py", "shared/lark_api.py")
app_scopes = _load("app_scopes", "../shared/app_scopes.py", "shared/app_scopes.py")

# Every name this script takes from the four, in one place. dev/gate-bot-accept.py fails if a file stops
# defining one of them, so a rename there cannot break the Gate bot silently.
FROM_PIPE = ("Stop", "slug_of", "protected_part")
FROM_REMOTE_PORT = ("Stop", "load_schema", "read_secret", "token", "app_env", "lark_app", "parse", "read_json", "write_json",
                    "socket_bytes", "SOCKET_LIMIT", "route", "run_quiet", "clean_env")
FROM_REGISTRY_RULES = ("registry_from_state", "read_registry", "text_of", "first", "_norm", "_fields", "_user_ids", "person_of",
                       "super_admins", "free_plan", "waits_for_pro", "role_name")
FROM_MACHINE_STATUS = ("read_status", "read_beat", "daemon_running", "start_words")
_lost = ["%s: %s" % (f, n) for f, mod, names in (("pipe.py", pipe, FROM_PIPE), ("remote_port.py", rp, FROM_REMOTE_PORT),
                                                ("registry_rules.py", rr, FROM_REGISTRY_RULES), ("machine_status.py", ms, FROM_MACHINE_STATUS))
         for n in names if not hasattr(mod, n)]
if _lost:
    sys.stderr.write("FAILED: gate_bot.py takes names that are no longer defined (%s).\n"
                     "Next: rename them in gate_bot.py too (the FROM_ lists and their uses).\n" % ", ".join(_lost))
    sys.exit(2)

DAEMON = os.path.join(HERE, "daemon")
SHARED = os.path.normpath(os.path.join(HERE, "..", "shared"))
DAEMON_FILES = ("gate-bot.mjs", "words.mjs", "cards.mjs", "model.mjs", "filter.mjs", "company.mjs", "wiki.mjs", "selfcheck.mjs",
                "admission.mjs", "route.mjs", "approvals.mjs", "undo.mjs", "scopes.json", "mirror-rule.json")
ITEM_FILES = ("creates.mjs", "changes.mjs", "reads.mjs", "shows.mjs", "answers.mjs", "suggests.mjs", "reports.mjs")
PROMPT_FILES = ("common.md", "route.md", "pick-pages.md", "answer.md", "draft-create.md", "draft-filter.md", "draft-change.md")
SHARED_FILES = ("util.mjs", "lark.mjs", "claude-run.mjs", "material.mjs", "logins.mjs", "card-core.mjs",
                "claude-route.mjs", "claude-route.json", "claude_route.py", "lark_api.py", "app_scopes.py",
                "person-base.mjs", "ledger.mjs", "heartbeat.mjs", "registry.mjs", "requests.mjs",
                "registry_rules.py", "machine_status.py", "drafting.mjs", "pairing.mjs", "lock.mjs")
PIPE_FILES = ("pipe.py", "adapters.py", "xlsx_reader.py", "registry-schema.json")
CODE_PACKAGE = '{"type": "module", "private": true, "imports": {"#shared/*": "./shared/*"}}\n'
LABEL_PREFIX = "com.breakthrough-company-os.gate-bot"
LARK_DIR_ROOT = "~/.breakthrough-g"
LARK_DIR_MARK = ".breakthrough-g-lark-config"
LOGIN_MARK = ".breakthrough-gate-login"
EXIT_OK, EXIT_CONFIG, EXIT_LARK, EXIT_SCHEMA, EXIT_LOGIN, EXIT_BREACH = 0, 2, 3, 4, 7, 9
Stop = rp.Stop
# The model runs' own settings: no hook of anyone's runs inside one, and no tool is allowed by any rule.
MODEL_SETTINGS = {"disableAllHooks": True, "permissions": {"deny": ["Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Glob", "Grep"]}}


def _scopes():
    for c in (os.path.join(DAEMON, "scopes.json"), os.path.join(HERE, "scopes.json")):
        if os.path.exists(c):
            with open(c) as fh:
                return json.load(fh)
    sys.stdout.write("FAILED: scopes.json is missing next to gate_bot.py.\nNext: install breakthrough-company-os again.\n")
    sys.exit(2)


SCOPES = _scopes()


# [names, paths, config]

def slug_of(name, schema):
    rule = schema["gate_bot_keychain"]
    return pipe.slug_of(name, {"slug": dict(schema["pipe_keychain"]["slug"], empty=rule["slug_empty"])})


def keychain_item(name, schema):
    rule = schema["gate_bot_keychain"]
    return rule["service"], rule["account"].format(slug=slug_of(name, schema))


def label_of(cfg):
    return "%s.%s" % (LABEL_PREFIX, cfg["slug"])


def default_home(slug):
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/gate-bot/%s" % slug)


def default_lark_dir(home):
    return os.path.expanduser("%s/%s" % (LARK_DIR_ROOT, hashlib.sha256(home.encode()).hexdigest()[:8]))


def load_config(home):
    cfg = rp.read_json(os.path.join(home, "config.json"))
    if not cfg:
        raise Stop(EXIT_CONFIG, "FAILED: no Gate bot is configured in %s." % home, "configure it first: python3 gate_bot.py configure ...")
    cfg["home"] = home
    return cfg


def save_config(cfg):
    rp.write_json(os.path.join(cfg["home"], "config.json"), {k: v for k, v in cfg.items() if k != "home"})


def home_of(args):
    if not getattr(args, "home", None):
        raise Stop(EXIT_CONFIG, "FAILED: --home is required.", "pass the home configure printed.")
    return os.path.abspath(os.path.expanduser(args.home))


# [configure]

def verb_configure(args):
    schema = rp.load_schema(args.schema_path)
    name = " ".join(args.name.split())
    if not name:
        return EXIT_CONFIG, "FAILED: --name is the Gate bot's Name, as in its Machine Registry row.", "pass it."
    if not re.match(r"^cli_[0-9a-z]+$", args.app_id or ""):
        return EXIT_CONFIG, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the App ID."
    st = rp.read_json(args.registry_state)
    tabs = (st or {}).get("tables") or {}
    if not st or not st.get("complete", True) or "machine" not in tabs or "staff" not in tabs:
        return EXIT_CONFIG, "FAILED: the registry in %s has no Machine Registry or Staff Roster yet." % args.registry_state, \
            "the Chief adds them first (my-second-brain references/add-a-gate-bot.md)."
    reg = rr.registry_from_state(st)
    if not reg["operations"]["base"] or not reg["operations"]["requests"]:
        return EXIT_CONFIG, "FAILED: the registry state names no Operations Base with a Requests table.", \
            "the Chief runs org.py add-operations first (a Gate bot writes its requests there)."
    slug = slug_of(name, schema)
    home = os.path.abspath(os.path.expanduser(args.home or default_home(slug)))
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
            "allows at most 103." % (lark_dir, n), "pass --lark-config-dir with a shorter folder, for example %s/g." % LARK_DIR_ROOT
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
    service, account = keychain_item(name, schema)
    old = rp.read_json(os.path.join(home, "config.json")) or {}
    cfg = dict(old)
    cfg.update({
        "name": name, "slug": slug, "machine": " ".join(args.machine.split()), "app_id": args.app_id, "lang": args.lang,
        "node_bin": node, "lark_bin": lark, "claude_bin": claude, "python_bin": python,
        "path": ":".join(path_dirs + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "keychain_service": service, "keychain_account": account,
        "log_file": os.path.join(log_dir, "gate-bot-%s.log" % slug), "log_dir": log_dir, "lark_config_dir": lark_dir,
        "registry": {"base": reg["base"], "tables": {k: v for k, v in reg["tables"].items() if k in ("info", "table", "machine", "brain", "staff")}},
        "data_hub": reg["data_hub"],
        "intake_base": (st.get("intake_base") or {}).get("token"),
        "operations": {"base": reg["operations"]["base"], "requests": reg["operations"]["requests"]},
        "model_draft": args.model_draft, "model_answer": args.model_answer, "model_route": args.model_route,
        "lark_web": args.lark_web,
    })
    for key in ("security_bin", "token_url", "schema_path", "settings_file"):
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
        fh.write("lark-cli's working folder for the Gate bot %s (home %s). remove clears it.\n" % (name, home))
    cfg["home"] = home
    save_config(cfg)
    print("Home: %s" % home)
    print("lark-cli's working folder: %s (its event socket path is %d bytes; macOS allows 103)" % (lark_dir, n))
    print("Key item for the App Secret: %s / %s" % (service, account))
    if cfg.get("security_bin"):
        print("On the company computer the owner installs it with the fixed \"install a key\" script (it asks; never in a chat).")
    else:
        print("The owner types it in Terminal (it asks for the Secret; paste it there, never into a chat):")
        print("  security add-generic-password -U -s %s -a %s -w" % (service, account))
    print(rp.route.describe(rp.route.read_route(), cfg.get("security_bin")))
    return EXIT_OK, "CONFIGURED: the Gate bot '%s' in %s." % (name, home), \
        "python3 gate_bot.py check --home %s" % shlex.quote(home)


# [the app, as itself]

def app_run(cfg, schema=None):
    """run(args) -> lark-cli's answer, as the Gate bot's own app (the daemon's identity). A missing scope's
    Next names the one on the Gate list. run.scopes() -> the app's own scopes as Lark lists them
    (shared/app_scopes.py), asked the same way (--as bot)."""
    secret = rp.read_secret(cfg)
    tok = rp.token(cfg, secret)
    env = rp.app_env(cfg, secret, tok)
    run = lambda args: rp.lark_app(cfg, env, args, app_kind="gate", schema=schema)  # noqa: E731
    run.scopes = lambda: rp.lark_app(cfg, env, app_scopes.ARGS, timeout=60)
    return run


CATCH_UP_SCOPE = "im:message.group_msg"


def catch_up_line(home, live=None):
    """Whether the bot reads, on start, what @ it while it was down (catch-up), in one line.
    live: the app's own tenant scopes when check read them (None: not read here)."""
    if CATCH_UP_SCOPE not in (SCOPES.get("app") or []):
        line = "Catch-up: %s" % SCOPES.get("catch_up_off", "off")
    elif live is None:
        line = ("Catch-up: on when the app holds %s (its list was not read here); it answers, once, what @ the bot or replied "
                "to it in the last 24 hours while it was down, and keeps nothing else" % CATCH_UP_SCOPE)
    elif CATCH_UP_SCOPE in live:
        line = ("Catch-up: on (the app holds %s): on start it answers, once, what @ the bot or replied to it in the last 24 hours "
                "while it was down, and keeps nothing else" % CATCH_UP_SCOPE)
    else:
        line = ("Catch-up: OFF until %s is added to the app (it is on the Gate list: see the MISSING line), so a message sent "
                "while the bot was down is not read later" % CATCH_UP_SCOPE)
    st = rp.read_json(os.path.join(home, "state", "status.json")) or {}
    cu = st.get("catchup") or {}
    if cu.get("state") == "failed":
        line += "; the last start's catch-up FAILED at %s: %s. Next: %s" % (cu.get("at"), cu.get("why"), cu.get("next"))
    elif cu.get("state") == "on" and cu.get("at"):
        line += "; the last start read %s, answered %s%s" % (cu.get("read"), cu.get("new"),
                                                             " (it hit its page cap: older ones were not read)" if cu.get("capped") else "")
    if st.get("ignored"):
        by = st.get("ignored_by") or {}
        line += ". Messages dropped unread since the last start: %s" % st["ignored"]
        if by:
            # The count split by kind, never a text or a sender.
            line += " (not for the bot %s, the bot's own %s, other %s)" % (by.get("not_for_bot", 0), by.get("own", 0), by.get("other", 0))
    return line


STATUS_EVERY_MIN = 5


def _utcnow():
    """Now, or the tests' clock (RP_CLOCK_FILE: milliseconds since the epoch), as shared/util.mjs reads it."""
    f = os.environ.get("RP_CLOCK_FILE")
    if f:
        try:
            with open(f) as fh:
                return datetime.datetime.fromtimestamp(int(fh.read().strip()) / 1000, datetime.timezone.utc)
        except (OSError, ValueError):
            pass
    return datetime.datetime.now(datetime.timezone.utc)


def status_age_line(home, now=None):
    """How old status.json is. The running bot rewrites it at least every 5 minutes."""
    st = rp.read_json(os.path.join(home, "state", "status.json")) or {}
    at = st.get("updated_at")
    if not at:
        return "Status file: %s" % ("none yet (the bot has not started)" if not st else
                                     "written by an older bot with no updated_at, so how old it is cannot be told")
    try:
        t = datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return "Status file: its updated_at (%s) does not read as a time" % at
    now = now or _utcnow()
    mins = max(0, int((now - t).total_seconds() // 60))
    line = "Status file: written %d minute%s ago (%s), state %s" % (mins, "" if mins == 1 else "s", at, st.get("state"))
    if st.get("state") in ("running", "starting") and mins > 2 * STATUS_EVERY_MIN:
        line += "; a running bot rewrites it every %d minutes, so the bot is not running now or this computer slept" % STATUS_EVERY_MIN
    return line


def plan_line(plan, free, fp):
    """The company's Lark plan, as Registry Info holds it, and what it means for the menu."""
    if not free:
        return "Lark plan: %s (from Registry Info): every menu line can run" % plan
    said = "not recorded in Registry Info, so it counts as the free plan" if plan == "unknown" else "%s (from Registry Info)" % plan
    return ("Lark plan: %s. The %s lines wait for Pro (they act as the staff member in the Data Hub, which needs Lark's staff roles): "
            "the bot ignores them and offers only %s" % (said, ", ".join(fp["waits"]), ", ".join(fp["offers"])))


def app_scope_problems(run, schema):
    """The app's own tenant scopes against the Gate list, as Lark itself lists them (shared/app_scopes.py).
    (verdict, lines, the app's granted tenant scopes or None)."""
    return app_scopes.check("gate", schema, run.scopes, Stop)


def person_env(cfg, slug):
    env = {"HOME": os.environ.get("HOME", os.path.expanduser("~")), "USER": os.environ.get("USER", ""),
           "LOGNAME": os.environ.get("LOGNAME", os.environ.get("USER", "")), "SHELL": "/bin/zsh",
           "PATH": cfg["path"], "LANG": os.environ.get("LANG", "en_US.UTF-8"),
           "LARKSUITE_CLI_CONFIG_DIR": os.path.join(cfg["home"], "logins", slug),
           "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1", "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1"}
    env.update(cfg.get("test_env") or {})
    return env


def granted_scopes(obj):
    found = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if re.match(r"^(scope|scopes|granted_scopes)$", k):
                    if isinstance(v, str):
                        found.extend(x for x in re.split(r"[\s,]+", v) if x)
                    elif isinstance(v, list):
                        found.extend(str(x) for x in v if isinstance(x, str))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return found or None


def scope_problem(scopes):
    if scopes is None:
        return "lark-cli did not say which permissions the login holds"
    extra = sorted(set(scopes) - set(SCOPES["person"]) - set(SCOPES["lark_own"]))
    if extra:
        return "the login holds more than a Gate bot asks for: %s" % " ".join(extra)
    lack = sorted(set(SCOPES["person"]) - set(scopes))
    if lack:
        return "the login lacks %s" % " ".join(lack)
    return None


def login_status(cfg, slug):
    try:
        p = subprocess.run([cfg["lark_bin"], "auth", "status", "--json", "--profile", "gate-%s" % slug], capture_output=True,
                           text=True, env=person_env(cfg, slug), timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    obj = rp.parse(p.stdout) or rp.parse(p.stderr)
    return obj if p.returncode == 0 and obj else None


# Lark's answers that mean the login itself no longer works: token expired or invalid, refresh token expired,
# no user login (lark-cli 1.0.97's codes, as the Watcher and the Gate bot's own login reader meet them).
LOGIN_DEAD_CODES = (20003, 99991668, 99991677)


def login_live(cfg, slug):
    """(True, None) when Lark answers a verified check as this login; (False, Lark's words) when it says
    the login no longer works; (None, why) when no answer came, so nothing is proven either way."""
    try:
        p = subprocess.run([cfg["lark_bin"], "auth", "status", "--json", "--verify", "--profile", "gate-%s" % slug], capture_output=True,
                           text=True, env=person_env(cfg, slug), timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "lark-cli's verified check did not answer in 60 seconds"
    except OSError as exc:
        return None, "lark-cli's verified check could not be started (%s)" % exc.__class__.__name__
    obj = rp.parse(p.stdout) or rp.parse(p.stderr) or {}
    err = obj.get("error") if isinstance(obj.get("error"), dict) else None
    u = (obj.get("identities") or {}).get("user") if isinstance(obj.get("identities"), dict) else None
    if p.returncode == 0 and isinstance(u, dict) and u.get("available") is not False \
            and not re.search(r"expired|invalid|revoked", str(u.get("tokenStatus") or ""), re.I):
        return True, None
    if isinstance(u, dict) and re.search(r"expired|invalid|revoked", str(u.get("tokenStatus") or ""), re.I):
        return False, "token %s" % u.get("tokenStatus")
    # Only a refusal about the login itself says it is dead; any other failure (a timeout, Lark down) proves nothing.
    if err and (err.get("code") in LOGIN_DEAD_CODES or re.search(r"expired|invalid|revoked|authenticat|token", "%s %s %s" % (
            err.get("type"), err.get("subtype"), err.get("message")), re.I)):
        return False, "Lark code %s: %s" % (err.get("code"), err.get("message"))
    if err:
        return None, "Lark code %s: %s" % (err.get("code"), err.get("message"))
    return None, "lark-cli's verified check gave no answer it could read (exit %d)" % p.returncode


# Naming the route is not proving the login. The bot's own one-word probe (shared/logins.mjs claudeProbe, the
# same arguments) is run once: it says which login answered, or that Claude says nobody is logged in, or, when no
# answer can be read, "held, not proven live" (the same rule as for Lark logins).
CLAUDE_PROBE = ["-p", "Reply with the single word OK.", "--output-format", "stream-json", "--verbose", "--strict-mcp-config",
                "--setting-sources", "user", "--tools", "Read", "--max-turns", "1"]
CLAUDE_LOGIN_WORDS = re.compile(r"not logged in|/login|log ?in|oauth|expired|authenticat|invalid api key|credit", re.I)


def claude_live(cfg, home, route):
    # (True, words) when the probe answered; (False, Claude's words) when it answered that no login works;
    # (None, why) when no answer could be read.
    args = [cfg["claude_bin"]] + CLAUDE_PROBE
    if route.get("api_key"):
        args += ["--settings", os.path.join(home, "claude-settings.json")]
    os.makedirs(os.path.join(home, "state"), exist_ok=True)
    rc, out, err = rp.run_quiet(args, rp.clean_env(cfg), 120, cwd=os.path.join(home, "state"))
    if rc in (-1, -2):
        return None, "the one-word check did not run (%s)" % ("no answer in 120 seconds" if rc == -1 else err)
    rp.route.record_stream_cost(route, "check", out)
    rp.route.record_stream_rate_limit(route, out)  # the usage reading (each run's rate_limit_event)
    init = result = None
    for line in (out or "").splitlines():
        ev = rp.parse(line)
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init" and init is None:
            init = ev
        elif ev.get("type") == "result":
            result = ev
    said = str((result or {}).get("result") or "").strip().replace("\n", " ")[:120]
    source = (init or {}).get("apiKeySource")
    who = "the API key (%s)" % source if source and source != "none" else "this computer's Claude subscription login"
    if result and result.get("is_error") is False and rc == 0:
        return True, "a one-word run answered as %s" % who
    if result and result.get("is_error") and CLAUDE_LOGIN_WORDS.search(said):
        return False, said or "no words"
    if result:
        return None, "the one-word run ended with an error that is not about the login (%s)" % (said or "exit %d" % rc)
    return None, "the one-word run gave no answer it could read (exit %d)" % rc


# [check]

def registry_problems(cfg, run, schema):
    """Gates 1, 2, 3, 7, 8 (the registry's half), read as the app. (problem, view)."""
    reg = {"base": cfg["registry"]["base"], "tables": cfg["registry"]["tables"]}
    r = rr.read_registry(run, reg, schema, cfg["name"], "Gate bot", cfg["data_hub"], staff=True)
    if not r["ok"]:
        return (r.get("exit", EXIT_CONFIG), "FAILED: %s." % r["why"], r["next"]), None
    f = rr._fields(r["me"])
    chat = rr.text_of(f.get("Chat")).strip()
    if not re.match(r"^oc_[A-Za-z0-9]+$", chat):
        return (EXIT_CONFIG, "FAILED: '%s' has no group id (oc_...) in its Chat cell." % cfg["name"],
                "the Chief fills it: registry.py register-machine --chat oc_..."), None
    machine = rr.text_of(f.get("Machine")).strip()
    if rr._norm(machine) != rr._norm(cfg["machine"]):
        return (EXIT_CONFIG, "FAILED: the Machine Registry says '%s' runs on %s, not %s." % (cfg["name"], machine or "no computer", cfg["machine"]),
                "the Chief corrects the Machine cell, or configure this computer with that name."), None
    return None, dict(r, chat=chat)


WAITS = "waits for Pro"


def line_report(view, waits=()):
    """Each Actions line: on, or off and why (gates 3, 7, 8). A line whose verb is in `waits` (the plan is
    free or not known) is off with WAITS as its why, and is not a fault."""
    tables = {}
    for t in view["tables"]:
        tf = rr._fields(t)
        tables[rr._norm(rr.text_of(tf.get("Table")))] = tf
    roster = view["staff"] or []
    active = [r for r in roster if rr.text_of(rr.first(rr._fields(r).get("Status"))).strip() == "Active"]

    def ok_approver(uid):
        hit = [r for r in active if rr.person_of(r) == uid]
        return len(hit) == 1 and rr.role_name(rr._fields(hit[0]).get("Role")) in ("Chief", "Lead", "Manager")
    out = []
    for g in view["actions"]["grants"]:
        why = None
        if g["verb"] in waits:
            out.append((g["line"], WAITS))
            continue
        if g["verb"] not in ("answers", "suggests", "reports"):
            t = tables.get(rr._norm(g["table"]))
            if not t:
                why = "%s is not in the Table Registry" % g["table"]
            elif g["verb"] in ("creates", "changes"):
                role = rr.text_of(rr.first(t.get("Role"))).strip()
                if role != "Source":
                    why = "%s is a %s; a Gate bot adds and changes Source tables only" % (g["table"], role or "table with no Role")
                elif rr.text_of(t.get("Approval")).strip():
                    a, b = (rr._user_ids(t.get("Approver")) or [None])[0], (rr._user_ids(t.get("Backup approver")) or [None])[0]
                    if not a or not b or not rr.text_of(t.get("Overdue hours")).strip():
                        why = "%s needs approval, and its Approver, Backup approver or Overdue hours is empty" % g["table"]
                    elif not ok_approver(a) or not ok_approver(b):
                        why = "%s's Approver and Backup approver must be Active on the Staff Roster as Chief, Lead or Manager" % g["table"]
        out.append((g["line"], why))
    for b in view["actions"]["bad"]:
        out.append((b["line"], "it does not read: %s" % b["why"]))
    return out


def lark_problems(cfg, run, chat):
    """Gates 4 and 6, as the app."""
    # The wiki-space fence fails closed. A refused or unreadable answer is not
    # "no space": the check fails, naming Lark's answer, and the daemon will not start either.
    try:
        d = run(la.api_args("GET", "/open-apis/wiki/v2/spaces", params={"page_size": 10}))
    except Stop as stop:
        return EXIT_LARK, "FAILED: whether the app is a member of a wiki space could not be read, so the bot may not start (the wiki-space " \
            "fence). %s" % stop.line.replace("FAILED: ", "", 1), stop.nxt
    if la.list_of(d, "items"):
        return EXIT_CONFIG, "FAILED: the app is a member of a wiki space; a Gate bot reads only the folders shared to it.", \
            "the Chief takes the app out of every wiki space."
    print("Wiki spaces: the app is a member of none")
    for label, base in (("the Data Hub", cfg.get("data_hub")), ("the Intake Base", cfg.get("intake_base"))):
        if not base:
            continue
        try:
            run(["base", "+table-list", "--base-token", base])
            return EXIT_CONFIG, "FAILED: the app itself can read %s; it must reach it only as the person talking to it." % label, \
                "the Chief takes the app off %s." % label
        except Stop as stop:
            # Only a permission refusal is "cannot open"; a timeout or any other failure is no answer,
            # and the fence fails closed, as the wiki half does.
            if stop.kind != "denied":
                return EXIT_LARK, "FAILED: whether the app itself can read %s could not be told, so the bot may not start (the Data Hub fence). %s" % (
                    label, stop.line.replace("FAILED: ", "", 1)), stop.nxt
        # add-a-gate-bot.md B promises this line.
        print("%s: the app itself cannot open it (Lark refused it), so the bot reaches it only as the person talking to it"
              % label.replace("the ", "", 1))
    try:
        info = run(la.api_args("GET", "/open-apis/im/v1/chats/%s" % chat))
    except Stop as stop:
        return EXIT_LARK, "FAILED: the group %s could not be read as the bot. %s" % (chat, stop.line.replace("FAILED: ", "", 1)), \
            stop.nxt or "add the bot to the group, then check again."
    info = la.reply_data(info)
    if info.get("external") in (True, "true") or "external" in str(info.get("chat_tag") or "").lower():
        return EXIT_CONFIG, "FAILED: its group is an external group; a Gate bot runs only in an internal group.", \
            "make an internal group for it and register that Chat."
    try:
        d = run(la.api_args("GET", "/open-apis/im/v1/chats/%s/members/is_in_chat" % chat))
        if la.reply_data(d).get("is_in_chat") is not True:
            return EXIT_CONFIG, "FAILED: the bot is not in its group.", "add the bot to the group, then check again."
    except Stop as stop:
        return EXIT_LARK, "FAILED: whether the bot is in its group could not be read. %s" % stop.line.replace("FAILED: ", "", 1), \
            stop.nxt or "add the bot to the group, then check again."
    return None


def verb_check(args):
    if args.founder:
        return founder_check(args)
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("lark-cli's folder", cfg["lark_config_dir"]), ("the log folder", cfg["log_dir"])):
        if pipe.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    own = rp.read_json(os.path.join(cfg["lark_config_dir"], "config.json")) or {}
    if own.get("profiles") or own.get("apps"):
        return EXIT_CONFIG, "FAILED: lark-cli's folder for the bot holds a profile; it could stand in for the bot's own app.", \
            "remove that profile from %s (only the people's folders under logins/ hold profiles)." % cfg["lark_config_dir"]
    p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                        "-a", cfg["keychain_account"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        return EXIT_LOGIN, "FAILED: the key store has no item %s / %s." % (cfg["keychain_service"], cfg["keychain_account"]), \
            "the owner installs the App Secret (add-a-gate-bot.md, the key step)."
    print("Key item: there")
    r = rp.route.read_route()
    print(rp.route.describe(r, cfg.get("security_bin")))
    have = rp.read_json(os.path.join(home, "claude-settings.json"))
    for code, why, nxt in rp.route.problems(r, have, cfg.get("security_bin"), check_settings=have is not None):
        return (EXIT_LOGIN if code == "no-key" else EXIT_CONFIG), "FAILED: %s." % why, \
            nxt if code != "settings" else "python3 gate_bot.py prepare-schedule --home %s, then check again" % shlex.quote(home)
    live, said = claude_live(cfg, home, r)
    if live is False:
        return EXIT_LOGIN, "FAILED: Claude answered that no login works on this computer (%s)." % said, \
            "log Claude in as the user the bot runs as (`claude auth login`, or the API key switch), then check again. Until then the bot " \
            "answers a message with the 'received' line and keeps it for later."
    print("Claude login: %s" % ("live (%s)" % said if live else "held, not proven live (%s)" % said))
    schema = rp.load_schema(cfg.get("schema_path"))
    os.environ.update(cfg.get("test_env") or {})
    run = app_run(cfg, schema)
    problem, view = registry_problems(cfg, run, schema)
    if problem:
        return problem
    plan = view.get("plan") or "unknown"
    fp = rr.free_plan(schema)
    free = rr.waits_for_pro(plan, schema)
    print(plan_line(plan, free, fp))
    lines = line_report(view, fp["waits"] if free else ())
    for line, why in lines:
        print("%s: %s" % (line, "on" if not why else ("waits for Pro, ignored on this plan" if why == WAITS else "OFF, %s" % why)))
    if not any(why is None for _l, why in lines):
        return EXIT_CONFIG, "FAILED: no menu line of '%s' is on." % cfg["name"], "the Chief fixes the Actions cell and the tables it names."
    lp = lark_problems(cfg, run, view["chat"])
    if lp:
        return lp
    print("Group %s: internal, the bot is in it" % view["chat"])
    people = (rp.read_json(os.path.join(home, "state", "people.json")) or {}).get("people", {})
    bad = 0
    unread = 0
    for slug in sorted(people):
        d = os.path.join(home, "logins", slug)
        if people[slug].get("dead") or not os.path.exists(os.path.join(d, LOGIN_MARK)):
            print("%s: no live login on this computer; they get a new authorization card when they next ask" % slug)
            continue
        st = login_status(cfg, slug)
        # A login check cannot read is not a login that holds too much. Revoking the grant
        # would break a login that may work, so it gets its own words and its own Next.
        if not st:
            print("%s: could not read this login (lark-cli's auth status gave no answer it could read); it is neither proven nor "
                  "refused. Next: run check again as the user the bot runs as, with HOME set (as launchd sets it); if it still "
                  "cannot be read, `gate_bot.py logins --remove %s`, and they authorize again when they next ask." % (slug, slug))
            unread += 1
            continue
        prob = scope_problem(granted_scopes(st))
        if prob and prob.startswith("the login holds more"):
            print("%s: %s; that login is not used. Next: they revoke the app's old grant in Lark's Account Security Center, "
                  "then ask the bot again." % (slug, prob))
            bad += 1
            continue
        if prob:
            print("%s: %s; that login is not used. Next: `gate_bot.py logins --remove %s`, and they authorize again when they "
                  "next ask." % (slug, prob, slug))
            unread += 1
            continue
        # What lark-cli holds on disk is not proof the login works. One cheap real call
        # (auth status --verify, a check against Lark's server) says live or expired; no answer says so.
        live, said = login_live(cfg, slug)
        if live is True:
            print("%s: login holds the Gate bot's permissions, nothing else; live (Lark answered a check as this login)" % slug)
        elif live is False:
            print("%s: login holds the Gate bot's permissions, but Lark says it no longer works (%s); they get a new authorization "
                  "card when they next ask" % (slug, said))
        else:
            print("%s: login holds the Gate bot's permissions, nothing else; held, not proven live (%s)" % (slug, said))
    if bad:
        return EXIT_LOGIN, "FAILED: %d login%s above hold more than a Gate bot may." % (bad, "" if bad == 1 else "s"), \
            "nothing is written for them until it is fixed."
    if unread:
        return EXIT_LOGIN, "FAILED: %d login%s above could not be read or lack%s a permission, so check cannot say %s." % (
            unread, "" if unread == 1 else "s", "s" if unread == 1 else "", "it works" if unread == 1 else "they work"), \
            "do what each line above says; nothing is written for them until a login reads."
    verdict, sp, live = app_scope_problems(run, schema)
    print(catch_up_line(home, live))
    print(status_age_line(home))
    if verdict == "fail":
        for x in sp[:-2]:
            print(x)
        return EXIT_CONFIG, sp[-2], sp[-1].replace("Next: ", "", 1)
    print(sp[0])
    off = [line for line, why in lines if why and why != WAITS]
    if off:
        # A line the Chief registered and the bot will not offer is a failed
        # check, never a pass: the owner asked for it.
        return EXIT_CONFIG, "FAILED: %d menu line%s of '%s' %s OFF: %s." % (
            len(off), "" if len(off) == 1 else "s", cfg["name"], "is" if len(off) == 1 else "are", "; ".join("'%s'" % x for x in off)), \
            "the Chief fixes each line (or the table it names) as its OFF reason above says, then check again."
    rp.write_json(os.path.join(home, "state", "check-passed.json"), {"at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    # add-a-gate-bot.md B prepares the schedule, then checks; so a passing check's Next is starting it.
    if os.path.exists(os.path.join(home, "%s.plist" % label_of(cfg))):
        return EXIT_OK, "CHECKED: '%s' can run." % cfg["name"],             "start it with the cp and launchctl lines prepare-schedule printed (on the company computer, its write-install)."
    return EXIT_OK, "CHECKED: '%s' can run." % cfg["name"],         "python3 gate_bot.py prepare-schedule --home %s, then start it with the lines it prints." % shlex.quote(home)


# [check --chief] everything the Chief set up, read back with their own lark-cli login.

def founder_check(args):
    if not (args.profile and args.registry_state and args.name and args.app_id):
        return EXIT_CONFIG, "FAILED: check --chief needs --profile, --registry-state, --name and --app-id.", "pass them."
    schema = rp.load_schema(args.schema_path)
    st = rp.read_json(args.registry_state) or {}
    reg = rr.registry_from_state(st)
    name = " ".join(args.name.split())
    lark_bin = args.lark_bin or shutil.which("lark-cli") or "lark-cli"

    def run(a):
        try:
            p = subprocess.run([lark_bin] + list(a) + ["--as", "user", "--profile", args.profile], capture_output=True, text=True,
                               timeout=120, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Stop(EXIT_LARK, "FAILED: lark-cli did not answer for %s." % " ".join(a[:3]), "run this again once Lark answers: it is safe to repeat.")
        except OSError as exc:
            raise Stop(EXIT_CONFIG, "FAILED: lark-cli could not be started (%s)." % exc.__class__.__name__, "pass --lark-bin with the path `command -v lark-cli` prints.")
        obj = rp.parse(p.stdout) or rp.parse(p.stderr)
        if p.returncode != 0 or not obj or obj.get("ok") is False:
            # Lark's message kept; a missing scope named with the auth line that adds it. A missing scope on
            # the Chief's own login is fixed by the whole re-login line.
            _kind, line, nxt = la.refusal(obj, p.returncode, " ".join(a[:3] if a[:1] == ["api"] else a[:2]), identity=args.profile,
                                          schema=schema, login="founder")
            raise Stop(EXIT_LARK, line, nxt)
        return obj
    missing = []
    r = rr.read_registry(run, {"base": reg["base"], "tables": reg["tables"]}, schema, name, "Gate bot", reg["data_hub"], staff=True)
    if not r["ok"]:
        return r.get("exit", EXIT_CONFIG), "FAILED: %s." % r["why"], r["next"]
    f = rr._fields(r["me"])
    chat = rr.text_of(f.get("Chat")).strip()
    if not chat:
        missing.append("the row has no Chat (registry.py register-machine --chat oc_...)")
    fp = rr.free_plan(schema)
    free = rr.waits_for_pro(r.get("plan"), schema)
    print(plan_line(r.get("plan") or "unknown", free, fp))
    for line, why in line_report(dict(r), fp["waits"] if free else ()):
        if why and why != WAITS:
            missing.append("Actions line '%s': %s" % (line, why))
    tables = {rr._norm(rr.text_of(rr._fields(t).get("Table"))): rr._fields(t) for t in r["tables"]}
    hub = reg["data_hub"]
    for g in r["actions"]["grants"]:
        if g["verb"] != "creates" or free:
            continue
        t = tables.get(rr._norm(g["table"]))
        tid = rr.text_of((t or {}).get("Table ID")).strip()
        if not tid:
            continue
        d = run(["base", "+field-list", "--base-token", hub, "--table-id", tid])
        # lark-cli 1.0.97 answers data.fields; an older answer, data.items.
        names = {x.get("field_name") or x.get("name") for x in la.list_of(d, "fields", "items") if isinstance(x, dict)}
        lack = [n for n in ("Source Ref", "Void") if n not in names]
        if lack:
            missing.append("%s has no %s (org.py stamp-gate-table)" % (g["table"], ", ".join(lack)))
    roster = r["staff"] or []
    if not rr.super_admins(roster):
        missing.append("the Staff Roster has no Active Super Admin (System problem reports go to that person)")
    if not any(rr.role_name(rr._fields(x).get("Role")) == "Chief" and rr.text_of(rr.first(rr._fields(x).get("Status"))).strip() == "Active" for x in roster):
        missing.append("the Staff Roster has no Active Chief row")

    def app_perm(token, kind):
        # The same read as my-second-brain's share-to-app (lark-cli 1.0.97, seen on a real tenant).
        d = run(["drive", "+member-list", "--token", token, "--type", kind])
        for m in la.list_of(d, "items", "members"):
            if m.get("member_id") == args.app_id or m.get("member_open_id") == args.app_id:
                return m.get("perm") or "?"
        return None
    for label, token, want in (("the registry Base", reg["base"], "view"), ("the Operations Base", reg["operations"]["base"], "edit"), ("the Data Hub", hub, None)):
        if not token:
            continue
        got = app_perm(token, "bitable")
        if want and got != want:
            missing.append("the app has %s on %s; it needs %s (org.py share-to-app --kind 'Gate bot')" % (got or "nothing", label, want))
        if not want and got:
            missing.append("the app is shared %s (%s); a Gate bot never is" % (label, got))
    for line in rr.text_of(f.get("Wiki folders")).splitlines():
        parts = [x.strip() for x in line.split("|")]
        if len(parts) != 3:
            if line.strip():
                missing.append("Wiki folders line '%s' does not read (<brain> | <audience> | <node token>)" % line.strip())
            continue
        if not app_perm(parts[2], "wiki"):
            missing.append("the app is not shared the wiki folder %s (%s)" % (parts[2], parts[1]))
    if chat:
        try:
            d = run(la.api_args("GET", "/open-apis/im/v1/chats/%s/members" % chat, params={"member_id_type": "open_id", "page_size": 100}))
            members = la.list_of(d, "items")
            print("The group's members, for your eye (department fit is a person's judgement):")
            for m in members:
                print("  %s" % (m.get("name") or m.get("member_id")))
        except Stop as stop:
            missing.append("the group %s's members could not be read with your login: %s Next: %s" % (
                chat, stop.line.replace("FAILED: ", "", 1), stop.nxt))
    # The Chief's login cannot read another app's scopes, so the comparison runs on
    # the console's Export when the Chief passes it (--export); without it, the line says how.
    if args.export:
        try:
            with open(args.export) as fh:
                export = json.load(fh)
            res = la.scope_check("gate", export, schema)
            short = la.looks_filtered("gate", res, schema)
            if short:
                missing.append("%s looks filtered: it holds %d of the Gate list's %d scopes and nothing else is wrong, as an Export "
                               "taken with words left in the scope search box does. %s Then Export again and pass the new file"
                               % (args.export, short[0], short[1], la.export_rule(schema)))
                res = {"extra": {s_: [] for s_ in la.SIDES}, "missing": {s_: [] for s_ in la.SIDES}, "filtered": True}
            for side in la.SIDES:
                for x in res["extra"][side]:
                    missing.append("the app holds %s (%s side), which is not on the Gate list: remove it in the console. %s" % (x, side, la.publish_rule(schema)))
                for x in res["missing"][side]:
                    missing.append("the app lacks %s (%s side), which is on the Gate list: add it in the console. %s" % (x, side, la.publish_rule(schema)))
            if not res.get("filtered") and not any(res["extra"].values()) and not any(res["missing"].values()):
                print("App permissions: exactly the Gate list, nothing else (from %s)" % args.export)
        except (OSError, ValueError) as exc:
            missing.append("%s is not the app's Export (%s): the console, the app > Permissions & Scopes. %s Then Export" % (args.export, exc.__class__.__name__, la.export_rule(schema)))
    else:
        print("App permissions: not compared (pass --export <the console's Export of the app> to compare them with the Gate list)")
    for m in missing:
        print("MISSING: %s" % m)
    if missing:
        return EXIT_CONFIG, "FAILED: %d thing%s the Chief still has to do." % (len(missing), "" if len(missing) == 1 else "s"), \
            "fix them in the order printed (my-second-brain references/add-a-gate-bot.md), then run check --chief again."
    return EXIT_OK, "CHIEF CHECK PASSED: '%s' is set up on the Chief's side." % name, "the company computer side: references/add-a-gate-bot.md"


# [status]

def verb_status(args):
    home = home_of(args)
    cfg = load_config(home)
    st = ms.read_status(home) or {}
    hb = ms.read_beat(home) or {}
    if not st:
        # On the company computer it is started with bcos-fixed resume, by the kit's name
        return EXIT_CONFIG, "NOT STARTED: the daemon has written no status yet.", ms.start_words(cfg.get("security_bin"), home, None)
    print("Gate bot: %s" % cfg["name"])
    print("State: %s since %s" % (st.get("state"), st.get("since")))
    for line in st.get("menu") or []:
        print("Menu: %s" % line)
    for k in ("last_message", "last_card", "last_write"):
        print("%s: %s" % (k.replace("_", " ").capitalize(), st.get(k) or "never"))
    if hb:
        print("Heartbeat: %s, %s queued, %s cards waiting" % (hb.get("at"), hb.get("queued"), hb.get("cards")))
    if st.get("plan"):
        print("Lark plan: %s%s" % (st["plan"], "; these lines wait for Pro and are ignored: %s" % "; ".join(st["waiting"]) if st.get("waiting") else ""))
    print(catch_up_line(home))
    print(status_age_line(home))
    if st.get("state") in ("parked", "paused", "exited"):
        return int(st.get("exit_code") or EXIT_CONFIG), "FAILED: %s." % st.get("reason"), st.get("next")
    if not ms.daemon_running(home):
        print("The daemon is not running, or this computer is asleep.")
    return EXIT_OK, "OK", None


# [prepare-schedule]

def plist_for(cfg):
    home = cfg["home"]
    return {"Label": label_of(cfg),
            "ProgramArguments": [cfg["node_bin"], "--disable-warning=ExperimentalWarning", os.path.join(home, "code", "gate-bot.mjs"), "--home", home],
            "WorkingDirectory": home,
            "StandardOutPath": os.path.join(cfg["log_dir"], "gate-bot-%s.launchd.log" % cfg["slug"]),
            "StandardErrorPath": os.path.join(cfg["log_dir"], "gate-bot-%s.launchd.log" % cfg["slug"]),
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
    """What install writes into <home>/code today; install_code and code-status read this one list."""
    pdir = os.path.dirname(os.path.abspath(pipe.__file__))
    return ([(f, os.path.join(DAEMON, f)) for f in DAEMON_FILES]
            + [(os.path.join("items", f), os.path.join(DAEMON, "items", f)) for f in ITEM_FILES]
            + [(os.path.join("prompts", f), os.path.join(DAEMON, "prompts", f)) for f in PROMPT_FILES]
            + [(os.path.join("shared", f), os.path.join(SHARED, f)) for f in SHARED_FILES]
            + [(os.path.join("pipe", f), os.path.join(pdir, f)) for f in PIPE_FILES]
            + [("registry-schema.json", os.path.join(pdir, "registry-schema.json")),
               (os.path.join("remote-port", "remote_port.py"), os.path.abspath(rp.__file__)),
               ("gate_bot.py", os.path.abspath(__file__)),
               ("package.json", ("text", CODE_PACKAGE))])


def install_code(home):
    """The code plan into <home>/code, with the record of what was written."""
    return mc().write_plan(code_plan(), os.path.join(home, "code"))


def write_launch_files(home, cfg):
    """The model runs' settings and the plist, from this computer's config: prepare-schedule and apply-code."""
    rp.write_json(os.path.join(home, "claude-settings.json"), rp.route.with_helper(MODEL_SETTINGS, rp.route.read_route(), cfg.get("security_bin")))
    os.makedirs(cfg["log_dir"], exist_ok=True)
    path = os.path.join(home, "%s.plist" % label_of(cfg))
    with open(path, "wb") as fh:
        plistlib.dump(plist_for(cfg), fh)
    return path


def machine(home):
    """What apply-code needs to know about this Gate bot."""
    cfg = load_config(home)

    def busy():
        hb = mc().live_beat(home) or {}  # a stopped machine's last beat never reads as busy
        if (hb.get("queued") or 0) > (hb.get("waiting") or 0):
            return "is answering or drafting for someone right now"
        return None
    return {"home": home, "name": cfg["name"], "kind": "gate-bot", "labels": [label_of(cfg)], "daemon": True,
            "plan": code_plan(), "busy": busy, "lock": None, "regenerate": lambda: write_launch_files(home, cfg),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "check_note": "it makes one small model call and reads the tables it may touch; it writes nothing. "
                          "Cards nobody has pressed and approvals that wait are kept.",
            "log_file": cfg.get("log_file")}


def verb_prepare(args):
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("node", cfg["node_bin"]), ("the log folder", cfg["log_dir"])):
        if pipe.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    install_code(home)
    path = write_launch_files(home, cfg)
    agent = "~/Library/LaunchAgents/%s.plist" % label_of(cfg)
    print("Prepared, loaded nothing.")
    print("On the company computer, from the admin account's own copy of this skill (never the bot user's clone): "
          "python3 company_computer.py add-machine --kind gate-bot --name \"%s\" --home %s, then write-install." % (
        cfg["name"], shlex.quote(home)))
    print("To run it on a Mac without the company computer (the owner runs these):")
    print("  cp %s %s" % (shlex.quote(path), agent))
    print("  launchctl bootstrap gui/$(id -u) %s" % agent)
    print("Watch %s for 'daemon.start'." % cfg["log_file"])
    return EXIT_OK, "PREPARED: %s" % path, None


# [logins]

def verb_logins(args):
    home = home_of(args)
    cfg = load_config(home)
    file = os.path.join(home, "state", "people.json")
    P = rp.read_json(file) or {"people": {}}
    people = P.setdefault("people", {})
    if args.remove or args.remove_all:
        # One person's login may go while the bot runs (someone leaving): the daemon drops a login whose folder
        # is gone from its own list. All of them at once is taking the bot off, which stops it first.
        running = ms.daemon_running(home)
        if args.remove_all and running:
            return EXIT_CONFIG, "FAILED: the daemon is running and uses these logins.", "stop it first (remove-a-gate-bot.md, step 1), then run this again."
        slugs = sorted(set(people) | {d for d in os.listdir(os.path.join(home, "logins")) if not d.startswith(".")}) if args.remove_all else [args.remove]
        gone = 0
        for slug in slugs:
            d = os.path.join(home, "logins", slug)
            if os.path.isdir(d) and not os.path.islink(d) and os.path.exists(os.path.join(d, LOGIN_MARK)):
                shutil.rmtree(d)
                gone += 1
            people.pop(slug, None)
        rp.write_json(file, P)
        if running:
            print("The bot keeps running; it no longer uses this login. Someone still on the Staff Roster is asked to authorize again the next time they need it.")
        return EXIT_OK, "REMOVED: %d stored login%s of '%s' on this computer." % (gone, "" if gone == 1 else "s", cfg["name"]), \
            "each person can also revoke the app in Lark's Account Security Center, App authorization management."
    for slug, p in sorted(people.items()):
        d = os.path.join(home, "logins", slug)
        # A login made before the Union ID was kept shows no name; it is still found by its open_id.
        print("%s: %s%s, authorized %s" % (slug, "%s (%s), " % (p["name"], p.get("union_id") or "no Union ID") if p.get("name") else "",
                                           "needs a new authorization" if p.get("dead") or not os.path.exists(os.path.join(d, LOGIN_MARK)) else "live", p.get("paired_at")))
    return EXIT_OK, "%d person%s authorized on this Gate bot." % (len(people), "" if len(people) == 1 else "s"), None


# [remove]

def verb_remove(args):
    home = home_of(args)
    cfg = load_config(home)
    label = label_of(cfg)
    print("Taking '%s' off this computer, in this order (references/remove-a-gate-bot.md; each step read back):" % cfg["name"])
    print("  1. Stop it. On the company computer: the fixed pause script for %s, then the admin takes its LaunchDaemon out." % label)
    print("     On a Mac: launchctl bootout gui/$(id -u)/%s, then move ~/Library/LaunchAgents/%s.plist out." % (label, label))
    print("  2. Remove the people's stored logins: python3 gate_bot.py logins --home %s --remove-all" % shlex.quote(home))
    print("  3. The Chief: registry.py remove-machine --name \"%s\" (the row stays, dated); take the app out of its group;" % cfg["name"])
    print("     take the app off the registry Base, the Operations Base and every wiki folder; reset the Secret, then disable the app.")
    print("  4. Remove the key item %s / %s and the home %s." % (cfg["keychain_service"], cfg["keychain_account"], home))
    print("Open Requests rows it raised stay. Cards still waiting are repainted 'removed' by the daemon the next time it reads its row dated.")
    ld = cfg.get("lark_config_dir")
    if ld and os.path.isdir(ld) and os.path.exists(os.path.join(ld, LARK_DIR_MARK)):
        if ms.daemon_running(home):
            return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", "stop it with step 1, then run remove again."
        shutil.rmtree(ld, ignore_errors=True)
        print("Cleared lark-cli's working folder %s (its event bus only; no key was in it)." % ld)
    return EXIT_OK, "REMOVAL LINES PRINTED.", None


def main(argv=None):
    ap = argparse.ArgumentParser(description="A Gate bot on this computer.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--name", required=True)
    p.add_argument("--machine", required=True)
    p.add_argument("--app-id", required=True)
    p.add_argument("--registry-state", required=True)
    p.add_argument("--lang", choices=["zh", "en"], default="zh")
    p.add_argument("--model-draft", default="sonnet")
    p.add_argument("--model-answer", default="sonnet")
    p.add_argument("--model-route", default="haiku")
    p.add_argument("--lark-web", default="https://www.larksuite.com", help="the company's Lark web address, for the links the bot builds")
    p.add_argument("--settings-file", help="the company computer's settings.json (the hourly limit and the breaker)")
    for b in ("node", "lark", "claude", "python"):
        p.add_argument("--%s-bin" % b)
    p.add_argument("--log-dir", help=argparse.SUPPRESS)
    p.add_argument("--lark-config-dir")
    p.add_argument("--security-bin", help="the company computer's fixed keyfile-security")
    for hidden in ("--token-url", "--schema-path", "--test-env", "--timing"):
        p.add_argument(hidden, help=argparse.SUPPRESS)
    c = sub.add_parser("check")
    c.add_argument("--home")
    c.add_argument("--chief", dest="founder", action="store_true")
    for x in ("--profile", "--registry-state", "--name", "--app-id", "--lark-bin", "--export"):
        c.add_argument(x)
    c.add_argument("--schema-path", help=argparse.SUPPRESS)
    lg = sub.add_parser("logins")
    lg.add_argument("--home")
    lg.add_argument("--remove")
    lg.add_argument("--remove-all", action="store_true")
    for verb in ("status", "prepare-schedule", "remove"):
        sub.add_parser(verb).add_argument("--home")
    if mc():
        mc().add_verbs(sub, home_required=False)
    args = ap.parse_args(argv)
    if args.verb in ("code-status", "apply-code"):
        if not getattr(args, "home", None):
            print("FAILED: --home is required.\nNext: pass the home configure printed.")
            return EXIT_CONFIG
        return mc().run_verb(args, HERE, home_of(args), "gate_bot.py", machine, (Stop, pipe.Stop))
    fn = {"configure": verb_configure, "check": verb_check, "status": verb_status, "prepare-schedule": verb_prepare,
          "logins": verb_logins, "remove": verb_remove}[args.verb]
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
    if mc() and getattr(args, "home", None) and not getattr(args, "founder", False):
        mc().tail(args, HERE, home_of(args), code_plan, ("check", "logins", "remove"))
    return code


if __name__ == "__main__":
    sys.exit(main())
