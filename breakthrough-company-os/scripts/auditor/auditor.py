#!/usr/bin/env python3
"""The Auditor on this computer: configure, check, run once, schedule, status, remove.

The Auditor is a scheduled job, not a chat bot. Once a day (or at the hours given)
it walks every brain's wiki subtree from the Brain Registry, reads the Data Hub and the registry, and
reports what is wrong into Requests in the Operations Base: which page or row, what kind of problem,
and a link, never a word of the page or the row. No index page: each person's index is Lark's own. The Chief's
half (the Auditor app, its Machine Registry row, the shares) is my-second-brain's org.py and
wiki-sync; this script is the company side, and references/add-the-auditor.md walks both.

USAGE
    python3 auditor.py configure --machine "<computer>" --app-id cli_... --registry-state <file> \\
        --base-url https://<tenant>.larksuite.com [--name Auditor] [--at 06:30 ...] [--review-days 180] \\
        [--plan starter|pro|enterprise] [--money-table "<Table>" ...] [--no-model-checks] [--model sonnet] \\
        [--lang zh|en] [--chief ou_...]
    python3 auditor.py check --home <home>
    python3 auditor.py run --home <home>                  (one pass now, in this Terminal)
    python3 auditor.py status --home <home>
    python3 auditor.py prepare-schedule --home <home>     (writes the plist, loads nothing)
    python3 auditor.py remove --home <home>               (prints the lines; changes nothing it cannot undo)

EXIT
    0 ok · 2 usage, config or registration · 3 lark-cli refused or did not answer · 4 schema version
    mismatch · 7 the Claude route has no key · 8 a pass is running. Every FAILED line is followed by a
    Next: line.

The App Secret is read from the login Keychain by the job itself, never on a command line, never in a
file, never printed, never logged. This script only checks that the item is there (no -w).
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import time
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, *candidates):
    """remote_port.py, by path (as the Watcher loads it). In this repo it sits beside this folder;
    once installed, prepare-schedule copies it under <home>/code/remote-port/."""
    for c in candidates:
        p = os.path.normpath(os.path.join(HERE, c))
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    sys.stdout.write("FAILED: %s is missing next to auditor.py.\nNext: install breakthrough-company-os again.\n" % name)
    sys.exit(2)


rp = _load("remote_port", "../remote-port/remote_port.py", "remote-port/remote_port.py")
rules = _load("registry_rules", "../shared/registry_rules.py", "shared/registry_rules.py")
mstatus = _load("machine_status", "../shared/machine_status.py", "shared/machine_status.py")
app_scopes = _load("app_scopes", "../shared/app_scopes.py", "shared/app_scopes.py")

# Every name this script takes from remote_port.py, in one place: dev/auditor-accept.py fails when one
# is no longer defined there, so a rename cannot break the Auditor silently.
FROM_REMOTE_PORT = ("Stop", "token", "app_env", "parse", "write_json", "read_json", "load_schema", "protected_part",
                    "route", "BACKUP_LABEL", "SCHEMA_PATH")
_lost = [n for n in FROM_REMOTE_PORT if not hasattr(rp, n)]
if _lost:
    sys.stderr.write("FAILED: auditor.py takes names remote_port.py no longer defines (%s).\n"
                     "Next: rename them in auditor.py too (FROM_REMOTE_PORT and their uses).\n" % ", ".join(_lost))
    sys.exit(2)

Stop = rp.Stop
EXIT_OK, EXIT_CONFIG, EXIT_LARK, EXIT_SCHEMA, EXIT_LOGIN, EXIT_BUSY = 0, 2, 3, 4, 7, 8
EXIT_NOT_RUN = 5   # installed, first pass not due yet: the heartbeat lists it as running (as it does a Pipe that has not run)
DAEMON = os.path.join(HERE, "daemon")
SHARED = os.path.normpath(os.path.join(HERE, "..", "shared"))
DAEMON_FILES = ("auditor.mjs", "wiki.mjs", "checks.mjs", "model.mjs", "conflict-system.md", "money-system.md")
SHARED_FILES = ("util.mjs", "lark.mjs", "claude-run.mjs", "material.mjs", "logins.mjs", "card-core.mjs",
                "claude-route.mjs", "claude-route.json", "claude_route.py", "lark_api.py", "app_scopes.py",
                "person-base.mjs", "ledger.mjs", "heartbeat.mjs", "registry.mjs", "requests.mjs",
                "registry_rules.py", "machine_status.py", "drafting.mjs", "pairing.mjs", "lock.mjs")
CODE_PACKAGE = '{"type": "module", "private": true, "imports": {"#shared/*": "./shared/*"}}\n'
LABEL = "com.breakthrough-company-os.auditor"
LARK_DIR_ROOT = "~/.breakthrough-a"
LARK_DIR_MARK = ".breakthrough-a-lark-config"
PLANS = ("starter", "pro", "enterprise")
STALE_HOURS = 49
# The model runs' own settings (the Watcher's cage): no hook ever runs inside one, and no
# tool is allowed by any rule. The API key switch's helper is added when this computer's switch is on.
MODEL_SETTINGS = {"disableAllHooks": True,
                  "permissions": {"deny": ["Bash", "Read", "Write", "Edit", "WebFetch", "WebSearch", "Glob", "Grep"]}}
AT_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def default_home():
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/auditor")


def default_lark_dir(home):
    return os.path.expanduser("%s/%s" % (LARK_DIR_ROOT, hashlib.sha256(home.encode()).hexdigest()[:8]))


def home_of(args):
    return os.path.abspath(os.path.expanduser(getattr(args, "home", None) or default_home()))


def slug_of(name, schema):
    """auditor_keychain: the Pipe's slug rule with the Auditor's own empty ('auditor')."""
    s = schema["pipe_keychain"]["slug"]
    norm = unicodedata.normalize("NFC", " ".join(name.split()).lower())
    slug = re.sub(s["replace"], s["with"], norm).strip(s["strip"]) or schema["auditor_keychain"]["slug_empty"]
    if s.get("hash_when") and re.search(s["hash_when"], norm):
        h = s["hash"]
        slug += h["join"] + hashlib.new(h["algorithm"], norm.encode("utf-8")).hexdigest()[:h["hex_chars"]]
    return slug


def keychain_item(name, schema):
    rule = schema["auditor_keychain"]
    return rule["service"], rule["account"].format(slug=slug_of(name, schema))


def load_config(home):
    cfg = rp.read_json(os.path.join(home, "config.json"))
    if not cfg:
        raise Stop(EXIT_CONFIG, "FAILED: no Auditor is configured in %s." % home, "configure it first: python3 auditor.py configure ...")
    cfg["home"] = home
    return cfg


def save_config(cfg):
    rp.write_json(os.path.join(cfg["home"], "config.json"), {k: v for k, v in cfg.items() if k != "home"})


def parse_at(values):
    out = []
    for v in values or ["06:30"]:
        for part in re.split(r"[,\s]+", v.strip()):
            if not part:
                continue
            m = AT_RE.match(part)
            if not m:
                raise Stop(EXIT_CONFIG, "FAILED: --at %r is not a time of day (HH:MM)." % part, "pass --at 06:30, or several.")
            hm = (int(m.group(1)), int(m.group(2)))
            if hm not in out:
                out.append(hm)
    return sorted(out)


def schedule_words(at):
    return "every day at %s" % ", ".join("%02d:%02d" % hm for hm in at)


# [configure]

def verb_configure(args):
    schema = rp.load_schema(args.schema_path)
    if not re.match(r"^cli_[0-9a-zA-Z]+$", args.app_id or ""):
        return EXIT_CONFIG, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the Auditor app's App ID."
    if not re.match(r"^https://[A-Za-z0-9.-]+(:\d+)?/?$", args.base_url or ""):
        return EXIT_CONFIG, "FAILED: --base-url is the address of this company's Lark (https://<tenant>.larksuite.com), nothing after it.", \
            "copy it from any Lark page's address bar, up to the first single slash."
    if args.founder and not re.match(r"^ou_[0-9a-zA-Z]+$", args.founder):
        return EXIT_CONFIG, "FAILED: --chief is an open_id (ou_...).", "leave it out: the Staff Roster's Chief row is read every pass."
    home = home_of(args)
    st = rp.read_json(args.registry_state)
    tables = (st or {}).get("tables") or {}
    if not st or not st.get("complete", True) or not all(k in tables for k in ("info", "table", "machine")):
        return EXIT_CONFIG, "FAILED: the registry in %s is not finished or has no Machine Registry yet." % args.registry_state, \
            "the Chief runs registry.py add-registry machine first (add-the-auditor.md, section 2)."
    if "brain" not in tables or "staff" not in tables:
        return EXIT_CONFIG, "FAILED: the registry in %s has no Brain Registry or no Staff Roster: the Auditor is for a company in " \
            "organization mode." % args.registry_state, "the Chief runs registry.py add-registry brain and staff first (add-the-auditor.md, section 2)."
    ops = rules.registry_from_state(st)["operations"]
    if not ops.get("base") or not ops.get("requests"):
        return EXIT_CONFIG, "FAILED: the registry state names no Operations Base or no Requests table.", \
            "the Chief runs org.py add-operations first (add-the-auditor.md, section 2)."
    if args.plan and args.plan not in PLANS:
        return EXIT_CONFIG, "FAILED: --plan is one of %s." % ", ".join(PLANS), "pass the company's Lark plan."
    at = parse_at(args.at)
    if args.review_days is not None and args.review_days < 1:
        return EXIT_CONFIG, "FAILED: --review-days is a number of days.", "pass --review-days 180, or leave it out."
    node = os.path.abspath(args.node_bin or shutil.which("node") or "/usr/local/bin/node")
    lark = os.path.abspath(args.lark_bin or shutil.which("lark-cli") or "lark-cli")
    claude = os.path.abspath(args.claude_bin or shutil.which("claude") or "claude")
    python = os.path.abspath(args.python_bin or "/usr/bin/python3")
    log_dir = os.path.expanduser(args.log_dir or "~/Library/Logs/breakthrough-company-os")
    lark_dir = os.path.abspath(os.path.expanduser(args.lark_config_dir or default_lark_dir(home)))
    for label, p in (("the home folder", home), ("lark-cli's folder", lark_dir), ("node", node), ("lark-cli", lark),
                     ("claude", claude), ("the log folder", log_dir)):
        hit = rp.protected_part(p)
        if hit:
            return EXIT_CONFIG, "FAILED: %s (%s) is inside %s, which a schedule cannot open." % (label, p, hit), \
                "choose a place outside ~/Documents, ~/Desktop and ~/Downloads."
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
    name = " ".join((args.name or "Auditor").split())
    machine = " ".join(args.machine.split())
    service, account = keychain_item(name, schema)
    reg = rules.registry_from_state(st)
    cfg = {
        "name": name, "machine": machine, "app_id": args.app_id, "base_url": args.base_url.rstrip("/"), "lang": args.lang,
        "node_bin": node, "lark_bin": lark, "claude_bin": claude, "python_bin": python,
        "path": ":".join(path_dirs + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "keychain_service": service, "keychain_account": account,
        "log_file": os.path.join(log_dir, "auditor.log"), "log_dir": log_dir, "lark_config_dir": lark_dir,
        "registry": {"base": reg["base"], "info_table": tables["info"], "machine_table": tables["machine"], "table_table": tables["table"],
                     "brain_table": tables["brain"], "staff_table": tables["staff"]},
        "data_hub": reg["data_hub"],
        # The Sharing Sweeps table's ID when the state file has it (operations_tables.sweeps); a pass
        # finds an older one by its name.
        "operations": dict({"base": ops["base"], "requests": ops["requests"]},
                           **({"sweeps": (st.get("operations_tables") or {}).get("sweeps")} if (st.get("operations_tables") or {}).get("sweeps") else {})),
        "at": ["%02d:%02d" % hm for hm in at], "review_days": args.review_days or 180, "plan": args.plan or "starter",
        "money_tables": [" ".join(t.split()) for t in (args.money_table or []) if t.strip()],
        "model_checks": not args.no_model_checks, "model": args.model,
    }
    if args.founder:
        cfg["founder"] = args.founder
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
        fh.write("lark-cli's working folder for the Auditor (home %s). remove clears it.\n" % home)
    cfg["home"] = home
    save_config(cfg)
    print("Key item for the Auditor app's Secret: %s / %s" % (service, account))
    print("Next for the key: %s." % mstatus.key_line(cfg.get("security_bin"), service, account))
    print("Schedule: %s. The Machine Registry row's Schedule says the same words." % schedule_words(at))
    print("Review dates older than %d days are reported; row counts from 80%% of the %s plan's limit." % (cfg["review_days"], cfg["plan"]))
    if cfg["model_checks"]:
        print("Model checks (pages that contradict each other; money tables: %s) run on this computer's Claude route:"
              % (", ".join(cfg["money_tables"]) or "none named, so the money check is off"))
        print(rp.route.describe(rp.route.read_route(), cfg.get("security_bin")))
    else:
        print("Model checks: off (--no-model-checks).")
    return EXIT_OK, "CONFIGURED: the Auditor '%s' of %s in %s." % (name, machine, home), \
        "python3 auditor.py check --home %s" % shlex.quote(home)


# [the app's own reads, for check]

def read_secret(cfg):
    try:
        p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                            "-a", cfg["keychain_account"], "-w"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop(EXIT_LARK, "FAILED: the login Keychain did not answer (%s)." % exc.__class__.__name__,
                   "log in to this computer's desktop once (the Keychain opens with the login), then run again.")
    if p.returncode != 0 or not p.stdout.strip():
        raise Stop(EXIT_CONFIG, "FAILED: %s has no item %s / %s." % (
            "this computer's key files" if mstatus.on_company_computer(cfg.get("security_bin")) else "the login Keychain",
            cfg["keychain_service"], cfg["keychain_account"]),
                   "the Auditor app's Secret: %s." % mstatus.key_line(cfg.get("security_bin"), cfg["keychain_service"], cfg["keychain_account"],
                                                                      who="the owner"))
    return p.stdout.rstrip("\n")


class LarkRefused(Exception):
    """Carries Lark's own words and the refusal's kind (shared/lark_api.py)."""
    def __init__(self, args, code, obj=None, exit_code=None, timed_out=False):
        what = " ".join(args[:2])
        self.code = code
        self.kind, self.line, self.nxt = rp.lark_api.refusal(obj, exit_code, what, timed_out=timed_out,
                                                            on_denied="the Chief shares it to the Auditor app: org.py share-to-app --kind Auditor "
                                                                      "(add-the-auditor.md, section 2), then check again.")
        super().__init__(self.line)

    def words(self):
        return self.line.replace("FAILED: ", "", 1).rstrip(".")


def app_runner(cfg):
    """run(args) -> lark-cli's answer, as the Auditor's own app; LarkRefused on any refusal."""
    secret = read_secret(cfg)
    tok = rp.token(cfg, secret)
    env = rp.app_env(cfg, secret, tok)

    def run(args):
        try:
            p = subprocess.run([cfg["lark_bin"]] + list(args) + ["--as", "bot"], capture_output=True, text=True, env=env,
                               timeout=120, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise LarkRefused(args, "timeout", timed_out=True)
        obj = rp.parse(p.stdout) or rp.parse(p.stderr)
        if p.returncode != 0 or not obj or obj.get("ok") is False:
            raise LarkRefused(args, ((obj or {}).get("error") or {}).get("code") or "exit %s" % p.returncode, obj, p.returncode)
        return obj

    def scopes():
        """The app's own scopes as Lark lists them (shared/app_scopes.py), asked through run (--as bot)."""
        return run(app_scopes.ARGS)
    run.scopes = scopes
    return run


# [check]

def verb_check(args):
    home = home_of(args)
    cfg = load_config(home)
    schema = rp.load_schema(cfg.get("schema_path"))
    for label, p in (("the home folder", home), ("lark-cli's folder", cfg["lark_config_dir"]), ("the log folder", cfg["log_dir"])):
        if rp.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    # The Keychain item: existence only (no -w: nothing is read out here).
    p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s", cfg["keychain_service"],
                        "-a", cfg["keychain_account"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        return EXIT_CONFIG, "FAILED: %s has no item %s / %s." % (
            "this computer's key files" if mstatus.on_company_computer(cfg.get("security_bin")) else "the login Keychain",
            cfg["keychain_service"], cfg["keychain_account"]), \
            "the Auditor app's Secret: %s." % mstatus.key_line(cfg.get("security_bin"), cfg["keychain_service"], cfg["keychain_account"], who="the owner")
    print("Keychain item: there")
    if cfg.get("model_checks", True):
        r = rp.route.read_route()
        print(rp.route.describe(r, cfg.get("security_bin")))
        have = rp.read_json(os.path.join(home, "claude-settings.json"))
        for code, why, nxt in rp.route.problems(r, have, cfg.get("security_bin"), check_settings=have is not None):
            return (EXIT_LOGIN if code == "no-key" else EXIT_CONFIG), "FAILED: %s." % why, \
                nxt if code != "settings" else "python3 auditor.py prepare-schedule --home %s, then check again" % shlex.quote(home)
    run = app_runner(cfg)
    reg = {"base": cfg["registry"]["base"], "tables": {"info": cfg["registry"]["info_table"], "machine": cfg["registry"]["machine_table"],
                                                       "table": cfg["registry"]["table_table"], "staff": cfg["registry"]["staff_table"]}}
    try:
        res = rules.read_registry(run, reg, schema, cfg["name"], "Auditor", cfg["data_hub"], staff=True)
    except LarkRefused as exc:
        return EXIT_LARK, "FAILED: the Auditor app cannot read the registry Base: %s." % exc.words(), exc.nxt
    if not res["ok"]:
        return res["exit"], "FAILED: %s." % res["why"], res["next"]
    print("Registry: schema %s, '%s' registered as the Auditor" % (schema["schema_version"], cfg["name"]))
    sched = rules.text_of(rules._fields(res["me"]).get("Schedule")).strip()
    want = schedule_words([tuple(int(x) for x in a.split(":")) for a in cfg["at"]])
    if sched != want:
        print("Schedule in the Machine Registry: %r; this computer runs it %s. The Chief writes the same words in the row." % (sched, want))
    bad = 0
    founder = [r for r in res["staff"] or [] if rules.role_name(rules._fields(r).get("Role")) == "Chief"]
    print("Staff Roster: %d rows, %s" % (len(res["staff"] or []), "a Chief row" if founder else "NO Chief row (findings go unassigned)"))
    for label, args_ in (("Brain Registry", ["base", "+record-list", "--base-token", cfg["registry"]["base"], "--table-id", cfg["registry"]["brain_table"],
                                             "--limit", "1", "--format", "json"]),
                         ("the Data Hub", ["base", "+table-list", "--base-token", cfg["data_hub"], "--format", "json"]),
                         ("Requests in the Operations Base", ["base", "+record-list", "--base-token", cfg["operations"]["base"],
                                                              "--table-id", cfg["operations"]["requests"], "--limit", "1", "--format", "json"])):
        try:
            run(args_)
            print("%s: readable" % label)
        except LarkRefused as exc:
            print("%s: the Auditor app may not read it: %s. Next: %s" % (label, exc.words(), exc.nxt))
            bad += 1
    names = [t["fields"].get("Table") for t in res["tables"]]
    missing = [m for m in cfg.get("money_tables", []) if m.lower() not in {rules.text_of(n).strip().lower() for n in names}
               and m.lower() not in {rules.text_of(t["fields"].get("Table ID")).strip().lower() for t in res["tables"]}]
    if missing:
        print("Money tables not in the Table Registry: %s. Next: configure again with --money-table naming tables as the Table Registry does." % ", ".join(missing))
        bad += 1
    # The app held to the Auditor list: its tenant scopes, as Lark itself lists them (shared/app_scopes.py).
    verdict, lines, _ = app_scopes.check("auditor", schema, run.scopes, LarkRefused)
    for x in (lines[:-1] if verdict == "fail" else lines):
        print(x)
    if verdict == "fail":
        bad += 1
    if bad:
        return EXIT_CONFIG, "FAILED: %d thing%s above to fix." % (bad, "" if bad == 1 else "s"), "fix them in the order printed, then run check again."
    rp.write_json(os.path.join(home, "state", "check-passed.json"), {"at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    return EXIT_OK, "CHECKED: the Auditor can run.", "python3 auditor.py run --home %s (one pass now), then prepare-schedule" % shlex.quote(home)


# [run] one pass in the foreground: the first one, or one after a fix.

def code_dir(cfg):
    """The installed job when prepare-schedule has run, else this repo's own daemon folder."""
    installed = os.path.join(cfg["home"], "code", "auditor.mjs")
    return installed if os.path.exists(installed) else os.path.join(DAEMON, "auditor.mjs")


def verb_run(args):
    home = home_of(args)
    cfg = load_config(home)
    if mstatus.daemon_running(home):
        return EXIT_BUSY, "BUSY: a pass is running now.", "wait for it; status says when it is done."
    # The model runs' settings file, as prepare-schedule writes it, so a first pass before the schedule
    # runs its model checks in the same cage.
    rp.write_json(os.path.join(home, "claude-settings.json"), model_settings(cfg))
    env = dict(os.environ)
    env.update(cfg.get("test_env") or {})
    env["PATH"] = cfg["path"]
    p = subprocess.run([cfg["node_bin"], "--disable-warning=ExperimentalWarning", code_dir(cfg), "--home", home],
                       env=rp.route.strip_key_env(env), stdin=subprocess.DEVNULL, timeout=60 * 60)
    print_status(home)
    if p.returncode != 0:
        st = mstatus.read_status(home)
        return p.returncode, "FAILED: %s." % (st.get("reason") or "the pass stopped (exit %d)" % p.returncode), st.get("next") or "read the log."
    st = mstatus.read_status(home) or {}
    if st.get("state") != "ok":
        # A pass with a check left undone never reads as clean.
        return EXIT_OK, "RAN: one pass, NOT clean (State: %s): see the Note lines above." % st.get("state"), \
            "fix what each Note names (a Request says the same); the next pass reads it again."
    return EXIT_OK, "RAN: one pass.", None


# [status]

def sweep_line(sw):
    """The Auditor does not read link sharing (Lark refuses the app that read); the Chief's own Session sweeps
    it weekly and writes the day into the Operations Base. One line: when the Chief last did."""
    if not sw:
        return "Link sharing: not read by the Auditor; the Chief sweeps it weekly from their own Session (this pass predates that line)"
    head = "Link sharing: the Chief sweeps it every %s days from their own Session (the Auditor does not read it)" % sw.get("cadence_days")
    over = "more than %s cadences ago" % ({2: "two", 3: "three"}.get(sw.get("overdue_cadences") or 2, sw.get("overdue_cadences")))
    if not sw.get("read"):
        return "%s; the date of the last sweep could not be read this pass (see the Note below)" % head
    if not sw.get("last"):
        return "%s; never swept: a Request asks the Chief to run it" % head
    if sw.get("overdue"):
        return "%s; last swept %s, %s: a Request asks the Chief to run it" % (head, sw["last"], over)
    return "%s; last swept %s" % (head, sw["last"])


def print_status(home):
    st = mstatus.read_status(home)
    if not st:
        return st
    print("State: %s since %s" % (st.get("state"), st.get("since")))
    last = st.get("last_run") or {}
    if last:
        print("Last pass: %s, %s findings (%s raised, %s already open, %s closed as no longer seen, %s not raised again)" % (
            last.get("at"), last.get("findings"), last.get("raised"), last.get("open"), last.get("closed"), last.get("skipped")))
        print("Read: %s subtrees, %s nodes, %s pages; pages unread %s" % (last.get("roots"), last.get("nodes"), last.get("pages"), last.get("unread")))
        print(sweep_line(last.get("sweep")))
        for k, v in sorted((last.get("by_check") or {}).items()):
            print("  %s: %s" % (k, v))
        for k, v in (last.get("model") or {}).items():
            print("Model check %s: %s" % (k, v))
    for n in st.get("notes") or []:
        print("Note: %s" % n)
    return st


def verb_status(args):
    home = home_of(args)
    cfg = load_config(home)
    st = print_status(home)
    if not st:
        first = "python3 auditor.py run --home %s" % shlex.quote(home)
        try:
            since = (time.time() - os.path.getmtime(os.path.join(home, "config.json"))) / 3600
        except OSError:
            since = None
        if since is not None and since <= STALE_HOURS:
            return EXIT_NOT_RUN, "NOT RUN YET: configured %d hours ago; the first pass runs at the scheduled hour." % since, first
        return EXIT_CONFIG, "NOT STARTED: the Auditor has not run a pass yet%s." % (
            "" if since is None else ", %d hours after it was configured" % since), first
    if mstatus.daemon_running(home):
        print("A pass is running now.")
    if st.get("state") == "parked":
        return int(st.get("exit_code") or EXIT_CONFIG), "FAILED: %s." % st.get("reason"), st.get("next")
    try:
        at = datetime.datetime.fromisoformat(str(st.get("since")).replace("Z", "+00:00"))
        age = (datetime.datetime.now(datetime.timezone.utc) - at).total_seconds() / 3600
    except ValueError:
        age = None
    if age is not None and age > STALE_HOURS and not mstatus.daemon_running(home):
        return EXIT_CONFIG, "STALE: no pass for %d hours; it runs %s." % (age, schedule_words([tuple(int(x) for x in a.split(":")) for a in cfg["at"]])), \
            "check the schedule is loaded (prepare-schedule printed how) and that this computer was awake at that hour."
    return EXIT_OK, "OK" if st.get("state") == "ok" else "WARNING: see the notes above.", None


# [prepare-schedule]

def plist_for(cfg):
    home = cfg["home"]
    return {"Label": LABEL,
            "ProgramArguments": [cfg["node_bin"], "--disable-warning=ExperimentalWarning", os.path.join(home, "code", "auditor.mjs"), "--home", home],
            "WorkingDirectory": home,
            "StandardOutPath": os.path.join(cfg["log_dir"], "auditor.launchd.log"),
            "StandardErrorPath": os.path.join(cfg["log_dir"], "auditor.launchd.log"),
            "StartCalendarInterval": [{"Hour": int(a.split(":")[0]), "Minute": int(a.split(":")[1])} for a in cfg["at"]],
            "RunAtLoad": False, "ProcessType": "Background",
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
    return ([(f, os.path.join(DAEMON, f)) for f in DAEMON_FILES]
            + [(os.path.join("shared", f), os.path.join(SHARED, f)) for f in SHARED_FILES]
            + [("registry-schema.json", os.path.abspath(rp.SCHEMA_PATH)),
               (os.path.join("remote-port", "remote_port.py"), os.path.abspath(rp.__file__)),
               ("auditor.py", os.path.abspath(__file__)),
               ("package.json", ("text", CODE_PACKAGE))])


def install_code(home):
    """The code plan into <home>/code, with the record of what was written."""
    return mc().write_plan(code_plan(), os.path.join(home, "code"))


def write_launch_files(home, cfg):
    """The model runs' settings and the plist, from this computer's config: prepare-schedule and apply-code."""
    rp.write_json(os.path.join(home, "claude-settings.json"), model_settings(cfg))
    os.makedirs(cfg["log_dir"], exist_ok=True)
    path = os.path.join(home, "%s.plist" % LABEL)
    with open(path, "wb") as fh:
        plistlib.dump(plist_for(cfg), fh)
    return path


def machine(home):
    """What apply-code needs to know about this computer's Auditor (a calendar job, never restarted)."""
    cfg = load_config(home)

    def busy():
        return "is running a pass now" if mstatus.daemon_running(home) else None
    return {"home": home, "name": cfg.get("name") or "Auditor", "kind": "auditor", "labels": [LABEL],
            "daemon": False, "plan": code_plan(), "busy": busy, "lock": None,
            "regenerate": lambda: write_launch_files(home, cfg),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "check_note": "it reads what a pass reads and writes nothing; the next pass runs at its hour.",
            "log_file": None}


def model_settings(cfg):
    return rp.route.with_helper(MODEL_SETTINGS, rp.route.read_route(), cfg.get("security_bin"))


def verb_prepare(args):
    home = home_of(args)
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("node", cfg["node_bin"]), ("the log folder", cfg["log_dir"])):
        if rp.protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    install_code(home)
    path = write_launch_files(home, cfg)
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    print("Prepared, loaded nothing. In this order:")
    print("  1. Start the schedule (%s; it survives a reboot):" % schedule_words([tuple(int(x) for x in a.split(":")) for a in cfg["at"]]))
    print("     cp %s %s" % (shlex.quote(path), agent))
    print("     launchctl bootstrap gui/$(id -u) %s" % agent)
    print("  2. After the first scheduled hour: python3 auditor.py status --home %s" % shlex.quote(home))
    print("A pass now, without waiting: python3 auditor.py run --home %s" % shlex.quote(home))
    print("Stop: launchctl bootout gui/$(id -u)/%s, then move %s out of ~/Library/LaunchAgents (that is what survives a reboot)." % (LABEL, agent))
    return EXIT_OK, "PREPARED: %s" % path, None


# [remove]

def verb_remove(args):
    home = home_of(args)
    cfg = load_config(home)
    agent = "~/Library/LaunchAgents/%s.plist" % LABEL
    print("To stop the Auditor on this computer (the owner runs these):")
    print("  launchctl bootout gui/$(id -u)/%s" % LABEL)
    print("  mv %s %s   (moved out, so a reboot does not start it again)" % (agent, shlex.quote(home)))
    print("Then the Chief runs registry.py remove-machine --name \"%s\" (it dates the row), and in the developer console "
          "resets the Auditor app's Secret and takes its shares back (org.py, wiki-sync share-app)." % cfg["name"])
    print("Left on purpose: the Keychain item %s / %s, and the Auditor's state (hashes and dates only) under %s/state."
          % (cfg["keychain_service"], cfg["keychain_account"], home))
    ld = cfg.get("lark_config_dir")
    if ld and os.path.isdir(ld) and os.path.exists(os.path.join(ld, LARK_DIR_MARK)):
        if mstatus.daemon_running(home):
            return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", "a pass is running; run remove again after it."
        shutil.rmtree(ld, ignore_errors=True)
        print("Cleared lark-cli's working folder %s (no key was in it)." % ld)
    return EXIT_OK, "REMOVAL LINES PRINTED.", None


def main(argv=None):
    ap = argparse.ArgumentParser(description="The Auditor on this computer.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--name", help="the Auditor's Machine Registry Name (default Auditor)")
    p.add_argument("--machine", required=True)
    p.add_argument("--app-id", required=True)
    p.add_argument("--registry-state", required=True)
    p.add_argument("--base-url", required=True)
    p.add_argument("--at", action="append", help="time of day, HH:MM; repeat for several (default 06:30)")
    p.add_argument("--review-days", type=int)
    p.add_argument("--plan", choices=PLANS)
    p.add_argument("--money-table", action="append")
    p.add_argument("--no-model-checks", action="store_true")
    p.add_argument("--model", default="sonnet")
    p.add_argument("--lang", choices=["zh", "en"], default="zh")
    p.add_argument("--chief", dest="founder")
    for b in ("node", "lark", "claude", "python"):
        p.add_argument("--%s-bin" % b)
    p.add_argument("--lark-config-dir")
    # Part 4 of the setup file tells the owner to pass --security-bin, so --help shows it
    p.add_argument("--security-bin", help="the program that answers for the app's key; on the company computer "
                                          "/Library/BreakthroughCompanyOS/fixed/keyfile-security")
    for hidden in ("--log-dir", "--token-url", "--schema-path", "--test-env", "--timing"):
        p.add_argument(hidden, help=argparse.SUPPRESS)
    for verb in ("check", "run", "status", "prepare-schedule", "remove"):
        sub.add_parser(verb).add_argument("--home")
    if mc():
        mc().add_verbs(sub, home_required=False)
    args = ap.parse_args(argv)
    if args.verb in ("code-status", "apply-code"):
        return mc().run_verb(args, HERE, home_of(args), "auditor.py", machine, Stop)
    fn = {"configure": verb_configure, "check": verb_check, "run": verb_run, "status": verb_status,
          "prepare-schedule": verb_prepare, "remove": verb_remove}[args.verb]
    try:
        res = fn(args)
    except Stop as stop:
        res = (stop.code, stop.line, stop.nxt)
    if res is None:
        return EXIT_OK
    code, line, nxt = res
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    if mc():
        mc().tail(args, HERE, home_of(args), code_plan, ("check", "run", "remove"))
    return code


if __name__ == "__main__":
    sys.exit(main())
