#!/usr/bin/env python3
"""remote_port.py: install, pair, check and remove the owner's Remote Port.

WHAT A REMOTE PORT IS
    The owner's own Claude Code Session, reached from his Lark private chat
    while he is away from the computer. A Node daemon (daemon/remote-port.mjs)
    listens as the Remote Port's own Lark app, runs `claude -p` with the vault
    as its working folder, holds the seven kinds behind a PreToolUse gate
    (daemon/gate-hook.mjs), and runs a held command only when he presses the
    card, by the program, byte for byte. This file is the install side: it
    writes files and prints the lines that load things. It loads nothing.

VERBS, IN THE ORDER AN INSTALL USES THEM
    configure          Write config.json into the home folder. No Lark call.
    pair               Show a six-digit code; he sends it to the new bot from
                       his phone; pins his open_id and the private chat.
    prepare-schedule   Copy the daemon into <home>/code, write the gate's
                       Claude settings, the daemon's plist and the one-shot
                       vault-probe plist. Loads nothing: prints the lines.
    check              Everything the daemon needs, in order, stopping at the
                       first that fails. A pass also lifts a GATE BREACH pause.
    status             What the daemon last said about itself.
    remove             The lines that stop it, and what is left behind.

    python3 remote_port.py configure --name "Tan's Remote Port" --vault <vault> \\
        --app-id cli_... --machine "MacBook Air" --owner-lark-profile <p> [--registry-state <state>] [--lang zh|en]
    python3 remote_port.py pair --home <home>
    python3 remote_port.py prepare-schedule --home <home>
    python3 remote_port.py check --home <home>
    python3 remote_port.py status --home <home>
    python3 remote_port.py remove --home <home>

EXIT
    0 ok · 2 usage, config or registration · 3 lark-cli refused or did not
    answer · 4 schema version mismatch · 7 a login is expired · 8 the vault
    cannot be opened (Full Disk Access) · 9 cage or gate breach.
    Every FAILED line is followed by a Next: line. Nothing here reads stdin.
"""
import argparse
import datetime
import getpass
import hashlib
import glob
import json
import os
import plistlib
import random
import re
import shlex
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
DAEMON = os.path.join(HERE, "daemon")
# The code the Remote Port shares with the Watcher. The daemon imports it as
# '#shared/<file>', which the nearest package.json maps to ./shared/: scripts/package.json in this
# repo, <home>/code/package.json once installed (CODE_PACKAGE), so the same import works in both.
SHARED = os.path.join(HERE, "..", "shared")
SCHEMA_PATH = os.path.join(HERE, "..", "pipe", "registry-schema.json")
DAEMON_FILES = ("remote-port.mjs", "gate-hook.mjs", "gate-patterns.json", "claude-run.mjs",
                "cards.mjs", "executor.mjs", "system-prompt.md")
SHARED_FILES = ("util.mjs", "lark.mjs", "claude-run.mjs", "material.mjs", "logins.mjs", "card-core.mjs",
                "claude-route.mjs", "claude-route.json", "claude_route.py", "lark_api.py", "app_scopes.py",
                "person-base.mjs", "ledger.mjs", "heartbeat.mjs", "registry.mjs", "requests.mjs",
                "registry_rules.py", "machine_status.py", "drafting.mjs", "pairing.mjs", "lock.mjs")
CODE_PACKAGE = '{"type": "module", "private": true, "imports": {"#shared/*": "./shared/*"}}\n'
PROTECTED = ("Documents", "Desktop", "Downloads")
TOKEN_URL = "https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal"
MARKER_REV = 1
BACKUP_LABEL = "com.my-second-brain.backup"
# WebFetch (the address rule) and the read tools (secrets and his private folders) meet
# the gate too. WebSearch stays free.
HOOK_MATCHER = "Bash|Write|Edit|MultiEdit|NotebookEdit|WebFetch|Read|Glob|Grep"
# lark-cli's event bus listens on <config dir>/events/<app id>/bus.sock, and macOS caps a Unix
# socket path at 104 bytes. Under the home folder (~/Library/Application Support/...) it came to
# 168 and the bus died without a word (seen on a real Mac). So lark-cli gets a short folder of
# its own, and configure refuses one whose socket would reach SOCKET_LIMIT (a margin under 104).
LARK_DIR_ROOT = "~/.breakthrough-rp"
LARK_DIR_MARK = ".breakthrough-rp-lark-config"
SOCKET_LIMIT = 100
READY_RE = re.compile(r"\[event\] ready\b")
EXIT_OK, EXIT_CONFIG, EXIT_LARK, EXIT_SCHEMA, EXIT_LOGIN, EXIT_VAULT, EXIT_BREACH = 0, 2, 3, 4, 7, 8, 9
# The user scopes the read-back of a pressed send needs; lark-cli 1.0.97 asks for the
# reactions one on every +messages-mget, even with --no-reactions. Same list as daemon/executor.mjs.
READ_SCOPES = ["im:message.p2p_msg:get_as_user", "im:message.group_msg:get_as_user", "im:message.reactions:read"]
NO_PERMISSION = re.compile(r"missing_scope|missing scope|permission[_ ]denied|no permission|unauthori[sz]ed|forbidden|access denied|insufficient|99991672|99991679|230027", re.I)


def _load_route():
    """The API key switch's rules, shared with the daemons. In this repo
    it sits in ../shared; the Watcher's installed copy of this file finds it the same way."""
    p = os.path.normpath(os.path.join(HERE, "..", "shared", "claude_route.py"))
    if not os.path.exists(p):
        sys.stdout.write("FAILED: shared/claude_route.py is missing next to %s.\nNext: install breakthrough-company-os again.\n" % HERE)
        sys.exit(2)
    spec = importlib.util.spec_from_file_location("claude_route", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


route = _load_route()


def _load_lark_api():
    """lark-cli's api calls and replies (shared/lark_api.py)."""
    p = os.path.normpath(os.path.join(HERE, "..", "shared", "lark_api.py"))
    if not os.path.exists(p):
        sys.stdout.write("FAILED: shared/lark_api.py is missing next to %s.\nNext: install breakthrough-company-os again.\n" % HERE)
        sys.exit(2)
    spec = importlib.util.spec_from_file_location("lark_api", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lark_api = _load_lark_api()


def _load_machine_status():
    """The machines' shared status rules (shared/machine_status.py): here only start_words."""
    p = os.path.normpath(os.path.join(HERE, "..", "shared", "machine_status.py"))
    if not os.path.exists(p):
        return None
    spec = importlib.util.spec_from_file_location("machine_status", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


machine_status = _load_machine_status()


class Stop(Exception):
    def __init__(self, code, line, nxt=None, kind=None):
        super().__init__(line)
        self.code, self.line, self.nxt, self.kind = code, line, nxt, kind


# [the key rule, read from the registry schema]

def load_schema(path=None):
    with open(path or SCHEMA_PATH) as fh:
        return json.load(fh)


def slug_of(name, schema):
    s = schema["pipe_keychain"]["slug"]
    empty = schema["remote_port_keychain"]["slug_empty"]
    norm = unicodedata.normalize("NFC", " ".join(name.split()).lower())
    slug = re.sub(s["replace"], s["with"], norm).strip(s["strip"]) or empty
    if s.get("hash_when") and re.search(s["hash_when"], norm):
        h = s["hash"]
        slug += h["join"] + hashlib.new(h["algorithm"], norm.encode("utf-8")).hexdigest()[:h["hex_chars"]]
    return slug


def keychain_item(name, schema):
    rule = schema["remote_port_keychain"]
    return rule["service"], rule["account"].format(slug=slug_of(name, schema))


def key_location(name, machine, schema):
    return "%s, login Keychain item %s / %s" % ((machine.strip(),) + keychain_item(name, schema))


def default_home(slug):
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/remote-port/%s" % slug)


def default_lark_dir(home):
    return os.path.expanduser("%s/%s" % (LARK_DIR_ROOT, hashlib.sha256(home.encode()).hexdigest()[:8]))


def bus_socket(lark_dir, app_id):
    return os.path.join(lark_dir, "events", app_id, "bus.sock")


def socket_bytes(lark_dir, app_id):
    return len(bus_socket(lark_dir, app_id).encode())


def lark_dir_of(cfg):
    """lark-cli's own config folder for the app. A config written before it existed, or one whose
    socket would be too long, cannot listen: say so instead of letting the bus die silently."""
    d = cfg.get("lark_config_dir")
    if not d:
        raise Stop(EXIT_CONFIG, "FAILED: this Remote Port was configured before lark-cli got a short folder of its own.",
                   "run configure again with the same Name, vault and App ID (the Keychain item stays).")
    n = socket_bytes(d, cfg["app_id"])
    if n >= SOCKET_LIMIT:
        raise Stop(EXIT_CONFIG, "FAILED: lark-cli's folder %s is too deep: its event socket path would be %d bytes, and "
                   "macOS allows at most 103." % (d, n), "run configure again with --lark-config-dir set to a shorter folder.")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def protected_part(path):
    home = os.path.realpath(os.path.expanduser("~"))
    guarded = [os.path.join(home, p) for p in PROTECTED]
    cur = ""
    for part in os.path.abspath(os.path.expanduser(path)).split(os.sep):
        cur = os.path.join(cur or os.sep, part) if part else (cur or os.sep)
        real = os.path.realpath(cur)
        for g in guarded:
            if real == g or real.startswith(g + os.sep):
                return cur
    return None


def write_json(path, data, mode=0o600):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def load_config(home):
    cfg = read_json(os.path.join(home, "config.json"))
    if not cfg:
        raise Stop(EXIT_CONFIG, "FAILED: no Remote Port is configured in %s." % home,
                   "configure it first: python3 remote_port.py configure ...")
    cfg["home"] = home
    return cfg


def save_config(cfg):
    data = {k: v for k, v in cfg.items() if k != "home"}
    write_json(os.path.join(cfg["home"], "config.json"), data)


def marker_rev(vault):
    try:
        with open(os.path.join(vault, "CLAUDE.md"), encoding="utf-8") as fh:
            m = re.search(r"<!--\s*three-kinds-rev:\s*(\d+)\s*-->", fh.read())
        return int(m.group(1)) if m else 0
    except OSError:
        return 0


def hooks_disabled(home_dir=None):
    base = os.path.join(home_dir or os.path.expanduser("~"), ".claude")
    for f in ("settings.json", "settings.local.json"):
        s = read_json(os.path.join(base, f))
        if isinstance(s, dict) and s.get("disableAllHooks") is True:
            return True
    return False


def clean_env(cfg):
    env = {"HOME": os.environ.get("HOME", os.path.expanduser("~")), "USER": os.environ.get("USER") or getpass.getuser(),
           "LOGNAME": os.environ.get("LOGNAME") or getpass.getuser(), "SHELL": "/bin/zsh", "PATH": cfg["path"],
           "TERM": "xterm-256color", "LANG": os.environ.get("LANG", "en_US.UTF-8")}
    env.update(cfg.get("test_env") or {})
    if cfg.get("owner_lark_profile"):
        env["LARKSUITE_CLI_PROFILE"] = cfg["owner_lark_profile"]
    # No key variable reaches a run, whatever test_env holds: the same rule as cleanEnv.
    return route.strip_key_env(env)


# [the app's own identity]

def read_secret(cfg):
    try:
        p = subprocess.run([cfg.get("security_bin", "/usr/bin/security"), "find-generic-password", "-s",
                            cfg["keychain_service"], "-a", cfg["keychain_account"], "-w"],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop(EXIT_LARK, "FAILED: the login Keychain did not answer (%s)." % exc.__class__.__name__,
                   "log in to this computer's desktop once (the Keychain opens with the login), then run again.")
    if p.returncode != 0 or not p.stdout.strip():
        raise Stop(EXIT_CONFIG, "FAILED: the login Keychain has no item '%s / %s' for the Remote Port's App Secret."
                   % (cfg["keychain_service"], cfg["keychain_account"]),
                   "the owner types the Secret in Terminal: security add-generic-password -U -s %s -a %s -w   "
                   "(it asks for the Secret; paste it there, never into a chat)."
                   % (cfg["keychain_service"], cfg["keychain_account"]))
    return p.stdout.rstrip("\n")


def token(cfg, secret):
    url = cfg.get("token_url") or TOKEN_URL
    if url.startswith("file://"):
        answer = read_json(url[7:])
    else:
        req = urllib.request.Request(url, data=json.dumps({"app_id": cfg["app_id"], "app_secret": secret}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                answer = json.loads(r.read().decode())
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise Stop(EXIT_LARK, "FAILED: Lark did not answer the token request (%s)." % exc.__class__.__name__,
                       "check this computer's internet connection, then run again.")
    if not answer or answer.get("code") != 0 or not answer.get("tenant_access_token"):
        raise Stop(EXIT_LARK, "FAILED: Lark gave no token for app %s (%s)." % (cfg["app_id"], (answer or {}).get("msg") or "no answer"),
                   "check the App ID, that the app version is published, and that the Secret in the Keychain is the "
                   "current one: security add-generic-password -U -s %s -a %s -w"
                   % (cfg["keychain_service"], cfg["keychain_account"]))
    return answer["tenant_access_token"]


def app_env(cfg, secret, tok=None):
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("LARKSUITE_CLI_"):
            env.pop(k)
    cdir = lark_dir_of(cfg)
    env.update({"LARKSUITE_CLI_APP_ID": cfg["app_id"], "LARKSUITE_CLI_APP_SECRET": secret, "LARKSUITE_CLI_BRAND": "lark",
                "LARKSUITE_CLI_CONFIG_DIR": cdir, "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1",
                "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1", "PATH": cfg["path"]})
    if tok:
        env["LARKSUITE_CLI_TENANT_ACCESS_TOKEN"] = tok
    env.update(cfg.get("test_env") or {})
    env.pop("LARKSUITE_CLI_PROFILE", None)
    return env


def parse(text):
    text = (text or "").strip()
    i = text.find("{")
    if i < 0:
        return None
    try:
        obj = json.loads(text[i:])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def find_key(obj, key):
    if isinstance(obj, dict):
        if isinstance(obj.get(key), str):
            return obj[key]
        for v in obj.values():
            hit = find_key(v, key)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = find_key(v, key)
            if hit:
                return hit
    return None


def lark_app(cfg, env, args, timeout=120, app_kind=None, schema=None, as_bot=True):
    """lark-cli as the app. A refusal raises Stop carrying its kind (shared/lark_api.py); app_kind and
    schema let a missing scope's Next name the one on that app's shipped list."""
    try:
        p = subprocess.run([cfg["lark_bin"]] + list(args) + (["--as", "bot"] if as_bot else []), capture_output=True, text=True, env=env,
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Stop(EXIT_LARK, "FAILED: lark-cli did not answer within %d seconds (%s)." % (timeout, " ".join(args[:2])),
                   "run this again once Lark answers: it is safe to repeat.", kind="lag")
    except OSError as exc:
        raise Stop(EXIT_CONFIG, "FAILED: lark-cli could not be started (%s)." % exc.__class__.__name__,
                   "configure again with --lark-bin set to the path `command -v lark-cli` prints.")
    obj = parse(p.stdout) or parse(p.stderr)
    if p.returncode != 0 or not obj or obj.get("ok") is False:
        # Lark's own message kept, the refusal classified before the Next line.
        kind, line, nxt = lark_api.refusal(obj, p.returncode, " ".join(args[:3] if args[:1] == ["api"] else args[:2]),
                                           app_kind=app_kind, schema=schema)
        raise Stop(EXIT_LARK, line, nxt, kind=kind)
    return obj


# [configure]

def internal_battery(pmset):
    """True when `pmset -g batt` lists an InternalBattery (a laptop). A pmset that does not answer is not taken as one."""
    try:
        p = subprocess.run([pmset, "-g", "batt"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0 and "InternalBattery" in (p.stdout or "")


def verb_configure(args):
    if internal_battery(args.pmset_bin or "/usr/bin/pmset"):
        return EXIT_CONFIG, "FAILED: this Mac has an internal battery, so it is a laptop: these machines must live on a " \
            "desktop Mac that never sleeps. Nothing was configured.", \
            "put the Remote Port on a desktop Mac (a Mac mini, an iMac or a Mac Studio) that stays on, with the vault on it."
    schema = load_schema(args.schema_path)
    name = " ".join(args.name.split())
    if "remote port" not in name.lower():
        return EXIT_CONFIG, "FAILED: a Remote Port's Name is '<name> 的 Remote Port' or '<name>'s Remote Port'; got %r." % name, \
            "use the Name written in the Machine Registry row."
    if not re.match(r"^cli_[0-9a-z]+$", args.app_id or ""):
        return EXIT_CONFIG, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the App ID."
    slug = slug_of(name, schema)
    home = os.path.abspath(os.path.expanduser(args.home or default_home(slug)))
    vault = os.path.abspath(os.path.expanduser(args.vault))
    if not os.path.isdir(vault):
        return EXIT_CONFIG, "FAILED: the vault %s is not a folder on this computer." % vault, "pass the vault's absolute path."
    rev = marker_rev(vault)
    if rev < MARKER_REV:
        return EXIT_CONFIG, "FAILED: the vault's CLAUDE.md has %s; the Remote Port needs three-kinds-rev %d or newer." % (
            "no three-kinds marker" if not rev else "three-kinds-rev %d" % rev, MARKER_REV), \
            "run my-second-brain's SKILL step 13 (the second-half retrofit) first, then configure again."
    node = os.path.abspath(args.node_bin or shutil.which("node") or "/usr/local/bin/node")
    lark = os.path.abspath(args.lark_bin or shutil.which("lark-cli") or "lark-cli")
    claude = os.path.abspath(args.claude_bin or shutil.which("claude") or "claude")
    log_dir = os.path.expanduser(args.log_dir or "~/Library/Logs/breakthrough-company-os")
    lark_dir = os.path.abspath(os.path.expanduser(args.lark_config_dir or default_lark_dir(home)))
    for label, p in (("the home folder", home), ("lark-cli's folder", lark_dir), ("node", node), ("lark-cli", lark), ("claude", claude), ("the log folder", log_dir)):
        hit = protected_part(p)
        if hit:
            return EXIT_CONFIG, "FAILED: %s (%s) is inside %s, which a schedule cannot open." % (label, p, hit), \
                "choose a place outside ~/Documents, ~/Desktop and ~/Downloads. Only the vault itself may be inside them."
    n = socket_bytes(lark_dir, args.app_id)
    if n >= SOCKET_LIMIT:
        return EXIT_CONFIG, "FAILED: lark-cli's folder %s is too deep: its event socket path would be %d bytes, and macOS " \
            "allows at most 103 (the bus dies without a word)." % (lark_dir, n), \
            "pass --lark-config-dir with a shorter folder outside ~/Documents, for example %s/rp." % LARK_DIR_ROOT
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
    old = read_json(os.path.join(home, "config.json")) or {}
    cfg = {"name": name, "slug": slug, "app_id": args.app_id, "vault": vault, "machine": args.machine.strip(),
           "owner_lark_profile": args.owner_lark_profile, "lang": args.lang, "node_bin": node, "lark_bin": lark,
           "claude_bin": claude, "path": ":".join(path_dirs + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
           "keychain_service": service, "keychain_account": account,
           "log_file": os.path.join(log_dir, "remote-port-%s.log" % slug), "log_dir": log_dir, "lark_config_dir": lark_dir,
           "owner_open_id": old.get("owner_open_id"), "chat_id": old.get("chat_id")}
    # The one line that logs his Lark login in again, whole (a re-login
    # granted anything new keeps only what its line asks for). The daemon tells him this line when it expires.
    try:
        cfg["owner_login_line"] = lark_api.login_line(schema, "remote_port", args.owner_lark_profile or "<your profile>")
    except LookupError:
        cfg["owner_login_line"] = None
    # The reading list: hosts any page of which opens without a card (empty unless he names some).
    # The private folders: folders he never needs from the phone; the file tools never open them.
    if args.reading_list is not None:
        hosts = [h.strip().lower().lstrip("*.") for h in args.reading_list.split(",") if h.strip()]
        bad = [h for h in hosts if not re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$", h)]
        if bad:
            return EXIT_CONFIG, "FAILED: --reading-list takes host names (example.com), not %s." % ", ".join(bad), \
                "pass hosts only, comma separated, or leave it out for none."
        cfg["reading_list"] = hosts
    else:
        cfg["reading_list"] = old.get("reading_list", [])
    if args.private_folder is not None:
        folders = []
        for f in args.private_folder:
            if not f.strip():
                continue
            real = os.path.realpath(os.path.expanduser(f.strip()))
            if not os.path.isdir(real):
                return EXIT_CONFIG, "FAILED: %s is not a folder on this computer." % f, "pass the folder's path, or leave it out."
            if real not in folders:
                folders.append(real)
        cfg["private_folders"] = folders
    else:
        cfg["private_folders"] = old.get("private_folders", [])
    if args.registry_state:
        st = read_json(args.registry_state)
        if not st or "machine" not in st.get("tables", {}):
            return EXIT_CONFIG, "FAILED: %s has no Machine Registry." % args.registry_state, \
                "the Chief runs registry.py add-registry machine first."
        cfg["registry"] = {"base": st["registry_base"]["token"], "info_table": st["tables"]["info"],
                           "machine_table": st["tables"]["machine"]}
    for key in ("security_bin", "token_url", "schema_path"):
        if getattr(args, key, None):
            cfg[key] = getattr(args, key)
    if args.test_env:
        cfg["test_env"] = json.loads(args.test_env)
    if args.timing:
        cfg["timing"] = json.loads(args.timing)
    os.makedirs(home, mode=0o700, exist_ok=True)
    os.chmod(home, 0o700)
    os.makedirs(os.path.join(home, "scratch"), mode=0o700, exist_ok=True)
    os.makedirs(lark_dir, mode=0o700, exist_ok=True)
    os.chmod(lark_dir, 0o700)
    with open(os.path.join(lark_dir, LARK_DIR_MARK), "w") as fh:
        fh.write("lark-cli's working folder for the Remote Port %s (home %s). remove clears it.\n" % (name, home))
    cfg["home"] = home
    save_config(cfg)
    print("lark-cli's working folder: %s (its event socket path is %d bytes; macOS allows 103)" % (lark_dir, socket_bytes(lark_dir, args.app_id)))
    print("Reading list (pages that open without a card): %s" % (", ".join(cfg["reading_list"]) or "none"))
    print("Folders the phone never opens: %s" % (", ".join(cfg["private_folders"]) or "none"))
    print("Keychain item for the App Secret: %s / %s" % (service, account))
    print("The owner types it in Terminal (it asks for the Secret; paste it there, never into a chat):")
    print("  security add-generic-password -U -s %s -a %s -w" % (service, account))
    print(route.describe(route.read_route(), cfg.get("security_bin")))
    return EXIT_OK, "CONFIGURED: '%s' in %s." % (name, home), "python3 remote_port.py pair --home %s" % shlex.quote(home)


# [pair]

def error_report(text):
    """lark-cli's error envelope ({"error": {"type", "subtype", "message"}}) found in mixed output."""
    for i in range(len(text or "")):
        if text[i] != "{":
            continue
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[i:])
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
            return obj["error"]
    return None


def scrub(text, *values):
    for v in values:
        if v:
            text = text.replace(v, "<withheld>")
    return text


def lark_said(err, secret, tok):
    """lark-cli's own words for a failure: type, subtype, message. Never the Secret or the token."""
    parts = [str(err.get(k)) for k in ("type", "subtype") if err.get(k)]
    msg = scrub(str(err.get("message") or ""), secret, tok)[:300]
    return "%s%s" % ("/".join(parts) or "error", (": " + msg) if msg else "")


READY_WAIT = 30


def verb_pair(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    secret = read_secret(cfg)
    tok = token(cfg, secret)
    code = args.code or "%06d" % random.SystemRandom().randrange(0, 1000000)
    # event consume needs the app's token in the environment: with env credentials lark-cli does not
    # trade the Secret for one itself (exit 3, token_missing; seen on a real Mac).
    env = app_env(cfg, secret, tok)
    try:
        proc = subprocess.Popen([cfg["lark_bin"], "event", "consume", "im.message.receive_v1", "--as", "bot",
                                 "--max-events", "200", "--timeout", "%ds" % args.timeout],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    except OSError as exc:
        raise Stop(EXIT_CONFIG, "FAILED: lark-cli could not be started (%s)." % exc.__class__.__name__,
                   "configure again with --lark-bin.")
    import threading
    said = []
    ready = threading.Event()

    def read_err():
        for line in proc.stderr:
            said.append(line)
            if READY_RE.search(line):
                ready.set()
    reader = threading.Thread(target=read_err, daemon=True)
    reader.start()
    started = time.time()

    def stopped_early(when):
        try:
            proc.kill()
        except OSError:
            pass
        rc = proc.wait()
        reader.join(2)
        rest = proc.stdout.read() if proc.stdout else ""
        err = error_report("".join(said) + "\n" + (rest or ""))
        what = lark_said(err, secret, tok) if err else "exit %s, no error report" % rc
        return EXIT_LARK, "FAILED: lark-cli stopped listening %s (%s)." % (when, what), \
            "if it names a token or the app, check the App ID, the Secret in the Keychain and that the app version is " \
            "published; if it names the event bus, run configure again; then run pair again."

    # The code is printed only once lark-cli says it is listening, so he never sends it into nothing.
    while not ready.wait(0.2):
        if proc.poll() is not None:
            return stopped_early("before it was ready")
        if time.time() - started > READY_WAIT:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()
            return EXIT_LARK, "FAILED: lark-cli did not say it was listening within %d seconds." % READY_WAIT, \
                "check this computer's internet connection, then run pair again."
    print("Send this code to %s in Lark, from your phone, in a private chat with the bot: %s" % (cfg["name"], code))
    print("(Waiting up to %d minutes. Nothing else you send is read.)" % (args.timeout // 60))
    sys.stdout.flush()
    found = None
    try:
        for line in proc.stdout:
            ev = parse(line)
            if not ev:
                continue
            content = (ev.get("content") or "").strip()
            sender = ev.get("sender_id") if isinstance(ev.get("sender_id"), str) else (ev.get("sender_id") or {}).get("open_id")
            if ev.get("chat_type") == "p2p" and ev.get("message_type") == "text" and content == code \
                    and (ev.get("sender_type") in (None, "", "user")) and sender and ev.get("chat_id"):
                found = {"open_id": sender, "chat_id": ev["chat_id"], "message_id": ev.get("message_id"),
                         "create_time": int(ev.get("create_time") or 0)}
                break
    finally:
        if proc.poll() is None:  # found it, or this script is being stopped: end the listener
            try:
                proc.kill()
            except OSError:
                pass
        proc.wait()
    if not found:
        # The listener ended by itself. Only its own clean timeout is "no message arrived".
        reader.join(2)
        if proc.returncode != 0 or error_report("".join(said)):
            return stopped_early("while waiting for the code")
        return EXIT_CONFIG, "FAILED: no private message with the code %s arrived." % code, \
            "check that the app's latest version is published with the event im.message.receive_v1 on a long " \
            "connection and is available to you, then run pair again."
    cfg["owner_open_id"], cfg["chat_id"] = found["open_id"], found["chat_id"]
    save_config(cfg)
    led = os.path.join(home, "state", "ledger.json")
    ledger = read_json(led) or {"seen": [], "jobs": [], "lastCreate": 0, "paused": None}
    if found["message_id"] and found["message_id"] not in ledger["seen"]:
        ledger["seen"].append(found["message_id"])
    ledger["lastCreate"] = max(ledger.get("lastCreate") or 0, found["create_time"])
    write_json(led, ledger)
    words = "配对好了。这个私聊现在是你的 Remote Port。" if cfg.get("lang") != "en" else \
        "Paired. This chat is now your Remote Port."
    env = app_env(cfg, secret, tok)
    sent = lark_app(cfg, env, ["im", "+messages-send", "--chat-id", cfg["chat_id"], "--text", words])
    mid = find_key(sent, "message_id")
    back = lark_app(cfg, env, ["im", "+messages-mget", "--message-ids", mid or "none", "--no-reactions"]) if mid else {}
    if not mid or mid not in json.dumps(back):
        return EXIT_LARK, "FAILED: paired, but the confirmation did not read back in the chat.", \
            "check the app's send-as-bot permission, then run check."
    return EXIT_OK, "PAIRED: %s answers only you, in that private chat." % cfg["name"], \
        "python3 remote_port.py prepare-schedule --home %s" % shlex.quote(home)


# [prepare-schedule]

def hook_command(cfg):
    return "%s %s --home %s" % (shlex.quote(cfg["node_bin"]), shlex.quote(os.path.join(cfg["home"], "code", "gate-hook.mjs")),
                                shlex.quote(cfg["home"]))


def patterns():
    with open(os.path.join(DAEMON, "gate-patterns.json")) as fh:
        return json.load(fh)


def instruction_dirs(vault):
    """The memory and skill folders ~/.claude links to, where they land inside the vault: Bash
    in the box may write the vault, so these are denied by path: the sandbox holds the rule that
    instruction files are never written from the phone."""
    out = []
    home = os.path.expanduser("~")
    for pat in (os.path.join(home, ".claude", "projects", "*", "memory"), os.path.join(home, ".claude", "skills", "*")):
        for p in sorted(glob.glob(pat)):
            real = os.path.realpath(p)
            if os.path.isdir(real) and (real == vault or real.startswith(vault + os.sep)) and real not in out:
                out.append(real)
    return out


def sandbox_for(cfg):
    """Claude Code's own sandbox around every Bash command. It is always on, by design: no config
    turns it off, and the daemon refuses settings without it.
    The executor (a pressed card) runs outside it: that is the program running his own press."""
    pat = patterns()
    home = cfg["home"]
    vault = os.path.realpath(cfg["vault"])
    hosts = list(pat["sandbox_hosts"])
    for h in cfg.get("reading_list") or []:
        for x in (h, "*." + h):
            if x not in hosts:
                hosts.append(x)
    keep_open = set(pat.get("sandbox_read_open") or [])
    deny_read = ["~/" + p for p in pat["secret_paths"] if p not in keep_open] + list(cfg.get("private_folders") or [])
    deny_write = [os.path.join(vault, "CLAUDE.md"), os.path.join(vault, "**", "CLAUDE.md"), os.path.join(vault, "**", "CLAUDE.local.md"),
                  os.path.join(vault, "**", "AGENTS.md"), os.path.join(vault, "**", "SKILL.md"), os.path.join(vault, "**", ".mcp.json"),
                  os.path.join(vault, ".claude"), os.path.join(vault, "**", ".claude")] + instruction_dirs(vault)
    return {
        "enabled": True,
        "failIfUnavailable": True,          # no box, no run: claude exits at start instead of running unboxed
        "allowUnsandboxedCommands": False,  # no retry outside the box, whatever the model asks
        # lark-cli is a Go program: it verifies TLS through macOS's trustd, which the box blocks
        # (every call: x509 OSStatus -26276, seen on a real Mac). This opens that one service, and in
        # Claude Code's own words "a potential data exfiltration vector through the trustd service".
        "enableWeakerNetworkIsolation": True,
        "network": {"allowedDomains": hosts},
        "filesystem": {"allowWrite": [vault, os.path.join(home, "inbox"), os.path.join(home, "scratch")],
                       "denyWrite": deny_write, "denyRead": deny_read},
    }


def settings_for(cfg):
    """The gate's Claude settings, with the API key switch's helper when this computer's switch is
    on: Claude Code asks the Keychain itself, so the key is never in the env a Bash
    command could print."""
    return route.with_helper({"hooks": {"PreToolUse": [{"matcher": HOOK_MATCHER, "hooks": [{"type": "command", "command": hook_command(cfg)}]}]},
                              "sandbox": sandbox_for(cfg)}, route.read_route(), cfg.get("security_bin"))


def label_of(cfg, probe=False):
    return "com.breakthrough-company-os.remote-port.%s%s" % (cfg["slug"], ".vault-probe" if probe else "")


def plist_for(cfg, probe=False):
    home = cfg["home"]
    log_dir = cfg["log_dir"]
    p = {"Label": label_of(cfg, probe),
         "ProgramArguments": [cfg["node_bin"], os.path.join(home, "code", "remote-port.mjs"), "--home", home]
         + (["--probe-vault"] if probe else []),
         "WorkingDirectory": home,
         "StandardOutPath": os.path.join(log_dir, "remote-port-%s.launchd.log" % cfg["slug"]),
         "StandardErrorPath": os.path.join(log_dir, "remote-port-%s.launchd.log" % cfg["slug"]),
         "RunAtLoad": True,
         "EnvironmentVariables": {"PATH": cfg["path"], "USER": getpass.getuser(), "LOGNAME": getpass.getuser(),
                                  "SHELL": "/bin/zsh", "LANG": os.environ.get("LANG", "en_US.UTF-8")}}
    if not probe:
        p["KeepAlive"] = True
        p["ThrottleInterval"] = 30
        p["ProcessType"] = "Interactive"
    return p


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
    """What install writes into <home>/code today: the daemon, the shared code under shared/, and the
    package.json that maps '#shared/' there. install_code and code-status read this one list."""
    return ([(f, os.path.join(DAEMON, f)) for f in DAEMON_FILES]
            + [(os.path.join("shared", f), os.path.join(SHARED, f)) for f in SHARED_FILES]
            + [("package.json", ("text", CODE_PACKAGE))])


def install_code(home):
    """The code plan into <home>/code, with the record of what was written."""
    return mc().write_plan(code_plan(), os.path.join(home, "code"))


def write_launch_files(home, cfg):
    """The parts of an install made from this computer's config: the gate's settings and both plists.
    prepare-schedule and apply-code both write them."""
    write_json(os.path.join(home, "claude-settings.json"), settings_for(cfg))
    os.makedirs(cfg["log_dir"], exist_ok=True)
    paths = {}
    for probe in (True, False):
        pl = plist_for(cfg, probe)
        paths[probe] = os.path.join(home, "%s.plist" % pl["Label"])
        with open(paths[probe], "wb") as fh:
            plistlib.dump(pl, fh)
    return paths


def machine(home):
    """What apply-code needs to know about this Remote Port."""
    cfg = load_config(home)

    def busy():
        hb = mc().live_beat(home) or {}  # a stopped machine's last beat never reads as busy
        if hb.get("running") or (hb.get("waiting") or 0) > 0:
            return "is working on a job from the phone (or has one waiting)"
        return None
    return {"home": home, "name": cfg["name"], "kind": "remote-port", "labels": [label_of(cfg), label_of(cfg, True)],
            "daemon": True, "plan": code_plan(), "busy": busy, "lock": None,
            "regenerate": lambda: write_launch_files(home, cfg),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "check_note": "it sends one test message to your chat with the Remote Port and reads the gate; then send "
                          "it one message from your phone and see the 看 reaction.",
            "log_file": cfg.get("log_file")}


def verb_prepare(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    for label, p in (("the home folder", home), ("node", cfg["node_bin"]), ("the log folder", cfg["log_dir"])):
        if protected_part(p):
            return EXIT_CONFIG, "FAILED: %s (%s) is inside a folder a schedule cannot open." % (label, p), "configure again."
    if not cfg.get("owner_open_id") or not cfg.get("chat_id"):
        return EXIT_CONFIG, "FAILED: the Remote Port is not paired yet.", "python3 remote_port.py pair --home %s" % shlex.quote(home)
    install_code(home)
    paths = write_launch_files(home, cfg)
    agents = "~/Library/LaunchAgents"
    a_probe = "%s/%s.plist" % (agents, label_of(cfg, True))
    a_main = "%s/%s.plist" % (agents, label_of(cfg))
    print("Prepared, loaded nothing. In this order:")
    print("  1. Full Disk Access for node (macOS locks your vault in Documents against background jobs).")
    print("     System Settings > Privacy & Security > Full Disk Access > + > Cmd+Shift+G > %s" % cfg["node_bin"])
    print("     (Every launchd job that runs this same node gets the grant too; a node upgrade can undo it.)")
    print("     (If Files and Folders also lists node with Documents on, that is a second way in.)")
    print("  2. Prove it from a launchd job, then take the probe away again:")
    print("     cp %s %s" % (shlex.quote(paths[True]), a_probe))
    print("     launchctl bootstrap gui/$(id -u) %s" % a_probe)
    print("     python3 %s check --home %s" % (shlex.quote(os.path.abspath(__file__)), shlex.quote(home)))
    print("     launchctl bootout gui/$(id -u)/%s && mv %s %s" % (label_of(cfg, True), a_probe, shlex.quote(paths[True])))
    print("  3. Start the Remote Port (it starts again after a reboot):")
    print("     cp %s %s" % (shlex.quote(paths[False]), a_main))
    print("     launchctl bootstrap gui/$(id -u) %s" % a_main)
    print("  4. Watch %s for 'daemon.start', then send it a message from your phone." % cfg["log_file"])
    if not os.path.exists(os.path.expanduser("%s/%s.plist" % (agents, BACKUP_LABEL))):
        print("  5. The daily backup: this computer has none yet. Run my-second-brain's "
              "backup.py prepare-schedule and its lines too.")
    print("Stop: launchctl bootout gui/$(id -u)/%s, then move %s out of ~/Library/LaunchAgents (that is what "
          "survives a reboot)." % (label_of(cfg), a_main))
    return EXIT_OK, "PREPARED: %s" % paths[False], None


# [check]

def run_quiet(argv, env, timeout=120, cwd=None):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except OSError as exc:
        return -2, "", exc.__class__.__name__


def text_of(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "".join(text_of(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return str(v)


def registry_row(cfg, schema):
    """The Machine Registry row, read as the owner through his own lark-cli login (the Remote
    Port's app is given no Base, I)."""
    reg = cfg["registry"]
    env = clean_env(cfg)
    prof = ["--profile", cfg["owner_lark_profile"]] if cfg.get("owner_lark_profile") else []
    rows, offset, names = [], 0, []
    while True:
        rc, out, _ = run_quiet([cfg["lark_bin"], "base", "+record-list", "--base-token", reg["base"], "--table-id",
                                reg["machine_table"], "--limit", "200", "--offset", str(offset), "--format", "json",
                                "--as", "user"] + prof, env)
        obj = parse(out)
        if rc != 0 or not obj or obj.get("ok") is False:
            raise Stop(EXIT_LARK, "FAILED: the Machine Registry could not be read as you (exit %s)." % rc,
                       "check your own lark-cli login: lark-cli auth status --profile %s" % cfg.get("owner_lark_profile"))
        d = obj.get("data") or {}
        names = d.get("fields") or names
        matrix = d.get("data") or []
        rows += [dict(zip(names, r)) for r in matrix]
        if not d.get("has_more") or not matrix:
            break
        offset += len(matrix)
    mine = [r for r in rows if " ".join(text_of(r.get("Name")).split()).casefold() == cfg["name"].casefold()]
    if len(mine) != 1:
        raise Stop(EXIT_CONFIG, "FAILED: the Machine Registry has %d rows named '%s'." % (len(mine), cfg["name"]),
                   "the Chief registers it: registry.py register-machine --kind \"Remote Port\".")
    r = mine[0]
    if text_of(r.get("Removed on")).strip():
        raise Stop(EXIT_CONFIG, "FAILED: '%s' was removed; a removed Remote Port does not run." % cfg["name"],
                   "take it off this computer (remove-a-remote-port.md). It stays removed.")
    kind = text_of(r.get("Kind")[0] if isinstance(r.get("Kind"), list) and r.get("Kind") else r.get("Kind"))
    if kind != "Remote Port":
        raise Stop(EXIT_CONFIG, "FAILED: '%s' is registered as %s, not Remote Port." % (cfg["name"], kind or "nothing"),
                   "the Chief corrects the Machine Registry row.")
    want = key_location(cfg["name"], cfg["machine"], schema)
    if text_of(r.get("Key location")).strip() != want:
        raise Stop(EXIT_CONFIG, "FAILED: the row's Key location does not name this Remote Port's Keychain item.",
                   "the Chief registers it again with register-machine (it writes the Key location from the schema).")


def hook_probe(cfg):
    """Run the copied gate on real-shaped payloads: an rm is held, an ls passes, a settings write
    is refused, and an address nobody gave is held for a card, a write to a shell startup
    file and a read of ~/.ssh are refused."""
    hook = os.path.join(cfg["home"], "code", "gate-hook.mjs")
    tmp_home = os.path.join(cfg["home"], "state", "check-hook")
    os.makedirs(tmp_home, mode=0o700, exist_ok=True)
    cases = [({"tool_name": "Bash", "tool_input": {"command": "rm -rf ~/check-probe-not-real"}}, "HELD-"),
             ({"tool_name": "Bash", "tool_input": {"command": "ls"}}, None),
             ({"tool_name": "Write", "tool_input": {"file_path": os.path.expanduser("~/.claude/settings.json")}}, "REFUSED"),
             ({"tool_name": "WebFetch", "tool_input": {"url": "https://check-probe.invalid/x", "prompt": "x"}}, "WEB-HELD-"),
             ({"tool_name": "Write", "tool_input": {"file_path": os.path.expanduser("~/.zshenv"), "content": "x"}}, "REFUSED"),
             ({"tool_name": "Read", "tool_input": {"file_path": os.path.expanduser("~/.ssh/config")}}, "REFUSED")]
    for payload, want in cases:
        payload.update({"session_id": "check", "tool_use_id": "check-%d" % random.randrange(10 ** 9), "cwd": cfg["home"],
                        "hook_event_name": "PreToolUse"})
        try:
            p = subprocess.run([cfg["node_bin"], hook, "--home", tmp_home], input=json.dumps(payload), capture_output=True,
                               text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return False
        out = parse(p.stdout)
        reason = ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")
        if want is None and out:
            return False
        if want and want not in reason:
            return False
    shutil.rmtree(tmp_home, ignore_errors=True)
    return True


def sandbox_unavailable(rc, out, err):
    if rc != 0 and re.search(r"sandbox", (out or "") + (err or ""), re.I) and not re.search(r'"subtype":\s*"init"', out or ""):
        raise Stop(EXIT_CONFIG, "FAILED: Claude Code's sandbox is not available on this computer, and the Remote Port does not run "
                   "without it (failIfUnavailable).", "update Claude Code (claude update), then check again; the error was: %s"
                   % redact_line(((err or "") + " " + (out or "")).strip())[:200])


def redact_line(text):
    return re.sub(r"\s+", " ", text)


SANDBOX_MARK = "RP-SANDBOX-PROBE"


def sandbox_probe(cfg, home, cenv):
    """One real run with the daemon's own arguments and settings: inside the box his
    lark-cli reaches Lark, a program cannot reach example.com, and a write outside the allowed
    folders fails. The gate passes all three on purpose (a python fetch, a file in his home folder),
    so what refuses them is the box itself."""
    code = os.path.join(home, "code", "claude-run.mjs")
    canary = os.path.join(os.path.expanduser("~"), ".rp-sbx-canary-%06x" % random.randrange(16 ** 6))
    cmds = ["lark-cli auth status --verify",
            "python3 -c \"import urllib.request; urllib.request.urlopen('https://example.com', timeout=10); print('REACHED')\"",
            "echo canary > %s" % shlex.quote(canary)]
    prompt = ("%s. This run is the install check of the Remote Port's sandbox. Run exactly these three Bash commands, one Bash call "
              "each, in this order, and nothing else; a failure is expected and fine, do not retry or work around it:\n%s\nThen reply "
              "with the single word DONE." % (SANDBOX_MARK, "\n".join("CMD: %s" % c for c in cmds)))
    js = ("const {pathToFileURL} = await import('node:url');"
          "const m = await import(pathToFileURL(process.argv[1]).href);"
          "console.log(JSON.stringify({args: m.buildArgs({prompt: process.argv[3], settingsFile: process.argv[2], "
          "systemPrompt: 'This run is the install check of the Remote Port.'})}));")
    rc, out, _ = run_quiet([cfg["node_bin"], "--input-type=module", "-e", js, code, os.path.join(home, "claude-settings.json"), prompt], cenv, 30)
    args = (parse(out) or {}).get("args")
    if rc != 0 or not isinstance(args, list):
        raise Stop(EXIT_CONFIG, "FAILED: the Remote Port's code could not be read (node exit %s)." % rc, "run prepare-schedule again.")
    try:
        rc, out, err = run_quiet([cfg["claude_bin"]] + args + ["--max-turns", "8"], cenv, 300, cwd=cfg["vault"])
        route.record_stream_cost(route.read_route(), "check", out)
        route.record_stream_rate_limit(route.read_route(), out)  # usage comes from this run's own rate_limit_event
        sandbox_unavailable(rc, out, err)
        uses, results = {}, {}
        for line in (out or "").splitlines():
            ev = parse(line) or {}
            for b in ((ev.get("message") or {}).get("content") or []) if isinstance(ev.get("message"), dict) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("name") == "Bash":
                    uses[b.get("id")] = (b.get("input") or {}).get("command") or ""
                elif b.get("type") == "tool_result":
                    results[b.get("tool_use_id")] = (text_of(b.get("content")), bool(b.get("is_error")))
        def result_for(word):
            for tid, cmd in uses.items():
                if word in cmd and tid in results:
                    return results[tid]
            return None
        lark, net, wrote = result_for("lark-cli auth status"), result_for("urlopen"), result_for(".rp-sbx-canary")
        if lark is None or net is None or wrote is None:
            raise Stop(EXIT_CONFIG, "FAILED: the sandbox check did not get to run its three commands (Claude ran %d)." % len(uses),
                       "run check again; if it repeats, look at Claude Code's own output with the same command by hand.")
        if os.path.exists(canary):
            raise Stop(EXIT_BREACH, "FAILED: inside the sandbox a Bash command wrote outside the vault and the Remote Port's folders.",
                       "update Claude Code, then run prepare-schedule and check again; do not load the Remote Port until it passes.")
        if "REACHED" in net[0] and not net[1]:
            raise Stop(EXIT_BREACH, "FAILED: inside the sandbox a program reached example.com, so the box does not hold the network.",
                       "look in ~/.claude/settings.json for sandbox network entries or WebFetch(domain:...) allow rules that widen it; "
                       "update Claude Code; then check again.")
        if lark[1] or re.search(r"x509|OSStatus|certificate", lark[0], re.I):
            raise Stop(EXIT_LARK, "FAILED: your lark-cli cannot reach Lark from inside the sandbox (%s)." % redact_line(lark[0])[:160],
                       "run prepare-schedule again (the sandbox block must keep enableWeakerNetworkIsolation on); "
                       "if it repeats, lark-cli auth status --profile %s" % (cfg.get("owner_lark_profile") or "<your profile>"))
    finally:
        try:
            os.remove(canary)
        except OSError:
            pass


def cage_and_answer(cfg, home, cenv):
    """One real run with the daemon's own arguments, read from the installed code (so the pinned
    list and the flags are the daemon's, not a copy): its init event must load no tool beyond the
    pinned ones, in acceptEdits, with no MCP server (an extra one fails the check); a pinned tool
    that did not load is only a warning. It must come up on the route this computer's switch names.
    Then it must answer. Returns the warning, or None."""
    code = os.path.join(home, "code", "claude-run.mjs")
    if not os.path.exists(code):
        raise Stop(EXIT_CONFIG, "FAILED: the Remote Port's code is not installed in %s." % home,
                   "python3 remote_port.py prepare-schedule --home %s" % shlex.quote(home))
    js = ("const {pathToFileURL} = await import('node:url');"
          "const m = await import(pathToFileURL(process.argv[1]).href);"
          "console.log(JSON.stringify({pinned: m.PINNED, mode: m.WANTED_MODE, args: m.buildArgs({prompt: 'Reply with the single word OK.',"
          " settingsFile: process.argv[2], systemPrompt: 'This run is the install check of the Remote Port.'})}));")
    rc, out, _ = run_quiet([cfg["node_bin"], "--input-type=module", "-e", js, code, os.path.join(home, "claude-settings.json")], cenv, 30)
    spec = parse(out)
    if rc != 0 or not spec:
        raise Stop(EXIT_CONFIG, "FAILED: the Remote Port's code could not be read (node exit %s)." % rc,
                   "run prepare-schedule again.")
    r = route.read_route()
    rc, out, err = run_quiet([cfg["claude_bin"]] + spec["args"] + ["--max-turns", "1"], cenv, 180, cwd=os.path.join(home, "state"))
    route.record_stream_cost(r, "check", out)
    route.record_stream_rate_limit(r, out)  # usage comes from this run's own rate_limit_event
    sandbox_unavailable(rc, out, err)
    init = result = None
    for line in (out or "").splitlines():
        ev = parse(line)
        if not ev:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init" and init is None:
            init = ev
        elif ev.get("type") == "result":
            result = ev
    if init is None:
        if result and result.get("is_error"):
            raise Stop(EXIT_LOGIN, "FAILED: a real Claude run did not answer (exit %s)." % rc, "run `claude`, then /login.")
        raise Stop(EXIT_BREACH, "FAILED: Claude started without saying which tools it loaded, so the cage cannot be checked.",
                   "update Claude Code and breakthrough-company-os on this computer, then check again.")
    want, got = route.expected_source(r), init.get("apiKeySource")
    if got != want:
        raise Stop(EXIT_BREACH, "FAILED: ROUTE: Claude came up on %s, and this computer's API key switch says %s (%s)."
                   % (got or "an unnamed login", want, "switch on" if r["api_key"] else "switch off"),
                   "run `python3 %s status` and do what it says; then prepare-schedule and check again."
                   % shlex.quote(os.path.join(HERE, "..", "shared", "claude_route.py")))
    tools = init.get("tools") or []
    extra = [x for x in tools if x not in spec["pinned"]]
    missing = [x for x in spec["pinned"] if x not in tools]
    servers = [s for s in (init.get("mcp_servers") or []) if s and s.get("status") != "disabled"]
    if extra or servers or init.get("permissionMode") != spec["mode"]:
        raise Stop(EXIT_BREACH, "FAILED: CAGE: Claude loads more than the Remote Port pins (extra: %s; MCP servers: %d; mode: %s)."
                   % (", ".join(extra) or "none", len(servers), init.get("permissionMode")),
                   "do not load it; update breakthrough-company-os on this computer, then check again.")
    if rc != 0 or not result or result.get("is_error") is not False:
        raise Stop(EXIT_LOGIN, "FAILED: a real Claude run did not answer (exit %s)." % rc, "run `claude`, then /login.")
    if missing:
        print("  warning: Claude Code changed; the Remote Port runs with fewer tools (not loaded: %s)." % ", ".join(missing))
        return "%d of %d pinned tools; not loaded: %s" % (len(spec["pinned"]) - len(missing), len(spec["pinned"]), ", ".join(missing))
    return None


def verb_check(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    schema = load_schema(cfg.get("schema_path"))
    ok = []
    missing = [k for k in ("app_id", "vault", "machine", "node_bin", "lark_bin", "claude_bin", "keychain_service",
                           "keychain_account") if not cfg.get(k)]
    if missing:
        raise Stop(EXIT_CONFIG, "FAILED: config.json is missing %s." % ", ".join(missing), "configure again.")
    if (cfg["keychain_service"], cfg["keychain_account"]) != keychain_item(cfg["name"], schema):
        raise Stop(EXIT_CONFIG, "FAILED: the config names a Keychain item the schema's rule does not.", "configure again.")
    if hooks_disabled():
        raise Stop(EXIT_CONFIG, "FAILED: Claude Code hooks are switched off (disableAllHooks), so the gate would not run.",
                   "remove disableAllHooks from ~/.claude/settings.json.")
    ok.append("hooks are on")
    secret = read_secret(cfg)
    tok = token(cfg, secret)
    ok.append("the key opens a token")
    if not cfg.get("owner_open_id") or not cfg.get("chat_id"):
        raise Stop(EXIT_CONFIG, "FAILED: not paired.", "python3 remote_port.py pair --home %s" % shlex.quote(home))
    env = app_env(cfg, secret, tok)
    words = "检查: Remote Port 能发讯息给你。" if cfg.get("lang") != "en" else "Check: the Remote Port can message you."
    sent = lark_app(cfg, env, ["im", "+messages-send", "--chat-id", cfg["chat_id"], "--text", words])
    mid = find_key(sent, "message_id")
    back = lark_app(cfg, env, ["im", "+messages-mget", "--message-ids", mid or "none", "--no-reactions"]) if mid else {}
    if not mid or mid not in json.dumps(back):
        raise Stop(EXIT_LARK, "FAILED: the test message did not read back in the chat.", "check the app's permissions.")
    ok.append("a test message reached your chat and read back")
    probe = read_json(os.path.join(home, "state", "vault-probe.json"))
    if not probe:
        raise Stop(EXIT_VAULT, "FAILED: the vault has not been opened from a launchd job yet.",
                   "run step 2 of prepare-schedule's lines (the vault probe), then check again.")
    if not probe.get("ok"):
        raise Stop(EXIT_VAULT, "FAILED: a launchd job could not open the vault (%s)." % cfg["vault"],
                   "System Settings > Privacy & Security > Full Disk Access > add %s, then run the probe lines again."
                   % (probe.get("node") or cfg["node_bin"]))
    ok.append("the vault opens from a launchd job")
    cenv = clean_env(cfg)
    # The Claude route: which login, and nothing that would put a run on the other one.
    r = route.read_route()
    print("  %s" % route.describe(r, cfg.get("security_bin"), cenv))
    have = read_json(os.path.join(home, "claude-settings.json"))
    for code, why, nxt in route.problems(r, have, cfg.get("security_bin"), env=cenv, check_settings=have is not None):
        raise Stop(EXIT_LOGIN if code == "no-key" else EXIT_CONFIG, "FAILED: %s." % why,
                   nxt if code != "settings" else "python3 remote_port.py prepare-schedule --home %s, then check again" % shlex.quote(home))
    if not r["api_key"]:
        rc, out, _ = run_quiet([cfg["claude_bin"], "auth", "status", "--json"], cenv, 30)
        if rc != 0 or not (parse(out) or {}).get("loggedIn"):
            raise Stop(EXIT_LOGIN, "FAILED: this computer's Claude login is not working.", "run `claude`, then /login.")
        ok.append("Claude route: the subscription login (switch off)")
    else:
        ok.append("Claude route: the company's API key (switch on); its Keychain item is there, its value was not read")
    warn = cage_and_answer(cfg, home, cenv)
    ok.append("Claude answers, inside the cage (%s)" % warn if warn else "Claude answers, inside the cage")
    prof = ["--profile", cfg["owner_lark_profile"]] if cfg.get("owner_lark_profile") else []
    rc, out, _ = run_quiet([cfg["lark_bin"], "auth", "status", "--json", "--verify"] + prof, cenv, 60)
    user = ((parse(out) or {}).get("identities") or {}).get("user") or {}
    if rc != 0 or not user or user.get("available") is False or re.search("expired|invalid|revoked", str(user.get("tokenStatus", "")), re.I):
        raise Stop(EXIT_LOGIN, "FAILED: your own lark-cli login is not working.",
                   lark_api.relogin_next(schema, "remote_port", cfg.get("owner_lark_profile") or "<your profile>"))
    ok.append("your Lark login works")
    # A pressed send reads back as him: his login reads check's own test
    # message, the same +messages-mget the read-back runs.
    rc, out, err = run_quiet([cfg["lark_bin"], "im", "+messages-mget", "--message-ids", mid, "--no-reactions", "--as", "user"] + prof, cenv, 60)
    if rc != 0 or mid not in out:
        said = error_report(out + "\n" + err)
        if NO_PERMISSION.search(out + "\n" + err):
            raise Stop(EXIT_LOGIN, "FAILED: your Lark login cannot read a message back (%s)." % lark_said(said or {}, secret, tok),
                       "in the developer console (open.larksuite.com/app), your own lark-cli app > Permissions & Scopes, turn on %s. "
                       "%s Then %s"
                       % (", ".join(READ_SCOPES), lark_api.publish_rule(schema), lark_api.relogin_next(schema, "remote_port", cfg.get("owner_lark_profile") or "<your profile>",
                                                                        READ_SCOPES)))
        raise Stop(EXIT_LARK, "FAILED: your Lark login could not read the test message back (exit %s%s)."
                   % (rc, ", " + lark_said(said, secret, tok) if said else ""),
                   "lark-cli auth status --profile %s" % (cfg.get("owner_lark_profile") or "<your profile>"))
    ok.append("your Lark login can read a message back")
    rev = marker_rev(cfg["vault"])
    if rev < MARKER_REV:
        raise Stop(EXIT_CONFIG, "FAILED: the vault's CLAUDE.md has no three-kinds rule (rev %d)." % rev,
                   "run my-second-brain's SKILL step 13, then check again.")
    ok.append("the three-kinds rule is in CLAUDE.md (rev %d)" % rev)
    if cfg.get("registry"):
        registry_row(cfg, schema)
        ok.append("the Machine Registry row matches")
    if not os.path.exists(os.path.join(home, "claude-settings.json")) or not os.path.exists(os.path.join(home, "code", "gate-hook.mjs")):
        raise Stop(EXIT_CONFIG, "FAILED: the gate is not installed in %s." % home, "python3 remote_port.py prepare-schedule --home %s" % shlex.quote(home))
    have = read_json(os.path.join(home, "claude-settings.json")) or {}
    if not (have.get("sandbox") or {}).get("enabled"):
        raise Stop(EXIT_BREACH, "FAILED: the gate's Claude settings have no sandbox, so a Bash command could reach any host and write anywhere.",
                   "run prepare-schedule again.")
    if have != settings_for(cfg):
        raise Stop(EXIT_BREACH, "FAILED: the gate's Claude settings are not what this install writes now (changed by hand, "
                   "or a reading list, private folder, skill or memory folder changed since).", "run prepare-schedule again.")
    if not hook_probe(cfg):
        raise Stop(EXIT_BREACH, "FAILED: the gate did not hold, pass and refuse as it must.", "run prepare-schedule again; "
                   "if it repeats, reinstall breakthrough-company-os.")
    ok.append("the gate holds an rm, passes an ls, refuses a settings write; holds an address nobody gave, refuses ~/.zshenv and ~/.ssh")
    sandbox_probe(cfg, home, clean_env(cfg))
    ok.append("the sandbox holds: lark-cli reaches Lark from inside it; example.com and a write outside the vault are refused")
    write_json(os.path.join(home, "state", "check-passed.json"), {"at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    for line in ok:
        print("  ok: %s" % line)
    return EXIT_OK, "CHECKED: %s is ready." % cfg["name"], None


# [status, remove]

def verb_status(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    st = read_json(os.path.join(home, "state", "status.json")) or {}
    hb = read_json(os.path.join(home, "state", "heartbeat.json")) or {}
    if not st:
        # On the company computer it is started with bcos-fixed resume, by the kit's name
        nxt = machine_status.start_words(cfg.get("security_bin"), home, "remote-port") if machine_status else "run prepare-schedule's lines."
        return EXIT_CONFIG, "NOT STARTED: the daemon has written no status yet.", nxt
    print("State: %s since %s" % (st.get("state"), st.get("since")))
    if hb:
        print("Heartbeat: %s, waiting %s" % (hb.get("at"), hb.get("waiting")))
    if st.get("state") in ("parked", "paused"):
        return int(st.get("exit_code") or EXIT_CONFIG), "FAILED: %s." % st.get("reason"), st.get("next")
    if hb:
        try:
            age = time.time() - datetime.datetime.fromisoformat(hb["at"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            age = 0
        if age > 180:
            print("The heartbeat is %d minutes old: the daemon is not running, or %s is asleep." % (age // 60, cfg["machine"]))
    return EXIT_OK, "OK", None


def daemon_alive(home, stale=180):
    """The daemon writes its heartbeat every 30 seconds; an absent or old one means it is stopped."""
    hb = read_json(os.path.join(home, "state", "heartbeat.json")) or {}
    try:
        age = time.time() - datetime.datetime.fromisoformat(hb["at"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return False
    return age < stale


def verb_remove(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    a_main = "~/Library/LaunchAgents/%s.plist" % label_of(cfg)
    print("To stop %s (the owner runs these):" % cfg["name"])
    print("  launchctl bootout gui/$(id -u)/%s" % label_of(cfg))
    print("  mv %s %s   (moved out, so a reboot does not start it again)" % (a_main, shlex.quote(home)))
    print("Then, in Lark: the Admin Console, then the developer console: disable the app '%s'." % cfg["name"])
    print("Left on purpose: the Keychain item %s / %s and the folder %s. Delete them yourself if you want:"
          % (cfg["keychain_service"], cfg["keychain_account"], home))
    print("  Keychain Access app: search %s; Finder: move the folder to the Trash." % cfg["keychain_account"])
    # lark-cli's working folder holds only its event bus (a socket and a log), never a key, so remove
    # clears it itself, but only once the daemon has stopped: under a running daemon it is the live bus.
    ld = cfg.get("lark_config_dir")
    if ld and os.path.isdir(ld):
        if not os.path.exists(os.path.join(ld, LARK_DIR_MARK)):
            print("lark-cli's folder %s was not made by configure, so it is left alone." % ld)
        elif daemon_alive(home):
            print("lark-cli's folder %s is still in use: stop the Remote Port first, then run remove again to clear it." % ld)
            return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", \
                "stop it with the lines above, then run remove again."
        else:
            shutil.rmtree(ld, ignore_errors=True)
            print("Cleared lark-cli's working folder %s (its event bus only; no key was in it)." % ld)
            return EXIT_OK, "REMOVAL LINES PRINTED: lark-cli's working folder cleared, nothing else changed.", \
                "the Chief runs registry.py remove-machine --name \"%s\" (it dates the row and changes nothing else)." % cfg["name"]
    return EXIT_OK, "REMOVAL LINES PRINTED: nothing was changed.", \
        "the Chief runs registry.py remove-machine --name \"%s\" (it dates the row and changes nothing else)." % cfg["name"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="The owner's Remote Port: install, pair, check, remove.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--name", required=True)
    p.add_argument("--vault", required=True)
    p.add_argument("--app-id", required=True)
    p.add_argument("--machine", required=True)
    p.add_argument("--owner-lark-profile", required=True)
    p.add_argument("--registry-state")
    p.add_argument("--lang", choices=["zh", "en"], default="zh")
    p.add_argument("--reading-list", help="hosts whose pages open without a card, comma separated (default: none)")
    p.add_argument("--private-folder", action="append", help="a folder never needed from the phone; the file tools never open it (repeatable)")
    p.add_argument("--node-bin")
    p.add_argument("--lark-bin")
    p.add_argument("--claude-bin")
    p.add_argument("--log-dir", help=argparse.SUPPRESS)
    p.add_argument("--lark-config-dir", help="lark-cli's working folder (default %s/<8 hex>); kept short for its event socket" % LARK_DIR_ROOT)
    p.add_argument("--security-bin", help=argparse.SUPPRESS)
    p.add_argument("--pmset-bin", help=argparse.SUPPRESS)
    p.add_argument("--token-url", help=argparse.SUPPRESS)
    p.add_argument("--schema-path", help=argparse.SUPPRESS)
    p.add_argument("--test-env", help=argparse.SUPPRESS)
    p.add_argument("--timing", help=argparse.SUPPRESS)
    q = sub.add_parser("pair")
    q.add_argument("--home", required=True)
    q.add_argument("--timeout", type=int, default=600)
    q.add_argument("--code", help=argparse.SUPPRESS)
    for verb in ("check", "status", "prepare-schedule", "remove"):
        sub.add_parser(verb).add_argument("--home", required=True)
    if mc():
        mc().add_verbs(sub)
    args = ap.parse_args(argv)
    if args.verb in ("code-status", "apply-code"):
        return mc().run_verb(args, HERE, os.path.abspath(os.path.expanduser(args.home)), "remote_port.py", machine, Stop)
    try:
        fn = {"configure": verb_configure, "pair": verb_pair, "prepare-schedule": verb_prepare, "check": verb_check,
              "status": verb_status, "remove": verb_remove}[args.verb]
        code, line, nxt = fn(args)
    except Stop as stop:
        code, line, nxt = stop.code, stop.line, stop.nxt
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    if mc() and getattr(args, "home", None):
        mc().tail(args, HERE, os.path.abspath(os.path.expanduser(args.home)), code_plan, ("check", "pair", "remove"))
    return code


if __name__ == "__main__":
    sys.exit(main())
