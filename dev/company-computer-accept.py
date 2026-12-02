#!/usr/bin/env python3
"""
company-computer-accept.py - offline acceptance for the company computer (HCOS build step 17).

Nothing here runs on a real company computer and nothing touches this Mac's system: every system
path is inside a throwaway folder and every system command is a stand-in (dev/fixtures/
company-computer/fake-sys.py), Claude Code is a stand-in (fake-claude.py), Lark is the Pipe's fake
lark-cli with a local token server. The master runs the real thing in the VM (round C) with the
kit's own fixed/accept.

WHAT IT CHECKS
    Part A, the files (static): every program compiles; the fixed scripts start isolated
      (python3 -I) and never take a path from the environment; company_computer.py runs no command
      (it only writes files); no prose uses an em dash or a double hyphen; no line an AI reads is
      2000 characters or longer; the two references say what the rulings say (Q4, Q8, Q9, S7).
    Part K, the kit: init's refusals; add-machine for a Pipe, a Lark-chat Watcher and the backup as
      LaunchDaemons under the bot user; a WhatsApp Watcher, a machine outside the bot user's home, a
      machine reading the login Keychain, a backup on a person's login, and a machine with no
      prepared schedule are refused; write-install's sudoers line, plists and install.sh.
    Part M, the Support bot and the Auditor (build step 21): each becomes a LaunchDaemon under the bot
      user (the Support bot kept alive, the Auditor a calendar job told to run its first pass after
      install); one reading the login Keychain, an Auditor without claude-bot, no config and no
      prepared schedule are refused; install.sh names both keys and starts both; bcos-fixed asks both.
    Part I, install.sh in a throwaway root with stand-ins: the three accounts, the folders and
      modes, the sudoers line checked before it is moved in, pmset, every daemon bootstrapped; it
      can run twice; FileVault off, auto-login on and Remote Login off each stop it before anything.
    Part F, the fixed scripts: install-key (no echo, 0600, never read back), keyfile-security,
      status, restart, pause across a restart, resume, self-check, login-probe (good and expired),
      resend-stuck, apply-update (origin only, no local edits, fast-forward, each machine prepared,
      a machine whose new plist differs from its LaunchDaemon not restarted and the admin named
      and restarted), logs, the fixed.log line, and refusal when not root.
    Part C, claude-bot: the setup-token reaches only the claude it starts; an ANTHROPIC_ key never
      does; with step 12a's switch file on it starts it with no token; a switch that does not parse
      starts nothing; keyfile-security answers 12a's presence check without printing the key.
    Part H, the heartbeat: the row created and read back, then updated in place; the two usage lines
      (weekly at 80%, extra usage once it starts; key spend on the API key route) and warning_since;
      an old reading's age in Note, no reading leaves the usage cells empty; no message text leaves the
      computer; missing columns named; Lark refused still writes the local beat; two rows for one computer.
    Part X, fixed/accept: every automatic result holds in a good install; a leak (a key readable by
      the maintenance account, code it can write) is caught; before and after a
      restart; marks by a person; the list is not accepted until every line holds.
    Part R, round 7 (the gaps found before round C): the setup file names the Heartbeat and Backup
      shares and the backup's whole configure line (R28, R30); after a restart a loaded calendar job
      counts as started, never kickstarted (R26); add-machine and write-install read a 0700 home as
      the bot user, refuse what they cannot read, and list every key (R27); the daemons' PATH
      carries node's folder and self-check proves claude and lark-cli start (R29); NOTHING TO BACK UP
      does not pass backup-reads-back (R30); write-install refuses fixed scripts from a copy the bot
      user can change, and install.sh leaves nothing in fixed/ that another account can change (R32).
    Part 8, round 8 (what round C found, Q17 and the Q8 re-ruling, R39 to R46): no usage user or reader,
      an old install migrated; usage from the bots' own rate_limit_event (the real sample); a cut
      setup-token and an echoing read refused; a refused token named; install.sh leaves an unchanged
      machine alone and never leaves one down; the setup file; the round C nits; the scope lists from
      the synced schema.

    $ python3 dev/company-computer-accept.py

EXIT
    0 every check passed · 1 a check failed (each FAIL line says which)
"""
import copy
import http.server
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "breakthrough-company-os"
CC = SKILL / "scripts" / "company-computer"
FIXED = CC / "fixed"
KITPY = CC / "company_computer.py"
PIPE = SKILL / "scripts" / "pipe" / "pipe.py"
FIX = REPO / "dev" / "fixtures" / "company-computer"
FAKE_SYS = FIX / "fake-sys.py"
FAKE_CLAUDE = FIX / "fake-claude.py"
FAKE_LARK = REPO / "dev" / "fixtures" / "pipe" / "fake-lark-cli.py"
REFS = [SKILL / "references" / "set-up-the-company-computer.md", SKILL / "references" / "move-a-machine.md"]
SYS_NAMES = ("id", "dscl", "sysadminctl", "fdesetup", "pmset", "launchctl", "visudo", "chown", "systemsetup",
             "defaults", "dseditgroup", "sysctl", "stat", "git", "sudo", "cat", "ls", "touch", "env", "cmp", "sleep", "run-as")
BOT, MAINT = "_bcosbot", "maintenance"
OLD_USAGE = "_bcosusage"  # round 8 (R39): only an install from before this round has it
SECRET = "fake-secret"
# A whole setup-token's shape (round 8, R41): the prefix and 108 characters. A stand-in, never a token.
SETUP_TOKEN = ("sk-ant-oat01-TEST-not-a-token-" + "x" * 108)[:108]
REVOKED_TOKEN = ("sk-ant-oat01-TEST-revoked-" + "y" * 108)[:108]
RATE_SAMPLE = REPO / "dev" / "fixtures" / "company-computer" / "rate-limit-event-sample.jsonl"

passes, failures = [], []


def ok(name, detail=""):
    passes.append((name, detail))


def fail(name, detail):
    failures.append((name, detail))


def check(name, cond, detail_ok, detail_fail):
    (ok if cond else fail)(name, detail_ok if cond else detail_fail)


class TokenServer:
    def __init__(self):
        self.count = 0
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                outer.count += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                ans = {"code": 0, "tenant_access_token": "t-fake-%d" % outer.count, "expire": 7200} \
                    if body.get("app_secret") == SECRET else {"code": 10014, "msg": "app secret invalid"}
                data = json.dumps(ans).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/token" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


# [the throwaway world]

class World:
    """A throwaway root, stand-in commands, two git clones with their own origins, a stand-in
    Claude Code, a Lark fake with an Operations Base, and a kit built for it."""

    def __init__(self, server, **sys_knobs):
        self.tmp = Path(tempfile.mkdtemp(prefix="cc-accept-"))
        self.root = self.tmp / "root"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for n in SYS_NAMES:
            os.symlink(FAKE_SYS, self.bin / n)
        self.sys_state = self.tmp / "sys.json"
        self.calls = self.tmp / "sys-calls.jsonl"
        self.kit = self.tmp / "kit"
        self.server = server
        self.bot_home = self.root / "Users" / BOT
        self.base = self.root / "Library" / "BreakthroughCompanyOS"
        self.fixed = self.base / "fixed"
        self.keys = self.bot_home / "keys"
        self.cos = self.bot_home / "code" / "breakthrough-company-os"
        self.msb = self.bot_home / "code" / "my-second-brain"
        self.claude_dir = self.tmp / "claude"
        self.claude_dir.mkdir()
        shutil.copy2(FAKE_CLAUDE, self.claude_dir / "claude")
        os.chmod(self.claude_dir / "claude", 0o755)
        self.claude_log = self.tmp / "claude-log.jsonl"
        self.set_claude(rate_limit_event=None)
        self.lark = self.tmp / "fake-lark-cli.py"  # outside ~/Documents, where a schedule may run it
        shutil.copy2(FAKE_LARK, self.lark)
        self.lark_state = self.tmp / "lark.json"
        self.lark_calls = self.tmp / "lark-calls.jsonl"
        self.env = dict(os.environ, FAKE_SYS_STATE=str(self.sys_state), FAKE_SYS_CALLS=str(self.calls),
                        FAKE_BOT_USER=BOT, FAKE_LARK_STATE=str(self.lark_state), FAKE_LARK_CALLS=str(self.lark_calls), FAKE_LARK_BODIES=str(self.lark_calls) + ".bodies")
        for k in [k for k in self.env if k.startswith("ANTHROPIC_")]:
            self.env.pop(k)
        knobs = {"denied_read": [str(self.keys), str(self.bot_home / "machines")],
                 "denied_write": [str(self.cos), str(self.msb), str(self.fixed)],
                 "sudo_allowed": [str(self.fixed / "bcos-fixed")], "maintenance": MAINT, "boot": 1000}
        knobs.update(sys_knobs)
        self.sys_state.write_text(json.dumps(knobs))
        self.seed_lark()
        self.make_repos()

    def set_claude(self, **k):
        cur = json.loads((self.claude_dir / "fake-claude.json").read_text()) if (self.claude_dir / "fake-claude.json").exists() else \
            {"good_token": SETUP_TOKEN, "log": str(self.claude_log)}
        cur.update(k)
        (self.claude_dir / "fake-claude.json").write_text(json.dumps(cur))

    def sys(self):
        return json.loads(self.sys_state.read_text())

    def set_sys(self, **k):
        s = self.sys()
        s.update(k)
        self.sys_state.write_text(json.dumps(s))

    def sys_calls(self, cmd=None):
        if not self.calls.exists():
            return []
        rows = [json.loads(x) for x in self.calls.read_text().splitlines()]
        return [r for r in rows if cmd is None or r["cmd"] == cmd]

    def seed_lark(self):
        # Machine Health exactly as step 11's schema builds it (operations_tables.health).
        spec = json.loads((SKILL / "scripts" / "pipe" / "registry-schema.json").read_text())["operations_tables"]["health"]["fields"]
        fields = [dict({"id": "f%d" % (i + 1), "name": f["lark"]["name"], "type": f["lark"]["type"]},
                       **({"options": f["lark"]["options"]} if f["lark"].get("options") else {})) for i, f in enumerate(spec)]
        self.lark_state.write_text(json.dumps({"seq": 0, "bases": {"basOPS": {"name": "ZZ Operations", "time_zone": "Asia/Kuala_Lumpur",
                                                                               "tables": {"tblHEALTH": {"name": "Machine Health", "fields": fields, "records": {}}}}}}))

    def health_rows(self):
        return json.loads(self.lark_state.read_text())["bases"]["basOPS"]["tables"]["tblHEALTH"]["records"]

    def make_repos(self):
        for src, dest, name in ((SKILL, self.cos, "breakthrough-company-os"), (None, self.msb, "my-second-brain")):
            origin = self.tmp / ("%s.git" % name)
            work = self.tmp / ("%s-src" % name)
            work.mkdir()
            if src:
                shutil.copytree(src, work / "breakthrough-company-os")
            else:
                (work / "my-second-brain" / "scripts" / "backup").mkdir(parents=True)
                (work / "my-second-brain" / "scripts" / "backup" / "backup.py").write_text("print('stand-in')\n")
            git(["init", "-q", "-b", "main", str(work)])
            git(["-C", str(work), "add", "-A"])
            git(["-C", str(work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v1"])
            git(["clone", "-q", "--bare", str(work), str(origin)])
            dest.parent.mkdir(parents=True, exist_ok=True)
            git(["clone", "-q", str(origin), str(dest)])
            setattr(self, "%s_origin" % name.split("-")[0], origin)
            setattr(self, "%s_work" % name.split("-")[0], work)

    def kitpy(self, *args):
        return run([sys.executable, str(KITPY)] + list(args), self.env)

    def init(self, *extra):
        return self.kitpy("init", "--kit", str(self.kit), "--computer", "ZZ Office Mac", "--root", str(self.root),
                          "--bin-dir", str(self.bin), "--cos-checkout", str(self.cos), "--msb-checkout", str(self.msb),
                          "--cos-url", str(self.breakthrough_origin), "--msb-url", str(self.my_origin),
                          "--claude-bin", str(self.claude_dir / "claude"), "--node-bin", sys.executable,
                          "--lark-bin", str(self.lark), "--python", sys.executable,
                          *(() if "--lark-plan" in extra else ("--lark-plan", "paid")), *extra)  # round 8b (B10): required

    def layout(self, installed=True):
        return json.loads(((self.base if installed else self.kit) / "machine.json").read_text())

    def fixed_cmd(self, verb, *args, stdin=None, env=None):
        return run([str(self.fixed / "bcos-fixed"), verb] + list(args), env or self.env, stdin=stdin)


def git(args):
    subprocess.run(["/usr/bin/git"] + args, check=True, capture_output=True)


def run(argv, env, stdin=None, cwd=None, timeout=120):
    p = subprocess.run(argv, capture_output=True, text=True, env=env, input=stdin, timeout=timeout, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


def registry_state(w):
    p = w.tmp / "registry-state.json"
    p.write_text(json.dumps({"complete": True, "registry_base": {"token": "basREG"}, "data_hub_base": {"token": "basHUB"},
                             "tables": {"info": "tblINFO", "table": "tblTABLE", "machine": "tblMACHINE"}}))
    return p


def add_pipe(w, name="ZZ Test Shop pipe"):
    home = w.bot_home / "machines" / "zz-shop"
    code, out = run([sys.executable, str(PIPE), "configure", "--home", str(home), "--name", name,
                     "--registry-state", str(registry_state(w)), "--table-id", "tblMIRROR", "--route", "api",
                     "--app-id", "cli_test", "--source-ref", "Ref", "--column", "Ref=Source Ref",
                     "--source-base", "basSRC", "--source-table", "tblSRC", "--source-app-id", "cli_src",
                     "--lark-cmd", sys.executable, str(w.lark), "--log-dir", str(w.bot_home / "logs"),
                     "--security-bin", str(w.fixed / "keyfile-security"), "--token-url", w.server.url], w.env)
    if code != 0:
        raise RuntimeError("pipe configure: %s" % out)
    code, out = run([sys.executable, str(PIPE), "prepare-schedule", "--home", str(home), "--python", sys.executable], w.env)
    if code != 0:
        raise RuntimeError("pipe prepare: %s" % out)
    return home


def add_watcher_files(w, routes=("lark",), claude_bin=None, security_bin=None, home=None):
    home = home or (w.bot_home / "machines" / "watcher")
    home.mkdir(parents=True, exist_ok=True)
    cfg = {"keychain_service": "breakthrough-company-os", "keychain_account": "watcher-zz-office-mac",
           "claude_bin": claude_bin or str(w.fixed / "claude-bot"), "security_bin": security_bin or str(w.fixed / "keyfile-security"),
           "log_dir": str(w.bot_home / "logs"), "log_file": str(w.bot_home / "logs" / "watcher.log"),
           "watchers": [{"name": "ZZ %s watcher" % r, "route": r} for r in routes]}
    (home / "config.json").write_text(json.dumps(cfg))
    # round 8b (B1): the restart line runs the machine's own status (its machine entry's code/watcher.py); here
    # that runs the repo's real watcher.py, which reads this home's state files
    (home / "code").mkdir(exist_ok=True)
    (home / "code" / "watcher.py").write_text("import runpy, sys\nsys.argv[0] = %r\nrunpy.run_path(%r, run_name='__main__')\n"
                                             % (str(SKILL / "scripts" / "watcher" / "watcher.py"), str(SKILL / "scripts" / "watcher" / "watcher.py")))
    with open(home / "com.breakthrough-company-os.watcher.plist", "wb") as fh:
        plistlib.dump({"Label": "com.breakthrough-company-os.watcher", "KeepAlive": True, "RunAtLoad": True,
                       "ProgramArguments": [sys.executable, str(home / "code" / "watcher.mjs"), "--home", str(home)],
                       "EnvironmentVariables": {"PATH": "/usr/bin:/bin"}}, fh)
    return home


def add_backup_files(w, identity="app"):
    home = w.bot_home / "backup-schedule"
    (home / "backup").mkdir(parents=True, exist_ok=True)
    (home / "backup-config.json").write_text(json.dumps({"identity": identity, "app_id": "cli_BACKUP",
                                                         "keychain_service": "breakthrough-company-os",
                                                         "keychain_account": "backup-zz", "security_bin": str(w.fixed / "keyfile-security")}))
    # verify prints what the real one prints on a good copy (READ BACK: ...), or the text of verify.out beside it
    (home / "backup" / "backup.py").write_text(
        "import os, sys\nverb = sys.argv[1]\nalt = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify.out')\n"
        "if verb == 'verify' and os.path.exists(alt):\n    print(open(alt).read().strip())\n    sys.exit(0)\n"
        "bad = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'status.out')\n"
        "if verb == 'status' and os.path.exists(bad):\n    print(open(bad).read().strip())\n    sys.exit(1)\n"
        "print({'status': 'Last good backup: 2026-11-19', 'verify': 'READ BACK: backup 2026-11-19-0630, 3 table(s), 41 row(s), "
        "0 attachment file(s), in /local and /offsite; every file matches its manifest.'}.get(verb, 'OK'))\n")
    with open(home / "com.my-second-brain.backup.plist", "wb") as fh:
        plistlib.dump({"Label": "com.my-second-brain.backup", "StartInterval": 3600, "RunAtLoad": True,
                       "ProgramArguments": [sys.executable, str(home / "backup" / "backup.py"), "run", "--config",
                                            str(home / "backup-config.json"), "--scheduled", "--if-due", "20"]}, fh)
    return home


def built_world(server, **knobs):
    """A kit with a Pipe, a Lark-chat Watcher and the backup, installed into its throwaway root."""
    w = World(server, **knobs)
    w.init()
    w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
            "--token-url", server.url)
    w.pipe_home = add_pipe(w)
    w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "pipe", "--name", "ZZ Test Shop pipe", "--home", str(w.pipe_home))
    w.watcher_home = add_watcher_files(w)
    w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "ZZ lark watcher", "--home", str(w.watcher_home))
    w.backup_home = add_backup_files(w)
    w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "backup", "--name", "Backup", "--home", str(w.backup_home),
            "--state", str(registry_state(w)))
    code, out = w.kitpy("write-install", "--kit", str(w.kit))
    if code != 0:
        raise RuntimeError("write-install: %s" % out)
    code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
    if code != 0:
        raise RuntimeError("install.sh: %s" % out)
    w.install_out = out
    (w.root / "etc" / "sudoers").write_text("# the throwaway root's stand-in for /etc/sudoers\n")
    return w


# [part A: the files]

def prose_files():
    files = [CC / "README.md"] + REFS
    return [f for f in files if f.exists()]


def part_a():
    progs = [KITPY] + [FIXED / f for f in ("bcos-fixed", "bcos_common.py", "keyfile-security", "claude-bot", "heartbeat",
                                           "accept")]
    bad = []
    for p in progs:
        try:
            compile(p.read_text(), str(p), "exec")
        except SyntaxError as exc:
            bad.append("%s: %s" % (p.name, exc))
    check("A1 every program compiles", not bad, "%d files" % len(progs), "; ".join(bad))
    shebang = [p.name for p in progs if p.name not in ("bcos_common.py", "company_computer.py") and
               not p.read_text().startswith("#!/usr/bin/python3 -I\n")]
    check("A2 every fixed program starts isolated (#!/usr/bin/python3 -I)", not shebang, "all", str(shebang))
    env_paths = []
    for p in progs[1:]:
        t = p.read_text()
        if re.search(r"os\.environ(\.get)?\(?\[?[\"'](BCOS|MACHINE|LAYOUT)", t):
            env_paths.append(p.name)
    check("A3 no fixed program takes its layout or a path from the environment", not env_paths, "none", str(env_paths))
    kt = KITPY.read_text()
    # Round 7, R27: one command and only one, the bot user's read of a machine's own files (bot_read).
    reader = kt.split("def bot_read(", 1)[-1].split("\ndef ", 1)[0]
    # Pre-release: two more, each in its own function: `pmset -g batt` (a read: a laptop is refused) and the backup
    # config's log_dirs written as the bot user (its 0700 home); nothing else.
    battery = kt.split("def internal_battery(", 1)[-1].split("\ndef ", 1)[0]
    logdirs = kt.split("def fill_log_dirs(", 1)[-1].split("\ndef ", 1)[0]
    check("A4 company_computer.py runs three commands only: `cat` as the bot user to read a machine's files (R27), `pmset -g batt`, "
          "and the backup config's log_dirs written as the bot user",
          "subprocess" not in kt and "os.system" not in kt and kt.count("C.run(") == 3 and "C.run(" in reader
          and 'lay["bins"]["cat"]' in reader and "open(" not in kt.split("def read_cfg(", 1)[-1].split("\ndef ", 1)[0]
          and 'C.run([pmset, "-g", "batt"])' in battery and 'C.run(pre + [lay["python"], "-c", LOG_DIRS_WRITE' in logdirs,
          "three, each where it belongs", "it runs other commands, or reads a machine's config itself")
    dashes = []
    for f in prose_files() + progs:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if "—" in line or re.search(r"\s--\s", line):
                dashes.append("%s:%d" % (f.name, i))
    check("A5 no em dash, no spaced double hyphen in the prose and the programs' words", not dashes, "none", ", ".join(dashes[:8]))
    long_lines = []
    for f in prose_files() + progs:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if len(line) >= 2000:
                long_lines.append("%s:%d" % (f.name, i))
    check("A6 no line of 2000 characters or more", not long_lines, "none", str(long_lines))
    missing = [f.name for f in REFS + [CC / "README.md"] if not f.exists()]
    check("A7 the references and the folder README exist", not missing, "3 files", str(missing))
    if missing:
        return
    setup, move = (f.read_text() for f in REFS)
    musts = {"FileVault": "FileVault" in setup, "auto-login off": re.search(r"(?i)automatic login|auto-login", setup) is not None,
             "Remote Login": "Remote Login" in setup, "SSH unlock with the maintenance password": re.search(r"(?i)maintenance (account'?s? )?password", setup) is not None,
             "no power-cut test": re.search(r"(?i)no power.cut test|power cut is not tested|not a power cut", setup) is not None,
             "Tailscale at the locked stage not promised (round C: it does not reach)": re.search(r"(?i)nothing reaches the computer over Tailscale before the unlock", setup) is not None,
             "usage from rate_limit_event, 80%": "80%" in setup and "rate_limit_event" in setup,
             "rate_limit_event on a setup-token login owed": re.search(r"(?i)setup-token", setup) is not None and re.search(r"(?i)not (yet )?(tested|known|proven)|untested|owed", setup) is not None}
    check("A8 set-up-the-company-computer.md says what Q4, Q8 and S7 say", all(musts.values()),
          "all %d points" % len(musts), str([k for k, v in musts.items() if not v]))
    m = {"WhatsApp stays": re.search(r"(?i)whatsapp", move) is not None and re.search(r"(?i)stays?|does not move|not move", move) is not None,
         "why: logged-in screen vs FileVault": re.search(r"(?i)logged.in", move) is not None and "FileVault" in move,
         "Pipes and Lark-chat and Intake Watchers move": re.search(r"(?i)intake", move) is not None and re.search(r"(?i)pipe", move) is not None}
    check("A9 move-a-machine.md says the WhatsApp Watcher stays and why (Q9)", all(m.values()), "all", str([k for k, v in m.items() if not v]))


# [part K: the kit]

def part_k(server):
    w = World(server)
    try:
        code, out = run([sys.executable, str(KITPY), "init", "--kit", str(w.kit), "--computer", "X", "--root", str(w.root),
                         "--cos-checkout", "/x", "--msb-checkout", "/y", "--claude-bin", "c", "--node-bin", "n", "--lark-bin", "l",
                         "--lark-plan", "paid"], w.env)
        c1 = code == 2 and "Next:" in out and not (w.kit / "machine.json").exists()
        code, out = run([sys.executable, str(KITPY), "init", "--kit", str(w.kit), "--computer", "X", "--root", "/",
                         "--bin-dir", str(w.bin), "--cos-checkout", "/x", "--msb-checkout", "/y", "--claude-bin", "c",
                         "--node-bin", "n", "--lark-bin", "l", "--lark-plan", "paid"], w.env)
        c2 = code == 2 and not (w.kit / "machine.json").exists()
        code, out = w.init("--maintenance-user", BOT)
        c3 = code == 2 and not (w.kit / "machine.json").exists()
        check("K1 init refuses a throwaway root without stand-ins, '/' as the root, and one account for two jobs",
              c1 and c2 and c3, "three refusals", "root-without-bins %s, slash %s, same account %s" % (c1, c2, c3))
        code, out = w.init()
        lay = w.layout(installed=False)
        real = [v for k, v in lay["bins"].items() if k != "run_as" and not str(v).startswith(str(w.bin))]
        outside = [v for v in lay["paths"].values() if not v.startswith(str(w.root))]
        check("K2 a test kit points at nothing outside its throwaway root and stand-ins", code == 0 and lay["test_mode"]
              and not real and not outside, "test_mode, %d paths, %d commands" % (len(lay["paths"]), len(lay["bins"])),
              "real commands %s, paths %s" % (real, outside))
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        check("K3 write-install refuses a kit with no heartbeat app", code == 2 and "set-heartbeat" in out, "exit 2", out[-200:])
        code, out = w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "sk-ant-TEST", "--base", "basOPS", "--table", "tblHEALTH")
        code2, out2 = w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                              "--token-url", server.url)
        hb = w.layout(installed=False)["heartbeat"]
        check("K4 set-heartbeat takes an App ID only and names the key item computer-<slug>",
              code == 2 and code2 == 0 and hb["keychain_account"] == "computer-zz-office-mac" and "install-key" in out2,
              hb.get("keychain_account"), "%s / %s" % (out[-120:], out2[-200:]))
        pipe_home = add_pipe(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "pipe", "--name", "ZZ Test Shop pipe", "--home", str(pipe_home))
        lay = w.layout(installed=False)
        pl = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.pipe.zz-test-shop-pipe.plist").read_bytes()) \
            if code == 0 else {}
        check("K5 a Pipe becomes a LaunchDaemon under the bot user, its own schedule kept",
              code == 0 and pl.get("UserName") == BOT and pl.get("StartInterval") == 3600 and pl["EnvironmentVariables"]["HOME"] == str(w.bot_home)
              and lay["machines"][0]["status"][-1] == str(pipe_home), "UserName %s" % pl.get("UserName"), out[-300:])
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "pipe", "--name", "ZZ Test Shop pipe", "--home", str(pipe_home))
        check("K6 the same name twice is refused", code == 2, "exit 2", out[-200:])
        wa = add_watcher_files(w, routes=("lark", "whatsapp"), home=w.bot_home / "machines" / "wa")
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "WA", "--home", str(wa))
        check("K7 a WhatsApp Watcher is refused, with the reason (Q9)", code == 2 and "stays on the Mac" in out and "logged-in" in out,
              "exit 2, Q9", out[-300:])
        kc = add_watcher_files(w, home=w.bot_home / "machines" / "kc", security_bin="/usr/bin/security")
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "KC", "--home", str(kc))
        cl = add_watcher_files(w, home=w.bot_home / "machines" / "cl", claude_bin="/usr/local/bin/claude")
        code2, out2 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "CL", "--home", str(cl))
        check("K8 a machine reading the login Keychain, or starting Claude without claude-bot, is refused",
              code == 2 and "keyfile-security" in out and code2 == 2 and "claude-bot" in out2, "two refusals", out[-200:] + out2[-200:])
        out_home = add_watcher_files(w, home=w.tmp / "elsewhere")
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "OUT", "--home", str(out_home))
        check("K9 a machine outside the bot user's home is refused", code == 2 and "bot user" in out, "exit 2", out[-200:])
        good = add_watcher_files(w)
        os.unlink(good / "com.breakthrough-company-os.watcher.plist")
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "ZZ lark watcher", "--home", str(good))
        check("K10 a machine with no prepared schedule is refused", code == 2 and "prepare-schedule" in out, "exit 2", out[-200:])
        good = add_watcher_files(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "ZZ lark watcher", "--home", str(good))
        check("K11 a Lark-chat Watcher is added", code == 0, "added", out[-200:])
        bperson = add_backup_files(w, identity=None)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "backup", "--name", "Backup", "--home", str(bperson),
                            "--state", str(registry_state(w)))
        check("K12 a backup on a person's lark-cli login is refused (E)", code == 2 and "app" in out, "exit 2", out[-200:])
        add_backup_files(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "backup", "--name", "Backup", "--home", str(bperson),
                            "--state", str(registry_state(w)))
        check("K13 a backup running as its app is added", code == 0, "added", out[-200:])
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        sud = (w.kit / "sudoers").read_text()
        rules = [x for x in sud.splitlines() if x and not x.startswith("#")]
        check("K14 the sudoers file is one line: the maintenance account, root, the fixed script, nothing else",
              code == 0 and rules == ["%s ALL=(root) NOPASSWD: %s" % (MAINT, w.fixed / "bcos-fixed")], rules and rules[0], str(rules))
        hb = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.heartbeat.plist").read_bytes())
        check("K15 the heartbeat runs as the bot user at this kit's 60 seconds; there is no usage reader (round 8, R39)",
              hb["UserName"] == BOT and hb["StartInterval"] == 60 and
              not (w.kit / "LaunchDaemons" / "com.breakthrough-company-os.usage-reader.plist").exists(), hb["UserName"], str(hb))
        sh = (w.kit / "install.sh").read_text()
        keys = [ln for ln in sh.splitlines() if "/" in ln and "computer-zz-office-mac" in ln]
        check("K16 install.sh lists every key to install, and no line of it holds a secret",
              keys and "claude / setup-token" in sh and "pipe-zz-test-shop-pipe" in sh and "watcher-zz-office-mac" in sh
              and "backup-zz" in sh and SECRET not in sh, "five key items named", sh[-600:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part M: the Support bot and the Auditor (build step 21)]

def add_support_files(w, security_bin=None, plist=True):
    home = w.bot_home / "machines" / "support-bot"
    home.mkdir(parents=True, exist_ok=True)
    cfg = {"name": "Support bot", "keychain_service": "breakthrough-company-os", "keychain_account": "support-bot-support-bot",
           "security_bin": security_bin or str(w.fixed / "keyfile-security"), "log_dir": str(w.bot_home / "logs"),
           "log_file": str(w.bot_home / "logs" / "support-bot.log")}
    (home / "config.json").write_text(json.dumps(cfg))
    p = home / "com.breakthrough-company-os.support-bot.plist"
    if plist:
        with open(p, "wb") as fh:
            plistlib.dump({"Label": "com.breakthrough-company-os.support-bot", "KeepAlive": True, "RunAtLoad": True, "ThrottleInterval": 30,
                           "ProgramArguments": [sys.executable, "--disable-warning=ExperimentalWarning", str(home / "code" / "support-bot.mjs"),
                                                "--home", str(home)], "EnvironmentVariables": {"PATH": "/usr/bin:/bin", "USER": "someone"}}, fh)
    elif p.exists():
        os.unlink(p)
    return home


def add_auditor_files(w, claude_bin=None, security_bin=None):
    home = w.bot_home / "machines" / "auditor"
    home.mkdir(parents=True, exist_ok=True)
    cfg = {"name": "Auditor", "keychain_service": "breakthrough-company-os", "keychain_account": "auditor-auditor",
           "security_bin": security_bin or str(w.fixed / "keyfile-security"), "claude_bin": claude_bin or str(w.fixed / "claude-bot"),
           "model_checks": True, "log_dir": str(w.bot_home / "logs"), "log_file": str(w.bot_home / "logs" / "auditor.log"), "at": ["06:30"]}
    (home / "config.json").write_text(json.dumps(cfg))
    with open(home / "com.breakthrough-company-os.auditor.plist", "wb") as fh:
        plistlib.dump({"Label": "com.breakthrough-company-os.auditor", "RunAtLoad": False, "StartCalendarInterval": [{"Hour": 6, "Minute": 30}],
                       "ProgramArguments": [sys.executable, "--disable-warning=ExperimentalWarning", str(home / "code" / "auditor.mjs"),
                                            "--home", str(home)], "EnvironmentVariables": {"PATH": "/usr/bin:/bin"}}, fh)
    return home


def part_m(server):
    w = World(server)
    try:
        w.init()
        w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                "--token-url", server.url)
        sb = add_support_files(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "support-bot", "--name", "Support bot", "--home", str(sb))
        lay = w.layout(installed=False)
        m = lay["machines"][0] if lay["machines"] else {}
        pl = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.support-bot.plist").read_bytes()) if code == 0 else {}
        script = str(w.cos / "breakthrough-company-os" / "scripts" / "support-bot" / "support_bot.py")
        check("M1 a Support bot becomes a LaunchDaemon under the bot user, kept alive, its verbs at support_bot.py --home",
              code == 0 and pl.get("UserName") == BOT and pl.get("KeepAlive") is True and pl["EnvironmentVariables"]["USER"] == BOT
              and m.get("status") == [sys.executable, script, "status", "--home", str(sb)] and m.get("check", [])[2] == "check"
              and m.get("prepare", [])[2] == "prepare-schedule" and m.get("label") == "com.breakthrough-company-os.support-bot",
              "UserName %s" % pl.get("UserName"), out[-300:] + str(m))
        kc = add_support_files(w, security_bin="/usr/bin/security")
        code1, out1 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "support-bot", "--name", "SB2", "--home", str(kc))
        os.unlink(kc / "config.json")
        code2, out2 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "support-bot", "--name", "SB2", "--home", str(kc))
        add_support_files(w, plist=False)
        code3, out3 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "support-bot", "--name", "SB2", "--home", str(kc))
        check("M2 a Support bot reading the login Keychain, with no config, or with no prepared schedule is refused",
              code1 == 2 and "keyfile-security" in out1 and code2 == 2 and "support_bot.py configure" in out2
              and code3 == 2 and "prepare-schedule" in out3, "three refusals", out1[-200:] + out2[-200:] + out3[-200:])
        au = add_auditor_files(w, claude_bin="/usr/local/bin/claude")
        code1, out1 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "auditor", "--name", "Auditor", "--home", str(au))
        au = add_auditor_files(w, security_bin="/usr/bin/security")
        code2, out2 = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "auditor", "--name", "Auditor", "--home", str(au))
        check("M3 an Auditor starting Claude without claude-bot, or reading the login Keychain, is refused",
              code1 == 2 and "claude-bot" in out1 and code2 == 2 and "keyfile-security" in out2, "two refusals", out1[-200:] + out2[-200:])
        au = add_auditor_files(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "auditor", "--name", "Auditor", "--home", str(au))
        pl = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.auditor.plist").read_bytes()) if code == 0 else {}
        m = [x for x in w.layout(installed=False)["machines"] if x["kind"] == "auditor"]
        check("M4 an Auditor becomes a calendar LaunchDaemon under the bot user (no KeepAlive, not at load), its verbs at auditor.py",
              code == 0 and pl.get("UserName") == BOT and pl.get("StartCalendarInterval") == [{"Hour": 6, "Minute": 30}]
              and pl.get("RunAtLoad") is False and "KeepAlive" not in pl and m and m[0]["status"][1].endswith("auditor/auditor.py"),
              "calendar job", out[-300:] + str(pl))
        check("M5 adding the Auditor says to run its first pass after install (until then its status reads as stopped)",
              "bcos-fixed restart Auditor" in out, "restart Auditor", out[-300:])
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        sh = (w.kit / "install.sh").read_text()
        check("M6 install.sh lists the Support bot's and the Auditor's keys",
              code == 0 and "support-bot-support-bot" in sh and "auditor-auditor" in sh and "the Support bot app" in sh and "the Auditor app" in sh,
              "both keys", sh[-600:])
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        loaded = w.sys().get("loaded", {})
        check("M7 install.sh starts both as LaunchDaemons", code == 0 and "com.breakthrough-company-os.support-bot" in loaded
              and "com.breakthrough-company-os.auditor" in loaded, "both bootstrapped", out[-400:])
        n0 = len(w.sys_calls("run-as"))
        code, out = w.fixed_cmd("status")
        code2, out2 = w.fixed_cmd("self-check")
        ran = [c["args"] for c in w.sys_calls("run-as")[n0:]]
        check("M8 bcos-fixed status and self-check ask both, as the bot user",
              "Support bot: exit" in out and "Auditor: exit" in out and any("support_bot.py" in " ".join(a) and "check" in a for a in ran)
              and any("auditor.py" in " ".join(a) and "check" in a for a in ran)
              # every machine's own status and check, and round 7's tool lines (R29), run as the bot user
              and all(a[0] == BOT for a in ran)
              and all(a[-1] == "--version" for a in ran if os.path.basename(a[1]) == "env"),
              "status and check", out[-400:] + out2[-400:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part I: install.sh in the throwaway root]

def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


NO_AUTORESTART = ["displaysleep", "disksleep", "sleep", "womp"]


def part_i(server):
    for knob, value, words in (("filevault", "Off", "FileVault"), ("autologin", "admin", "automatic login"),
                               ("remote_login", "Off", "Remote Login")):
        w = World(server, **{knob: value})
        try:
            w.init()
            w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH")
            w.kitpy("write-install", "--kit", str(w.kit))
            code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
            check("I1 install.sh stops before anything when %s is wrong" % words,
                  code == 2 and "Next:" in out and not w.base.exists() and not w.sys().get("users"), "exit 2, nothing made",
                  "exit %s %s" % (code, out[-300:]))
        finally:
            shutil.rmtree(w.tmp, ignore_errors=True)
    w = built_world(server)
    try:
        s = w.sys()
        users = s.get("users", {})
        check("I2 the bot user is hidden, has no password and cannot log in; the maintenance account is a standard one; no usage user (R39)",
              all(users.get(u, {}).get("IsHidden") == "1" and users[u].get("Password") == "*" and users[u].get("UserShell") == "/usr/bin/false"
                  for u in (BOT,)) and users.get(MAINT, {}).get("standard") and MAINT in s.get("fv_users", []) and OLD_USAGE not in users,
              "one hidden account, maintenance can unlock FileVault", json.dumps(users)[:300])
        modes = {"keys 0700": mode(w.keys) == 0o700, "bot state 0700": mode(w.bot_home / "state") == 0o700,
                 "fixed scripts 0755": all(mode(w.fixed / f) == 0o755 for f in ("bcos-fixed", "keyfile-security", "heartbeat")),
                 "machine.json 0644": mode(w.base / "machine.json") == 0o644, "sudoers 0440": mode(w.root / "etc" / "sudoers.d" / "breakthrough-company-os") == 0o440}
        owners = {tuple(c[-2:]) for c in s.get("chowns", [])}
        own = {"keys to the bot user": ("%s:staff" % BOT, str(w.keys)) in owners,
               "fixed to root": ("root:wheel", str(w.fixed / "bcos-fixed")) in owners,
               "machine.json to root": ("root:wheel", str(w.base / "machine.json")) in owners,
               "settings to maintenance": ("%s:staff" % MAINT, str(w.base / "settings.json")) in owners}
        check("I3 folders and files carry the modes and owners S1 asks for", all(modes.values()) and all(own.values()),
              "%d modes, %d owners" % (len(modes), len(own)), "%s %s" % ([k for k, v in modes.items() if not v], [k for k, v in own.items() if not v]))
        visudo = w.sys_calls("visudo")
        check("I4 the sudoers line is checked by visudo before it is moved in", visudo and visudo[0]["args"][0] == "-cf"
              and visudo[0]["args"][1].endswith(".new"), "visudo -cf on the .new file", str(visudo))
        check("I5 pmset: start again after a power cut, never sleep", s.get("pmset", {}).get("autorestart") == "1"
              and s["pmset"].get("sleep") == "0", str(s.get("pmset")), str(s.get("pmset")))
        loaded = set(s.get("loaded", {}))
        want = {"com.breakthrough-company-os.pipe.zz-test-shop-pipe", "com.breakthrough-company-os.watcher",
                "com.breakthrough-company-os.backup", "com.breakthrough-company-os.heartbeat"}
        check("I6 every daemon is copied into LaunchDaemons and bootstrapped in the system domain", want <= loaded and
              all((w.root / "Library" / "LaunchDaemons" / ("%s.plist" % x)).exists() for x in want), "%d daemons" % len(want), str(loaded))
        before = len([c for c in w.sys_calls("dscl") if "-create" in c["args"]])
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        after = len([c for c in w.sys_calls("dscl") if "-create" in c["args"]])
        check("I7 install.sh can run again: nothing is made twice", code == 0 and before == after and
              len([c for c in w.sys_calls("sysadminctl")]) == 1, "second run made nothing", "exit %s, dscl %s->%s" % (code, before, after))
        check("I8 install.sh ends naming the keys, the login probe and the acceptance, and no /login (R39)", "install-key" in w.install_out and
              "login-probe" in w.install_out and "/login" not in w.install_out and "accept run" in w.install_out, "three next steps", w.install_out[-400:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)
    # rule N: a platform whose pmset -g cap lists no autorestart (a macOS VM) is not a stop; never sleep stays required
    try:
        w = built_world(server, pmset_cap=NO_AUTORESTART)
        vm_ok = "pmset lists no autorestart" in w.install_out and "autorestart" not in w.sys().get("pmset", {}) \
            and w.sys()["pmset"].get("sleep") == "0" and w.sys()["pmset"].get("disksleep") == "0"
        vm_why = w.install_out[-300:]
        shutil.rmtree(w.tmp, ignore_errors=True)
    except RuntimeError as exc:
        vm_ok, vm_why = False, str(exc)[-300:]
    refused = []
    for cap in (None, NO_AUTORESTART):
        w = World(server, pmset_refuse=["sleep"], **({"pmset_cap": cap} if cap else {}))
        try:
            w.init()
            w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH")
            w.kitpy("write-install", "--kit", str(w.kit))
            code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
            refused.append(code == 2 and "pmset refused" in out and "Next:" in out)
        finally:
            shutil.rmtree(w.tmp, ignore_errors=True)
    check("I9 no autorestart in pmset -g cap: install.sh goes on and says so in one plain line, sleep 0 still set; a refused sleep still stops it, with or without autorestart",
          vm_ok and all(refused), "goes on, two refusals", "%s %s" % (refused, vm_why))


# [part F: the fixed scripts]

def install_keys(w):
    for svc, acct, val in (("breakthrough-company-os", "computer-zz-office-mac", SECRET), ("claude", "setup-token", SETUP_TOKEN),
                           ("breakthrough-company-os", "pipe-zz-test-shop-pipe", SECRET)):
        code, out = w.fixed_cmd("install-key", "--service", svc, "--account", acct, stdin=val + "\n")
        if code != 0:
            raise RuntimeError("install-key %s/%s: %s" % (svc, acct, out))


def part_f(server):
    w = built_world(server)
    try:
        code, out = w.fixed_cmd("install-key", "--service", "claude", "--account", "setup-token", stdin=SETUP_TOKEN + "\n")
        p = w.keys / "claude" / "setup-token"
        check("F1 install-key writes the key 0600 in a 0700 folder, gives it to the bot user, and never shows it",
              code == 0 and p.read_text().strip() == SETUP_TOKEN and mode(p) == 0o600 and mode(p.parent) == 0o700 and
              SETUP_TOKEN not in out and ["%s:staff" % BOT, str(p.parent)] in [c[-2:] for c in w.sys().get("chowns", [])],
              "INSTALLED, not shown", out[-200:])
        code1, out1 = w.fixed_cmd("install-key", "--service", "../etc", "--account", "x", stdin="v\n")
        code2, out2 = w.fixed_cmd("install-key", "--service", "claude", "--account", "x", stdin="two words\n")
        code3, out3 = w.fixed_cmd("install-key", "--service", "claude", "--account", "x", stdin="\n")
        check("F2 install-key refuses a path as a name, a key with spaces and an empty key; nothing is written",
              code1 == code2 == code3 == 2 and not (w.keys / "claude" / "x").exists(), "three refusals", "%s %s %s" % (code1, code2, code3))
        verbs = {l.split()[0] for l in (FIXED / "bcos-fixed").read_text().split("VERBS = {")[1].split("}")[0].replace('"', " ").split(",") if l.strip()}
        check("F3 there is no verb that reads a key back", not any("read" in v or "show-key" in v or "get-key" in v for v in verbs),
              "verbs: %s" % ", ".join(sorted(verbs)), str(verbs))
        code, out = run([str(w.fixed / "keyfile-security"), "find-generic-password", "-s", "claude", "-a", "setup-token", "-w"], w.env)
        code2, out2 = run([str(w.fixed / "keyfile-security"), "find-generic-password", "-s", "claude", "-a", "nothing", "-w"], w.env)
        code3, out3 = run([str(w.fixed / "keyfile-security"), "add-generic-password", "-s", "claude", "-a", "x", "-w", "v"], w.env)
        check("F4 keyfile-security answers find-generic-password only, exit 44 like security for a missing item",
              code == 0 and out.strip() == SETUP_TOKEN and code2 == 44 and "could not be found" in out2 and code3 == 44,
              "found, 44, 44", "%s %s %s" % (code, code2, code3))
        install_keys(w)
        code, out = w.fixed_cmd("status")
        check("F5 status names every machine with its exit, the last beat and the usage reading (none yet)",
              "ZZ Test Shop pipe: exit 5" in out and "ZZ lark watcher: exit" in out and "Backup: exit 0" in out and
              "Last beat:" in out and "Usage reading: none yet" in out, "three machines", out[-500:])
        code, out = w.fixed_cmd("restart", "ZZ Test Shop pipe")
        kicks = [c["args"] for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"]
        check("F6 restart kickstarts the machine in the system domain", code == 0 and
              ["kickstart", "-k", "system/com.breakthrough-company-os.pipe.zz-test-shop-pipe"] in kicks, "kickstart -k", out)
        # N2 (8c F2): a job launchd does not keep alive runs once and ends: restart says so, where its result is, and
        # for the backup the --if-due hours of its installed plist (read there, not a constant).
        bm = [m for m in w.layout()["machines"] if m["kind"] == "backup"][0]
        bpl = w.root / "Library" / "LaunchDaemons" / ("%s.plist" % bm["label"])
        with open(bpl, "rb") as fh:
            pl = plistlib.load(fh)
        args = pl["ProgramArguments"]
        args[args.index("--if-due") + 1] = "7"
        with open(bpl, "wb") as fh:
            plistlib.dump(pl, fh)
        code, out = w.fixed_cmd("restart", "Backup")
        check("N2 (8c F2) restart of the backup says it started the job now, once, that its result is in logs, and that it skips "
              "under its plist's --if-due hours", code == 0 and "'Backup' is a scheduled job: it was started now, once" in out
              and "sudo bcos-fixed logs \"Backup\"" in out and "It skips when its last good copy is under 7 hours old." in out,
              out[-300:], out[-600:])
        args[args.index("--if-due") + 1] = "20"
        with open(bpl, "wb") as fh:
            plistlib.dump(pl, fh)
        code, out = w.fixed_cmd("restart", "ZZ lark watcher")
        check("N2 (8c F2) restart of a kept-alive daemon says only RESTARTED", code == 0 and "RESTARTED: ZZ lark watcher." in out
              and "scheduled job" not in out, out[-200:], out[-400:])
        code, out = w.fixed_cmd("pause", "ZZ Test Shop pipe")
        s = w.sys()
        code2, out2 = w.fixed_cmd("restart", "ZZ Test Shop pipe")
        code3, out3 = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        still = "com.breakthrough-company-os.pipe.zz-test-shop-pipe" not in w.sys().get("loaded", {})
        check("F7 pause disables and boots out; a paused machine is not restarted, and stays off when the install runs again",
              code == 0 and "com.breakthrough-company-os.pipe.zz-test-shop-pipe" in s.get("disabled", []) and code2 == 2 and still,
              "disabled, refused, still off", "%s %s %s" % (out, out2, still))
        code, out = w.fixed_cmd("resume", "ZZ Test Shop pipe")
        check("F8 resume enables and bootstraps it again", code == 0 and
              "com.breakthrough-company-os.pipe.zz-test-shop-pipe" in w.sys().get("loaded", {}), "running", out)
        code, out = w.fixed_cmd("self-check")
        check("F9 self-check runs each machine's own check and the computer's settings, and says what needs a look",
              code == 6 and "+ FileVault is on" in out and "+ the key folder opens for the bot user only (0700)" in out and
              "x ZZ lark watcher" in out, "exit 6 (the stand-in Watcher has no code)", out[-600:])
        code, out = w.fixed_cmd("login-probe")
        log = [json.loads(x) for x in w.claude_log.read_text().splitlines()]
        probe = [e for e in log if "--input-format" not in e["argv"]]
        check("F10 login-probe: the bots' login answers through claude-bot with the setup-token, no tools, haiku, stream-json",
              code == 0 and "+ the bots' Claude login answers" in out and probe and probe[-1]["token_matches"] and
              "--tools" in probe[-1]["argv"] and "haiku" in probe[-1]["argv"] and "stream-json" in probe[-1]["argv"], "answers", out[-400:])
        w.fixed_cmd("install-key", "--service", "claude", "--account", "setup-token", stdin=REVOKED_TOKEN + "\n")
        code, out = w.fixed_cmd("login-probe")
        check("F11 login-probe: a revoked setup-token is named as a login fault, and the Next line never says log in over SSH by hand",
              code == 6 and "login was refused" in out and "Never log in by hand over SSH" in out, "exit 6", out[-400:])
        w.fixed_cmd("install-key", "--service", "claude", "--account", "setup-token", stdin=SETUP_TOKEN + "\n")
        code, out = w.fixed_cmd("resend-stuck", "ZZ Test Shop pipe")
        code2, out2 = w.fixed_cmd("resend-stuck", "ZZ lark watcher")
        check("F12 resend-stuck runs a Pipe now; for a Watcher it says the row waits on its card and who presses it",
              code == 0 and "SENT AGAIN" in out and code2 == 0 and "Confirmer presses the card again" in out2, "two answers", out + out2)
        code, out = w.fixed_cmd("apply-update")
        check("F13 apply-update with nothing new changes nothing", code == 0 and "UP TO DATE" in out, "up to date", out)
        (w.breakthrough_work / "NEW").write_text("v2\n")
        git(["-C", str(w.breakthrough_work), "add", "-A"])
        git(["-C", str(w.breakthrough_work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v2"])
        git(["-C", str(w.breakthrough_work), "push", "-q", str(w.breakthrough_origin), "main"])
        (w.cos / "LOCAL-EDIT").write_text("hand edit\n")
        code, out = w.fixed_cmd("apply-update")
        check("F14 apply-update refuses a clone with local changes (S1: no code is edited on the machine)",
              code == 2 and "local changes" in out and not (w.cos / "NEW").exists(), "exit 2", out)
        os.unlink(w.cos / "LOCAL-EDIT")
        git(["-C", str(w.cos), "remote", "set-url", "origin", str(w.tmp / "someone-else.git")])
        code, out = w.fixed_cmd("apply-update")
        check("F15 apply-update refuses an origin that is not the repo's own", code == 2 and "origin" in out and not (w.cos / "NEW").exists(),
              "exit 2", out)
        git(["-C", str(w.cos), "remote", "set-url", "origin", str(w.breakthrough_origin)])
        lay = json.loads((w.base / "machine.json").read_text())
        for m in lay["machines"]:
            if m["kind"] == "watcher":  # the stand-in Watcher has no real config for watcher.py to prepare
                m["prepare"] = [sys.executable, "-c", "print('PREPARED: stand-in')"]
        (w.base / "machine.json").write_text(json.dumps(lay))
        n_kick = len([c for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"])
        code, out = w.fixed_cmd("apply-update")
        kicks = len([c for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"]) - n_kick
        check("F16 apply-update fast-forwards from the origin, has each machine take it, and restarts them",
              (w.cos / "NEW").exists() and "UPDATED" in out and kicks >= 3, "updated, %d restarts" % kicks, "exit %s %s" % (code, out[-400:]))
        # F16b: a new version whose prepare changes how the Pipe starts (its plist): apply-update does not restart
        # it (it would start the old way) and says the admin installs; the others are restarted as before.
        lay = json.loads((w.base / "machine.json").read_text())
        pm = [m for m in lay["machines"] if m["kind"] == "pipe"][0]
        agent = pm.get("agent") or os.path.join(pm["home"], "%s.plist" % pm["label"])
        bump = w.tmp / "bump-plist.py"
        bump.write_text("import plistlib, sys\np = sys.argv[1]\nd = plistlib.load(open(p, 'rb'))\n"
                        "d['ThrottleInterval'] = 61\nplistlib.dump(d, open(p, 'wb'))\nprint('PREPARED: plist moved')\n")
        pm["prepare"] = [sys.executable, str(bump), agent]
        (w.base / "machine.json").write_text(json.dumps(lay))
        (w.breakthrough_work / "NEW").write_text("v3\n")
        git(["-C", str(w.breakthrough_work), "add", "-A"])
        git(["-C", str(w.breakthrough_work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v3"])
        git(["-C", str(w.breakthrough_work), "push", "-q", str(w.breakthrough_origin), "main"])
        before = [c for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"]
        code, out = w.fixed_cmd("apply-update")
        kicked = [c["args"][-1] for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"][len(before):]
        check("F16b apply-update whose new version changes a machine's plist does not restart it and names the admin's install",
              code == 2 and "NEEDS THE ADMIN" in out and "ZZ Test Shop pipe" in out and "write-install" in out
              and not any(k.endswith(pm["label"]) for k in kicked) and len(kicked) >= 2,
              "exit 2, %d others restarted" % len(kicked), "exit %s, kicked %s: %s" % (code, kicked, out[-500:]))
        # F16c: the remedy F16b prints, followed: write-install rebuilds the Pipe's LaunchDaemon from its newly prepared
        # plist, install.sh puts it in place, and the next apply-update restarts it with every other machine.
        cw, ow = w.kitpy("write-install", "--kit", str(w.kit))
        kit_pl = plistlib.load(open(w.kit / "LaunchDaemons" / ("%s.plist" % pm["label"]), "rb"))
        ci, oi = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        (w.breakthrough_work / "NEW").write_text("v4\n")
        git(["-C", str(w.breakthrough_work), "add", "-A"])
        git(["-C", str(w.breakthrough_work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v4"])
        git(["-C", str(w.breakthrough_work), "push", "-q", str(w.breakthrough_origin), "main"])
        lay = json.loads((w.base / "machine.json").read_text())
        for m in lay["machines"]:
            if m["kind"] == "pipe":  # a prepare that writes the same plist again: nothing moves this time
                m["prepare"] = [sys.executable, "-c", "print('PREPARED: unchanged')"]
            if m["kind"] == "watcher":  # install.sh put the kit's machine.json back: the stand-in Watcher again (as F16)
                m["prepare"] = [sys.executable, "-c", "print('PREPARED: stand-in')"]
        (w.base / "machine.json").write_text(json.dumps(lay))
        before = [c for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"]
        code, out = w.fixed_cmd("apply-update")
        kicked = [c["args"][-1] for c in w.sys_calls("launchctl") if c["args"][0] == "kickstart"][len(before):]
        check("F16c the remedy works: write-install rebuilds the LaunchDaemon from the new plist, and the next apply-update "
              "restarts every machine",
              cw == 0 and kit_pl.get("ThrottleInterval") == 61 and ci == 0 and code == 0 and "UPDATED" in out
              and any(k.endswith(pm["label"]) for k in kicked),
              "rebuilt, restarted", "write-install %s, ThrottleInterval %s, install %s, apply %s, kicked %s: %s %s" % (
                  cw, kit_pl.get("ThrottleInterval"), ci, code, kicked, ow[-200:], out[-300:]))
        code, out = w.fixed_cmd("logs", "ZZ Test Shop pipe", "--lines", "5")
        check("F17 logs prints the machine's own log files", code == 0 and "==" in out, "printed", out[-200:])
        flog = (w.base / "state" / "fixed.log").read_text()
        check("F18 every run leaves one fixed.log line (who, verb, machine, exit) and never a key",
              "install-key" in flog and "restart" in flog and SECRET not in flog and SETUP_TOKEN not in flog,
              "%d lines" % len(flog.splitlines()), flog[-300:])
        lay = json.loads((w.base / "machine.json").read_text())
        lay["test_mode"] = False
        (w.base / "machine.json").write_text(json.dumps(lay))
        code, out = w.fixed_cmd("status")
        check("F19 outside a test layout, the fixed scripts refuse to run unless root", (os.geteuid() == 0) or
              (code == 2 and "run as root" in out), "refused", out)
        code, out = w.fixed_cmd("bogus")
        check("F20 an unknown verb is refused with the list of verbs", code == 2 and "status" in out, "exit 2", out)
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part C: claude-bot]

def part_c(server):
    w = built_world(server)
    try:
        env = dict(w.env, ANTHROPIC_API_KEY="sk-ant-TEST-not-a-key", ANTHROPIC_BASE_URL="http://x", CLAUDE_CODE_OAUTH_TOKEN="stray")
        code, out = run([str(w.fixed / "claude-bot"), "-p", "hi"], env)
        check("C1 without a setup-token key file, claude-bot says 'not logged in' and starts nothing",
              code == 41 and "not logged in" in out and not w.claude_log.exists(), "exit 41", out)
        w.fixed_cmd("install-key", "--service", "claude", "--account", "setup-token", stdin=SETUP_TOKEN + "\n")
        code, out = run([str(w.fixed / "claude-bot"), "-p", "hi", "--output-format", "json"], env)
        e = json.loads(w.claude_log.read_text().splitlines()[-1])
        check("C2 claude-bot hands the setup-token to the one claude it starts, and drops every ANTHROPIC_ variable and a stray token",
              code == 0 and e["token_matches"] and not e["anthropic_env"], "token in, no key", json.dumps(e)[:300])
        switch = w.bot_home / "Library" / "Application Support" / "breakthrough-company-os" / "claude-route.json"
        switch.parent.mkdir(parents=True, exist_ok=True)
        switch.write_text(json.dumps({"api_key": True, "set_at": "2026-11-19T00:00:00Z", "by": "owner"}))
        env3 = dict(env, CLAUDE_CODE_USE_BEDROCK="1", AWS_BEARER_TOKEN_BEDROCK="TEST-not-a-token")
        code, out = run([str(w.fixed / "claude-bot"), "-p", "hi", "--output-format", "json"], env3)
        e = json.loads(w.claude_log.read_text().splitlines()[-1])
        check("C3 with step 12a's switch file on in the bot user's home, claude-bot starts claude with no token and no "
              "billing variable (Bedrock ones too) in its environment",
              not e["token"] and not e["anthropic_env"] and not e.get("billing_env"), "neither", json.dumps(e)[:300])
        switch.write_text("{not json")
        n_before = len(w.claude_log.read_text().splitlines())
        code, out = run([str(w.fixed / "claude-bot"), "-p", "hi"], env)
        check("C4 a switch file that does not parse fails closed: claude-bot starts nothing (exit 2) and says which file",
              code == 2 and "does not parse" in out and len(w.claude_log.read_text().splitlines()) == n_before, "exit 2", out)
        switch.unlink()
        code, out = run([str(w.fixed / "keyfile-security"), "find-generic-password", "-s", "claude", "-a", "setup-token"], w.env)
        check("C5 keyfile-security answers step 12a's presence check (no -w) with exit 0 and never prints the key",
              code == 0 and SETUP_TOKEN not in out and '"svce"' in out, "exit 0, no key", out)
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part H: the heartbeat]

def beat(w, env=None):
    code, out = run([str(w.fixed / "heartbeat")], env or w.env)
    hb = json.loads((w.bot_home / "state" / "heartbeat.json").read_text()) if (w.bot_home / "state" / "heartbeat.json").exists() else {}
    return code, out, hb


def route_dir(w):
    return w.bot_home / "Library" / "Application Support" / "breakthrough-company-os"


def set_usage(w, weekly_percent=10.0, at=None, overage=False, five=None, where="bot"):
    """A usage reading as a bot's run keeps it (round 8, R40): the rate_limit_event's fields, utilization a fraction."""
    wins = {}
    if weekly_percent is not None:
        wins["seven_day"] = {"utilization": weekly_percent / 100.0, "resetsAt": 1795554000}
    if five is not None:
        wins["five_hour"] = {"utilization": five / 100.0, "resetsAt": 1795500000}
    u = {"from": "rate_limit_event", "at": at or __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
         "status": "allowed", "rateLimitType": "seven_day", "isUsingOverage": overage, "overageStatus": "rejected",
         "resetsAt": 1795554000, "windows": wins}
    d = route_dir(w) if where == "bot" else w.base / "state"
    d.mkdir(parents=True, exist_ok=True)
    (d / "claude-usage.json").write_text(json.dumps(u))
    return u


def h_not_run_yet():
    """Exit 5 means 'not run yet' only for the kinds that say so (a Pipe, the Auditor); any other kind's 5 is a failure."""
    import importlib.machinery, importlib.util, tempfile
    loader = importlib.machinery.SourceFileLoader("hb_probe", str(FIXED / "heartbeat"))
    spec = importlib.util.spec_from_loader("hb_probe", loader)
    hb = importlib.util.module_from_spec(spec)
    loader.exec_module(hb)
    with tempfile.TemporaryDirectory() as t:
        five = os.path.join(t, "five")
        with open(five, "w") as f:
            f.write("#!/bin/sh\nexit 5\n")
        os.chmod(five, 0o755)
        lay = {"paths": {"state": t}, "machines": [{"name": n, "kind": k, "status": [five]}
               for n, k in (("Auditor", "auditor"), ("Shop pipe", "pipe"), ("Sales gate", "gate-bot"))]}
        states = hb.machine_states(lay)
        run_, stop = hb.running_stopped(states)
    check("H0 exit 5 is 'not run yet' for the Auditor and a Pipe (listed as running), a failure for a Gate bot",
          [x[1] for x in states] == ["not run yet", "not run yet", "failed"] and run_.split("\n") == ["Auditor", "Shop pipe"]
          and stop == "Sales gate: failed (exit 5)", "Auditor, Shop pipe running; Sales gate stopped", "%s | %r | %r" % (states, run_, stop))


def part_h(server):
    w = built_world(server)
    try:
        install_keys(w)
        # round 8b (B5): this heartbeat has been beating since well before; the stand-in Watcher, which never starts,
        # has had its first chance after the boot, so it reads failed (r8b_starting checks the first beats)
        (w.bot_home / "state").mkdir(parents=True, exist_ok=True)
        (w.bot_home / "state" / "heartbeat-state.json").write_text(json.dumps({"boot": w.sys().get("boot", 1000),
                                                                               "first_beat_since_boot": iso_ago(3600)}))
        set_usage(w, weekly_percent=40.0)
        code, out, hb = beat(w)
        rows = w.health_rows()
        row = list(rows.values())[0] if rows else {}
        check("H1 the first beat creates this computer's row as its app, and reads it back",
              len(rows) == 1 and row.get("Computer") == "ZZ Office Mac" and row.get("Weekly usage %") == 40.0 and hb.get("lark") == "created"
              and row.get("Login route") == ["Subscription"] and row.get("Usage from") == ["rate_limit_event"] and row.get("Five-hour usage %") is None
              and hb.get("lark_ok_at"), "row %s" % list(rows)[:1], "exit %s %s %s" % (code, out[-300:], row))
        calls = [json.loads(x) for x in w.lark_calls.read_text().splitlines()]
        check("H2 every Lark call is the heartbeat app's own token, never a profile", calls and all(c["tat"] and not c["profile"] and c["as"] == "bot" for c in calls),
              "%d calls" % len(calls), str(calls[:3]))
        sent = [json.loads(x) for x in Path(str(w.lark_calls) + ".bodies").read_text().splitlines()]
        beats = [v.get("Last beat") for b in sent for v in ((b.get("create_records") or []) + list((b.get("update_records") or {}).values()))]
        check("H1b Last beat leaves the computer as epoch milliseconds, not wall-clock text (step 23 round 3, R13)",
              beats and all(isinstance(v, int) and abs(v - time.time() * 1000) < 120000 for v in beats), "%s" % beats[:1], str(beats[:3]))
        code, out, hb = beat(w)
        check("H3 the next beat updates the same row (no second row)", len(w.health_rows()) == 1 and hb.get("lark") == "updated",
              "updated", out[-200:])
        machines = (row.get("Running") or "") + "\n" + (row.get("Stopped") or "")
        check("H4 Running and Stopped hold names, and a stopped one's reason in a few words only: no status line text leaves the computer",
              (row.get("Running") or "").splitlines() == ["ZZ Test Shop pipe", "Backup"] and row.get("Stopped") == "ZZ lark watcher: failed (exit 2)"
              and "Last good backup" not in machines and
              "read back" not in machines, machines, machines)
        set_usage(w, weekly_percent=79.9)
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        c1 = not r.get("Note") and r.get("Weekly usage %") == 79.9
        set_usage(w, weekly_percent=80.0)
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        since1 = hb.get("warning_since")
        c2 = "weekly use 80.0%" in (r.get("Note") or "") and since1
        code, out, hb = beat(w)
        since2 = hb.get("warning_since")
        set_usage(w, weekly_percent=50.0, overage=True, five=12.0)
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        c3 = ("extra usage has started; open claude.ai to see the amount" in (r.get("Note") or "") and "weekly" not in (r.get("Note") or "")
              and r.get("Extra usage spent") is None and r.get("Extra usage limit") is None and r.get("Five-hour usage %") == 12.0)
        set_usage(w, weekly_percent=10.0)
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        c4 = not r.get("Note") and not hb.get("warning_since") and r.get("Extra usage spent") is None
        check("H5 the two lines (Q8, re-ruled): 79.9 quiet, 80 warns and keeps its 'since' across beats, extra usage the moment it starts, below clears",
              c1 and c2 and since1 == since2 and c3 and c4, "quiet, warn, held, overage, clear", "%s %s %s %s %s %s" % (c1, c2, since1, since2, c3, c4))
        two_days = (__import__("datetime").datetime.now().astimezone() - __import__("datetime").timedelta(days=2, hours=1)).isoformat(timespec="seconds")
        set_usage(w, at=two_days, weekly_percent=10.0)
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        old_ok = "usage reading is 2 days old" in (r.get("Note") or "")
        for f in (route_dir(w) / "claude-usage.json", w.base / "state" / "claude-usage.json"):
            if f.exists():
                f.unlink()
        code2, out2, hb2 = beat(w)
        r2 = list(w.health_rows().values())[0]
        check("H6 a reading older than a day says its age in Note; with no reading at all the usage cells stay empty, Usage read at included",
              old_ok and r2.get("Usage read at") is None and r2.get("Usage from") is None and r2.get("Weekly usage %") is None
              and not hb2.get("usage_at"), "age in Note, then empty", "%s | %s" % (r.get("Note"), json.dumps(r2)[:300]))
        set_usage(w, weekly_percent=10.0)
        rdir = route_dir(w)
        (rdir / "claude-cost").mkdir(parents=True, exist_ok=True)
        (rdir / "claude-route.json").write_text(json.dumps({"api_key": True, "set_at": "2026-11-19T00:00:00Z", "by": "owner"}))
        month = __import__("datetime").datetime.now().strftime("%Y-%m")
        (rdir / "claude-cost" / ("%s.jsonl" % month)).write_text("\n".join(json.dumps(
            {"at": "%s-02T02:00:00.000Z" % month, "by": "watcher", "route": rt, "usd": c, "model": "claude-sonnet-5-5"})
            for rt, c in (("api-key", 30.0), ("api-key", 12.0), ("subscription", 999.0))) + "\n")
        (rdir / "claude-cost" / "2020-01.jsonl").write_text(json.dumps({"at": "2020-01-02T00:00:00Z", "route": "api-key", "usd": 999}) + "\n")
        (w.base / "settings.json").write_text(json.dumps({"key_monthly_limit_usd": 50}))
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        check("H7 with step 12a's switch on, this month's api-key cost lines (claude-cost/YYYY-MM.jsonl, usd) against the "
              "key's limit: 84% warns; subscription lines and other months do not count",
              r.get("Key spend this month") == 42.0 and r.get("Key spend limit") == 50.0 and "key spend 84.0%" in (r.get("Note") or "")
              and r.get("Login route") == ["API key"] and r.get("Usage from") == ["cost file"] and r.get("Weekly usage %") is None,
              "84%", json.dumps(r)[:400])
        (rdir / "claude-route.json").write_text("[]")
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        check("H7b a switch file that does not parse: the row says so and needs a look (exit 6), route 'unreadable'",
              code == 6 and "does not parse" in (r.get("Note") or "") and not r.get("Login route") and hb.get("route") == "unreadable",
              "needs a look", json.dumps(r)[:400])
        (rdir / "claude-route.json").unlink()
        (w.base / "settings.json").write_text(json.dumps({"key_monthly_limit_usd": "eighty", "rm -rf": 1}))
        set_usage(w, weekly_percent=85.0)
        code, out, hb = beat(w)
        check("H8 a bad settings value falls back to its default and is named; an unknown key is ignored",
              any("key_monthly_limit_usd" in n for n in hb.get("settings_notes", [])) and any("unknown" in n for n in hb.get("settings_notes", []))
              and "weekly use 85.0% (line 80%)" in (hb.get("warning") or ""), "default used", json.dumps(hb)[:400])
        # pre-release (the 80% line is fixed): an old settings file's warn_at_percent moves nothing and is not even named
        (w.base / "settings.json").write_text(json.dumps({"warn_at_percent": 50}))
        set_usage(w, weekly_percent=60.0)
        code, out, hb = beat(w)
        check("H8b the 80% line is fixed: warn_at_percent in settings.json is ignored (60% is no warning), and write-install's "
              "settings.json no longer has it",
              not hb.get("warning") and not hb.get("settings_notes") and "warn_at_percent" not in (w.kit / "settings.json").read_text(),
              "no warning at 60%", json.dumps(hb)[:400])
        code, out, hb = beat(w, env=dict(w.env, FAKE_LARK_DENY="basOPS"))
        check("H9 Lark refusing still writes the local beat, exit 3, so the row goes stale and the alarm can sound",
              code == 3 and hb.get("lark_error") and "Next:" in out, "exit 3, local beat", out[-300:])
        st = json.loads(w.lark_state.read_text())
        rec = dict(list(st["bases"]["basOPS"]["tables"]["tblHEALTH"]["records"].values())[0])
        st["bases"]["basOPS"]["tables"]["tblHEALTH"]["records"]["recDUP"] = rec
        w.lark_state.write_text(json.dumps(st))
        statef = w.bot_home / "state" / "heartbeat-state.json"
        sj = json.loads(statef.read_text())
        sj["beats_since_check"] = 99
        statef.write_text(json.dumps(sj))
        code, out, hb = beat(w)
        check("H10 two rows for one computer: exit 6, the heartbeat deletes nothing", code == 6 and "2 rows" in out and
              len(w.health_rows()) == 2, "exit 6", out[-300:])
        st = json.loads(w.lark_state.read_text())
        st["bases"]["basOPS"]["tables"]["tblHEALTH"]["fields"] = [f for f in st["bases"]["basOPS"]["tables"]["tblHEALTH"]["fields"]
                                                                   if f["name"] != "Note"]
        w.lark_state.write_text(json.dumps(st))
        sj = json.loads(statef.read_text())
        sj.pop("shape_ok", None)
        statef.write_text(json.dumps(sj))
        code, out, hb = beat(w)
        check("H11 a Machine Health with a column missing stops the beat naming it and every column it writes",
              code == 2 and "'Note'" in out and "Five-hour usage %" in out, "exit 2", out[-300:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part X: fixed/accept]

def accept(w, *args):
    return run([str(w.fixed / "accept")] + list(args), w.env, timeout=300)


def part_x(server):
    w = built_world(server)
    try:
        install_keys(w)
        set_usage(w, weekly_percent=20.0)
        beat(w)
        code, out = accept(w, "run")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        auto = [c for c in ("maintenance-cannot-read-keys",
                            "maintenance-cannot-change-code", "maintenance-runs-fixed-scripts", "maintenance-nothing-else-as-root",
                            "filevault-on", "autologin-off", "maintenance-unlocks-filevault", "restarts-after-power-cut",
                            "remote-login-on", "no-whatsapp-watcher", "usage-reaches-machine-health", "backup-reads-back")]
        bad = [c for c in auto if not res.get(c, {}).get("ok")]
        check("X1 in a good install every automatic result holds, and the list is still NOT YET (the person's lines are owed)",
              not bad and code == 1 and "NOT YET" in out and "still owed" in out, "%d automatic results" % len(auto),
              "%s %s" % (bad, [res.get(c) for c in bad][:3]))
        check("X2 the test key used by the check is gone afterwards", not (w.keys / "acceptance").exists(), "removed", "left behind")
        w.set_sys(leaky=True)
        code, out = accept(w, "run")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        check("X3 a leak is caught: keys readable by the maintenance account, code it can write, other root commands",
              not res["maintenance-cannot-read-keys"]["ok"] and
              not res["maintenance-cannot-change-code"]["ok"] and not res["maintenance-nothing-else-as-root"]["ok"],
              "four FAIL lines", json.dumps(res)[:400])
        w.set_sys(leaky=False, filevault="Off", pmset={"autorestart": "0"})
        code, out = accept(w, "run")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        check("X4 FileVault off and no autorestart are caught", not res["filevault-on"]["ok"] and not res["restarts-after-power-cut"]["ok"],
              "two FAIL lines", json.dumps(res)[:300])
        power = []
        for cap, pm, want in ((NO_AUTORESTART, {"sleep": "0"}, True), (NO_AUTORESTART + ["autorestart"], {"autorestart": "1"}, True),
                              (NO_AUTORESTART + ["autorestart"], {"autorestart": "0"}, False)):
            w.set_sys(filevault="On", pmset_cap=cap, pmset=pm)
            accept(w, "run")
            r = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]["restarts-after-power-cut"]
            power.append(r["ok"] == want and (("not applicable here" in r["why"]) == ("autorestart" not in cap)))
        check("X4b restarts-after-power-cut: not applicable where pmset -g cap lists no autorestart, else autorestart 1 passes and 0 fails",
              all(power), "N/A, pass, fail", str(power))
        # R-C3 leftover: self-check (bcos-fixed computer_checks) reads the cap the same way as accept
        sc = []
        for cap, pm, mark in ((NO_AUTORESTART, {"sleep": "0"}, "+ not applicable here: this platform has no autorestart"),
                              (NO_AUTORESTART + ["autorestart"], {"autorestart": "1"}, "+ the computer starts again after a power cut"),
                              (NO_AUTORESTART + ["autorestart"], {"autorestart": "0"}, "x the computer starts again after a power cut")):
            w.set_sys(filevault="On", pmset_cap=cap, pmset=pm)
            code, out = w.fixed_cmd("self-check")
            sc.append(mark in out)
        check("X4c self-check's power line: not applicable where pmset -g cap lists no autorestart, else autorestart 1 is a + and 0 an x",
              all(sc), "N/A, +, x", str(sc))
        ssh = []
        for allow, nested, want in (([MAINT], None, True), (None, None, False), ([MAINT, "admin"], None, False),
                                    ([MAINT], "ABCDEF01-0000-0000-0000-000000000000", False)):
            w.set_sys(ssh_allow=allow, ssh_nested=nested)
            accept(w, "run")
            r = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]["remote-login-on"]
            ssh.append(r["ok"] == want)
        w.set_sys(ssh_allow=[MAINT], ssh_nested=None)
        check("X4d remote-login-on holds only when Remote Login lets in the maintenance account alone (no group: every account; "
              "another account or a group: fail)", all(ssh), "pass, fail, fail, fail", str(ssh))
        w.set_sys(filevault="On", pmset_cap=NO_AUTORESTART + ["autorestart"], pmset={"autorestart": "1"})
        code, out = accept(w, "after-restart")
        check("X5 after-restart without a note from before refuses", code == 2 and "before-restart" in out, "exit 2", out)
        accept(w, "before-restart")
        code, out = accept(w, "after-restart")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        c1 = not res["bots-start-after-restart"]["ok"] and "not restarted" in res["bots-start-after-restart"]["why"]
        w.set_sys(boot=2000)
        st = w.sys()
        st["loaded"].pop("com.breakthrough-company-os.watcher", None)
        w.sys_state.write_text(json.dumps(st))
        code, out = accept(w, "after-restart")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        c2 = not res["bots-start-after-restart"]["ok"] and "ZZ lark watcher not loaded" in res["bots-start-after-restart"]["why"]
        st = w.sys()
        st["loaded"]["com.breakthrough-company-os.watcher"] = {"runs": 1}
        w.sys_state.write_text(json.dumps(st))
        hbp = w.bot_home / "state" / "heartbeat.json"
        hbj = json.loads(hbp.read_text())
        hbj["lark_ok_at"] = "2099-01-01T00:00:00+08:00"
        hbp.write_text(json.dumps(hbj))
        watcher_up(w)  # round 8b (B1): the line also reads each machine's own status; the Watcher's daemon came back
        code, out = accept(w, "after-restart")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        c3 = res["bots-start-after-restart"]["ok"]
        check("X6 after a restart: no restart is caught, a bot that did not come back is named, all back passes",
              c1 and c2 and c3, "three outcomes", "%s %s %s" % (c1, c2, c3))
        code, out = accept(w, "stop-heartbeat")
        stopped = "com.breakthrough-company-os.heartbeat" not in w.sys().get("loaded", {})
        accept(w, "start-heartbeat")
        check("X7 stop-heartbeat stops it and says what to wait for; start-heartbeat brings it back",
              stopped and "Wait for the alarm" in out and "com.breakthrough-company-os.heartbeat" in w.sys().get("loaded", {}),
              "stopped, started", out[-300:])
        code, out = accept(w, "mark", "nonsense", "yes")
        check("X8 mark takes only a listed check and yes or no", code == 2, "exit 2", out)
        w.set_sys(leaky=False)
        accept(w, "run")
        for cid in ("heartbeat-alarm-sounds", "ssh-from-super-admin-laptop", "screen-sharing-from-super-admin-laptop",
                    "remote-unlock-after-restart"):
            code, out = accept(w, "mark", cid, "yes", "seen in the test")
        check("X9 with every line held and every person's line marked yes, the list is ACCEPTED (exit 0)",
              code == 0 and "ACCEPTED" in out, "ACCEPTED", out[-600:])
        code, out = accept(w, "mark", "ssh-from-super-admin-laptop", "no", "could not connect")
        check("X10 after the first acceptance the list is a record: one line marked no needs a look (exit 1), never `?`",
              code == 1 and "NEEDS A LOOK" in out and "failed: ssh-from-super-admin-laptop" in out and "prove it again" not in out,
              "needs a look", out[-300:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part R: round 7, what Fable found before round C (R26 to R30)]

def part_r_docs():
    setup, move = (f.read_text() for f in REFS)
    musts = {
        "R28 the Heartbeat share, by verb": re.search(r"share-to-app [^\n`]*--kind Heartbeat", setup),
        "R28 the Backup share, by verb": re.search(r"share-to-app [^\n`]*--kind Backup", setup),
        "R28 the Chief runs them on their own computer": setup.count("on their own computer") >= 2,
        "R30 the whole configure line": re.search(
            r"backup> configure --state /Users/_bcosbot/\S+ --local /Users/_bcosbot/\S+ --offsite <[^>]+> --app-id cli_\.\.\. "
            r"--keychain-account backup-<[^>]+> --security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security", setup),
        "R30 the off-machine folder: a mounted share or a synced cloud folder": re.search(r"(?i)mounted share", setup)
            and re.search(r"(?i)cloud drive syncs", setup),
        "R30 prepare-schedule and add-machine for the backup": re.search(r"backup> prepare-schedule --state \S+ --home /Users/_bcosbot/", setup)
            and re.search(r"add-machine --kit <kit folder> --kind backup --name Backup --home /Users/_bcosbot/\S+ --state ", setup),
        "R30 NOTHING TO BACK UP does not pass": re.search(r"NOTHING TO BACK UP[^.]*does not pass", setup),
        "R27 read as the bot user, no sudo in front": "sudo -u _bcosbot cat" in setup and "sudo -u _bcosbot cat" in move
            and "without `sudo` in front" in move and "never with `sudo` in front" in setup,
        "R26 the Auditor after a restart": re.search(r"loaded, runs at 06:30", setup),
        "R29 self-check starts the tools under the daemons' PATH": re.search(r"(?i)self-check[^.]*claude --version[^.]*lark-cli --version", setup),
        "R32 the kit is built from the admin account's own copy, never the bot user's clone":
            "admin account's own copy" in setup and "<kit tool>" in move and "<cos>/company-computer/company_computer.py" not in move
            and all("admin account's own copy" in (SKILL / "references" / f).read_text() for f in ("add-a-gate-bot.md", "add-the-support-bot.md")),
    }
    check("R1 the setup file and move-a-machine.md say what round 7 ruled (R26 to R30)", all(bool(v) for v in musts.values()),
          "all %d points" % len(musts), str([k for k, v in musts.items() if not v]))


def part_r_restart(server):
    """R26 (a calendar job after a restart) and R30 (NOTHING TO BACK UP), in one installed world."""
    w = built_world(server)
    try:
        au = add_auditor_files(w)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "auditor", "--name", "Auditor", "--home", str(au))
        w.kitpy("write-install", "--kit", str(w.kit))
        code2, out2 = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        if code != 0 or code2 != 0:
            raise RuntimeError("auditor install: %s %s" % (out[-300:], out2[-300:]))
        accept(w, "before-restart")
        w.set_sys(boot=2000)
        (w.bot_home / "state" / "heartbeat.json").write_text(json.dumps({"lark_ok_at": "2099-01-01T00:00:00+08:00"}))
        watcher_up(w)  # round 8b (B1): the line also reads each machine's own status
        au_label, pipe_label = "com.breakthrough-company-os.auditor", "com.breakthrough-company-os.pipe.zz-test-shop-pipe"

        def after(**jobs):
            st = w.sys()
            for label, entry in jobs.items():
                if entry is None:
                    st["loaded"].pop(label, None)
                else:
                    st["loaded"][label] = entry
            w.sys_state.write_text(json.dumps(st))
            n = len(w.sys_calls("launchctl"))
            accept(w, "after-restart")
            kicked = [c for c in w.sys_calls("launchctl")[n:] if c["args"][:1] in (["kickstart"], ["bootstrap"], ["start"])]
            r = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]["bots-start-after-restart"]
            return r, kicked

        fresh = {"running": False, "runs": 0, "last_exit": None}
        r, kicked = after(**{au_label: dict(fresh)})
        check("R2 after a restart, a calendar job loaded and not yet run counts as started, said in plain words, never kickstarted (R26)",
              r["ok"] and "Auditor: loaded, runs at 06:30" in r["why"] and not kicked, r["why"], "%s / kicked %s" % (r, kicked))
        r, kicked = after(**{au_label: None})
        check("R3 the same calendar job not loaded fails the line (R26)", not r["ok"] and "Auditor not loaded" in r["why"] and not kicked,
              r["why"], str(r))
        r, kicked = after(**{au_label: {"running": False, "runs": 1, "last_exit": 1}})
        check("R4 a calendar job whose run since the boot exited non-zero fails the line (R26)",
              not r["ok"] and "Auditor loaded, but its last run exited 1" in r["why"], r["why"], str(r))
        r, kicked = after(**{au_label: dict(fresh), pipe_label: dict(fresh)})
        check("R5 an interval machine loaded but not running and not run since the boot still fails (R26)",
              not r["ok"] and "ZZ Test Shop pipe loaded, not run" in r["why"] and "Auditor" not in r["why"], r["why"], str(r))
        # R30: verify says NOTHING TO BACK UP (exit 0): that is no copy, so the line fails; a real copy passes it.
        install_keys(w)
        set_usage(w, weekly_percent=20.0)
        beat(w)
        (w.backup_home / "backup" / "verify.out").write_text("NOTHING TO BACK UP: no Source table is registered yet (as the run at "
                                                            "2026-11-22T10:00:00+08:00 found).\n")
        accept(w, "run")
        r1 = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]["backup-reads-back"]
        os.unlink(w.backup_home / "backup" / "verify.out")
        accept(w, "run")
        r2 = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]["backup-reads-back"]
        check("R6 NOTHING TO BACK UP fails backup-reads-back, saying no copy was made (R30)",
              not r1["ok"] and "no copy was made" in r1["why"] and "NOTHING TO BACK UP" in r1["why"], r1["why"], str(r1))
        check("R7 a real copy that read back passes backup-reads-back, with verify's READ BACK line (R30)",
              r2["ok"] and r2["why"].startswith("READ BACK: backup "), r2["why"], str(r2))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def part_r_bot_read(server):
    """R27: each machine's home is the bot user's and 0700; the kit reads it as the bot user."""
    w = World(server)
    homes = []
    try:
        w.init()
        w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                "--token-url", server.url)
        sb, au, wt = add_support_files(w), add_auditor_files(w), add_watcher_files(w)
        homes = [sb, au, wt]
        for h in homes:
            os.chmod(h, 0o000)  # the admin account cannot open them; the stand-in run-as opens them for the bot user alone
        w.set_sys(bot_only=[str(h) for h in homes])
        blind = not any(os.access(h / "config.json", os.R_OK) for h in homes)
        n = len(w.sys_calls("cat"))
        codes = [w.kitpy("add-machine", "--kit", str(w.kit), "--kind", k, "--name", nm, "--home", str(h))
                 for k, nm, h in (("support-bot", "Support bot", sb), ("auditor", "Auditor", au), ("watcher", "ZZ lark watcher", wt))]
        cats = [c for c in w.sys_calls("cat")[n:] if c["as"] == BOT]
        read = {c["args"][-1] for c in cats}
        want = {str(sb / "config.json"), str(au / "config.json"), str(wt / "config.json"),
                str(sb / "com.breakthrough-company-os.support-bot.plist"), str(au / "com.breakthrough-company-os.auditor.plist")}
        check("R8 add-machine reads a 0700 home owned by another account as the bot user: config.json and the prepared schedule (R27)",
              blind and all(c == 0 for c, _ in codes) and want <= read and not [c for c in w.sys_calls("cat")[n:] if c["as"] != BOT],
              "%d files read as %s" % (len(read), BOT), "blind %s, %s, read %s" % (blind, [o[-200:] for _, o in codes], sorted(read)))
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        sh = (w.kit / "install.sh").read_text() if (w.kit / "install.sh").exists() else ""
        check("R9 write-install lists every machine's key line, each read from its 0700 config as the bot user (R27)",
              code == 0 and all(x in sh for x in ("support-bot-support-bot", "auditor-auditor", "watcher-zz-office-mac", "computer-zz-office-mac")),
              "four key items named", out[-300:] + sh[-500:])
        # The bot user cannot read the Auditor's home either: write-install stops naming the path, and writes nothing.
        w.set_sys(bot_only=[str(sb), str(wt)])
        before = sh
        (w.kit / "install.sh").write_text(before + "# marker\n")
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        kept = (w.kit / "install.sh").read_text() == before + "# marker\n"
        check("R10 a config the bot user cannot read either stops write-install, naming the path; nothing is skipped or written (R27)",
              # v1.1.0: write-install reads each machine's prepared plist first (to rebuild its LaunchDaemon from it), so the
              # path it names may be that plist, in the same unreadable home
              code == 2 and (str(au / "config.json") in out or str(au / "com.breakthrough-company-os.auditor.plist") in out)
              and "could not be read as the bot user" in out and "Next:" in out and kept,
              "refused, kit kept", out[-400:])
        sb2 = w.bot_home / "machines" / "support-bot-2"
        sb2.mkdir()
        (sb2 / "config.json").write_text(json.dumps({"name": "SB2"}))
        os.chmod(sb2, 0o000)
        homes.append(sb2)
        code, out = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "support-bot", "--name", "SB2", "--home", str(sb2))
        check("R11 add-machine refuses a config it cannot read, naming the path, never as 'no config' (R27)",
              code == 2 and str(sb2 / "config.json") in out and "could not be read" in out and "has no" not in out, "refused", out[-300:])
        w.set_sys(bot_only=[str(sb), str(wt), str(au)])
        os.chmod(au, 0o700)
        cfg = json.loads((au / "config.json").read_text())
        cfg.pop("keychain_account")
        (au / "config.json").write_text(json.dumps(cfg))
        os.chmod(au, 0o000)
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        check("R12 a config that names no key item stops write-install; the key list never drops a line (R27)",
              code == 2 and "names no key item" in out and "Auditor" in out, "refused", out[-300:])
    finally:
        for h in homes:
            try:
                os.chmod(h, 0o700)
            except OSError:
                pass
        shutil.rmtree(w.tmp, ignore_errors=True)


def part_r_path(server):
    """R29: an npm-installed claude or lark-cli is a node script; the daemons' PATH must carry node's folder."""
    w = World(server)
    try:
        nodebin, npmbin = w.tmp / "nodebin", w.tmp / "npmbin"
        nodebin.mkdir()
        npmbin.mkdir()
        marker = w.tmp / "shim-ran.txt"
        (nodebin / "node").write_text('#!/bin/sh\nexec /bin/sh "$@"\n')
        for name in ("claude", "lark-cli"):
            (npmbin / name).write_text('#!/usr/bin/env node\necho "%s $PATH" >> %s\necho "%s 1.0 (a node script)"\n' % (name, marker, name))
        # A second lark-cli beside node, as a system-wide install puts one in nodejs.org's /usr/local/bin.
        (nodebin / "lark-cli").write_text('#!/bin/sh\necho DECOY-LARK-CLI\nexit 97\n')
        for f in (nodebin / "node", npmbin / "claude", npmbin / "lark-cli", nodebin / "lark-cli"):
            os.chmod(f, 0o755)
        code, out = w.kitpy("init", "--kit", str(w.kit), "--computer", "ZZ Office Mac", "--root", str(w.root), "--bin-dir", str(w.bin),
                            "--cos-checkout", str(w.cos), "--msb-checkout", str(w.msb), "--cos-url", str(w.breakthrough_origin),
                            "--msb-url", str(w.my_origin), "--claude-bin", str(npmbin / "claude"), "--node-bin", str(nodebin / "node"),
                            "--lark-bin", str(npmbin / "lark-cli"), "--python", sys.executable, "--lark-plan", "paid")
        w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                "--token-url", server.url)
        wt = add_watcher_files(w)
        w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "watcher", "--name", "ZZ lark watcher", "--home", str(wt))
        code2, out2 = w.kitpy("write-install", "--kit", str(w.kit))
        code3, out3 = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        if code or code2 or code3:
            raise RuntimeError("R29 world: %s %s %s" % (out[-200:], out2[-200:], out3[-300:]))
        paths = {n: plistlib.loads((w.kit / "LaunchDaemons" / ("com.breakthrough-company-os.%s.plist" % n)).read_bytes())
                 ["EnvironmentVariables"]["PATH"] for n in ("heartbeat", "watcher")}
        lead = "%s:%s:" % (npmbin, nodebin)

        def shim(path):
            return subprocess.run(["/usr/bin/env", "-i", "PATH=" + path, str(npmbin / "claude"), "--version"], capture_output=True).returncode

        narrow = shim("/usr/bin:/bin:/usr/sbin:/sbin")
        def bare(path):
            return subprocess.run(["/bin/zsh", "-f", "-c", "command -v lark-cli"], env={"PATH": path}, capture_output=True, text=True).stdout.strip()

        check("R13 every LaunchDaemon's PATH puts lark-cli's folder first, then node's and claude's, ahead of the system's, and with it the "
              "node-script claude runs, where the system folders alone fail (R29); a bare lark-cli is the kit's, not the one beside node",
              all(p.startswith(lead) and "/usr/bin" in p for p in paths.values()) and narrow != 0 and all(shim(p) == 0 for p in paths.values())
              and all(bare(p) == str(npmbin / "lark-cli") for p in paths.values()),
              paths["heartbeat"], "narrow exit %s, %s" % (narrow, paths))
        # R14 (the usage reader's own environment) went with the usage reader (round 8, R39).
        code, out = w.fixed_cmd("self-check")
        good = all(("+ %s --version runs as %s with the daemons' PATH" % (t_, u)) in out
                   for t_, u in (("claude", BOT), ("lark-cli", BOT)))
        os.rename(nodebin / "node", nodebin / "node.moved")
        code2, out2 = w.fixed_cmd("self-check")
        named = all(("x %s --version did NOT run as %s with the daemons' PATH" % (t_, u)) in out2
                    for t_, u in (("claude", BOT), ("lark-cli", BOT)))
        check("R15 self-check starts claude and lark-cli as each user that runs them under the daemons' PATH, and names one that "
              "does not start, exit 6 with the Next line (R29)",
              good and code2 == 6 and named and "a tool does not start under the daemons' PATH" in out2 and "part 1, step 0" in out2,
              "three + lines, then three x lines", out[-500:] + " // " + out2[-700:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def admin_copy(w, where):
    """The parts of the skill write-install copies from (company-computer/ and shared/), as a copy of the
    admin account's own, modes kept."""
    dest = where / "breakthrough-company-os" / "scripts"
    for sub in ("company-computer", "shared"):
        shutil.copytree(SKILL / "scripts" / sub, dest / sub, ignore=shutil.ignore_patterns("__pycache__"))
    return dest / "company-computer" / "company_computer.py"


def part_r_source(server):
    """R32 (S1): root runs what write-install copies into fixed/, so the bot user must not be able to change it."""
    w = built_world(server)
    try:
        kitpy = admin_copy(w, w.tmp / "admin-own")

        def write_install(prog, euid=None):
            if euid is None:
                return run([sys.executable, str(prog), "write-install", "--kit", str(w.kit)], w.env)
            # "owned by another account": the same files, run by an account whose id is not theirs
            shim = "import os, runpy, sys; os.geteuid = lambda: %d; sys.argv = [%r, 'write-install', '--kit', %r]; " \
                   "runpy.run_path(%r, run_name='__main__')" % (euid, str(prog), str(w.kit), str(prog))
            return run([sys.executable, "-c", shim], w.env)

        stamp = (w.kit / "install.sh").read_text() + "# R32 marker\n"
        (w.kit / "install.sh").write_text(stamp)
        kept = lambda: (w.kit / "install.sh").read_text() == stamp  # noqa: E731
        code, out = write_install(kitpy, euid=4242)
        check("R16 write-install refuses fixed scripts from a copy owned by another account, naming the path, writing nothing (R32)",
              code == 2 and "belongs to user id %d" % os.geteuid() in out and os.path.realpath(w.tmp / "admin-own") in out
              and "admin account's own copy" in out and kept(), "refused", out[-400:])
        heart = kitpy.parent / "fixed" / "heartbeat"
        os.chmod(heart, 0o775)
        code, out = write_install(kitpy)
        os.chmod(heart, 0o755)
        check("R17 write-install refuses a copy with a file the bot user's group may change, naming that file (R32)",
              code == 2 and os.path.realpath(heart) in out and "group or every account may change it (mode 775)" in out and kept(), "refused", out[-400:])
        bot_clone = w.cos / "breakthrough-company-os" / "scripts" / "company-computer" / "company_computer.py"
        code, out = write_install(bot_clone)
        check("R18 write-install refuses the bot user's own clone: it is inside the bot user's home (R32)",
              code == 2 and "inside the bot user's home" in out and "Part 2" in out and kept(), "refused", out[-400:])
        code, out = write_install(kitpy)
        check("R19 the admin account's own copy passes, and its fixed scripts are the ones written into the kit (R32)",
              code == 0 and "KIT WRITTEN" in out and (w.kit / "fixed" / "heartbeat").read_bytes() == heart.read_bytes() and not kept(),
              "written", out[-300:])
        # install.sh: a file left in fixed/ from before, writable by everyone, is root's and nobody else's afterwards
        stale = w.fixed / "left-from-before.py"
        stale.write_text("# stale\n")
        os.chmod(stale, 0o666)
        os.chmod(w.fixed / "heartbeat", 0o777)
        n = len(w.sys_calls("chown"))
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        chowns = [c["args"] for c in w.sys_calls("chown")[n:]]
        loose = [p.name for p in w.fixed.iterdir() if p.stat().st_mode & 0o022]
        check("R20 install.sh leaves fixed/ root:wheel 755 and no file in it that a group or another account may change, "
              "a file from before included (R32)",
              code == 0 and ["-R", "root:wheel", str(w.fixed)] in chowns and not loose and mode(w.fixed) == 0o755
              and mode(w.fixed / "heartbeat") == 0o755, "locked", "%s loose %s %s" % (code, loose, out[-300:]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


# [part 8: round 8, what round C found (R39 to R46)]

SHARED = SKILL / "scripts" / "shared"
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def sample_line():
    return json.loads(RATE_SAMPLE.read_text().splitlines()[0])


def load_source(name, path):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def fixture_schema(tmp, with_lists=True):
    """The synced schema plus R34's two lists, as msb's writer adds them (master syncs the real ones)."""
    sch = json.loads((SKILL / "scripts" / "pipe" / "registry-schema.json").read_text())
    if with_lists:
        sch["heartbeat_scopes"] = {"app": ["base:app:read", "base:table:read", "base:field:read", "base:record:read",
                                           "base:record:retrieve", "base:record:create", "base:record:update"], "bot_capability": True}
        sch["backup_scopes"] = {"app": ["base:table:read", "base:field:read", "base:record:read", "base:record:retrieve",
                                        "docs:document.media:download"], "bot_capability": True}
        sch.setdefault("scope_check", {}).setdefault("lists", {}).update(heartbeat="heartbeat_scopes", backup="backup_scopes")
    else:
        # the copy from before master's sync: once the real schema carries R34's lists, strip them here
        sch.pop("heartbeat_scopes", None)
        sch.pop("backup_scopes", None)
        for kind in ("heartbeat", "backup"):
            sch.get("scope_check", {}).get("lists", {}).pop(kind, None)
    p = Path(tmp) / ("schema-%s.json" % ("r34" if with_lists else "unsynced"))
    p.write_text(json.dumps(sch))
    return p, sch


def r8_usage_helpers():
    """R40: the shared helpers parse the real rate_limit_event, keep the newest, and record nothing for a run with none."""
    # round 8b (B7): read from the dev fixture only, never a path outside the repo
    try:
        first = json.loads(RATE_SAMPLE.read_text().splitlines()[0])
    except (OSError, ValueError, IndexError):
        first = {}
    sample_ok = first.get("type") == "rate_limit_event" and isinstance(first.get("rate_limit_info"), dict)
    check("R8-40a the fixture is master's real sample (Claude Code 2.1.310, ids zeroed), a rate_limit_event", sample_ok, "read",
          "missing or changed")
    cr = load_source("claude_route_r8", SHARED / "claude_route.py")
    want = {"from": "rate_limit_event", "status": "allowed", "rateLimitType": "seven_day", "isUsingOverage": False,
            "overageStatus": "rejected", "resetsAt": 1795554000, "windows": {"seven_day": {"utilization": 0.59, "resetsAt": 1795554000}}}
    r = cr.rate_limit_reading(sample_line()) or {}
    got = {k: v for k, v in r.items() if k != "at"}
    leak = [k for k in ("uuid", "session_id", "overageDisabledReason", "account", "organization") if k in json.dumps(r)]
    check("R8-40b claude_route.py reads the real sample: exactly the ruled fields, utilization a fraction, no uuid or session id",
          got == want and r.get("at") and not leak, json.dumps(got), "%s leak %s" % (json.dumps(r), leak))
    with tempfile.TemporaryDirectory() as t:
        route = {"dir": os.path.join(t, "rd")}
        none = cr.record_stream_rate_limit(route, json.dumps({"type": "system", "subtype": "init"}) + "\n" +
                                           json.dumps({"type": "result", "is_error": False}) + "\n")
        absent = not os.path.exists(os.path.join(t, "rd", "claude-usage.json"))
        check("R8-40c a run with no rate_limit_event records nothing", none is False and absent, "nothing", "a file was written")
        newer = dict(sample_line())
        newer["rate_limit_info"] = dict(newer["rate_limit_info"], unifiedWindows={"seven_day": {"utilization": 0.61, "resetsAt": 1795554000}})
        import datetime as dt
        t2 = dt.datetime(2026, 11, 23, 6, 0, tzinfo=dt.timezone.utc)
        cr.record_rate_limit(route, cr.rate_limit_reading(newer, at=t2))
        cr.record_rate_limit(route, cr.rate_limit_reading(sample_line(), at=t2 - dt.timedelta(minutes=5)))
        f = os.path.join(t, "rd", "claude-usage.json")
        kept = json.loads(open(f).read())
        check("R8-40d two runs: the newer reading is kept, whichever writes last; the file is 0644",
              kept["windows"]["seven_day"]["utilization"] == 0.61 and mode(f) == 0o644, "0.61 kept", json.dumps(kept))
        # the Node twin reads the same sample to the same fields, and also keeps the newer
        js = ("import { rateLimitReading, recordRateLimit } from %s; const ev = JSON.parse(process.argv[1]); const d = process.argv[2];"
              "const a = rateLimitReading(ev, new Date('2026-11-23T06:00:00Z')); const b = rateLimitReading(ev, new Date('2026-11-23T05:00:00Z'));"
              "a.windows.seven_day.utilization = 0.7; recordRateLimit({ dir: d }, a); recordRateLimit({ dir: d }, b);"
              "console.log(JSON.stringify(rateLimitReading(ev)))" % json.dumps("file://" + str(SHARED / "claude-route.mjs")))
        jd = os.path.join(t, "js")
        p = subprocess.run([NODE, "--input-type=module", "-e", js, json.dumps(sample_line()), jd], capture_output=True, text=True)
        try:
            jr = json.loads(p.stdout)
            jk = json.loads(open(os.path.join(jd, "claude-usage.json")).read())
        except (ValueError, OSError):
            jr, jk = {}, {}
        check("R8-40e claude-route.mjs reads the sample to the same fields as claude_route.py, and keeps the newer reading",
              {k: v for k, v in jr.items() if k != "at"} == want and jk.get("windows", {}).get("seven_day", {}).get("utilization") == 0.7
              and mode(os.path.join(jd, "claude-usage.json")) == 0o644 if jk else False, "same fields", p.stderr[-300:] or p.stdout[-300:])
        bc = load_source("bcos_common_r8", FIXED / "bcos_common.py")
        fr = bc.reading_from_stream(RATE_SAMPLE.read_text()) or {}
        check("R8-40f the fixed scripts' own reader (bcos_common, no bot code) gives the same reading from the sample",
              {k: v for k, v in fr.items() if k != "at"} == want, "same fields", json.dumps(fr))
        # shared/claude-run.mjs: every Node daemon's model run keeps the event its stream carried
        fake = Path(t) / "claude-stream"
        fake.write_text("#!/bin/sh\necho '%s'\necho '%s'\necho '%s'\n" % (
            json.dumps({"type": "system", "subtype": "init", "apiKeySource": "none", "tools": [], "permissionMode": "default", "session_id": "s"}),
            RATE_SAMPLE.read_text().strip(), json.dumps({"type": "result", "is_error": False, "result": "ok", "total_cost_usd": 0.001})))
        os.chmod(fake, 0o755)
        home = Path(t) / "home"
        js = ("import { runClaude } from %s; import { readRoute } from %s;"
              "const h = runClaude({ prompt: 'x', cwd: process.argv[2], env: process.env, claudeBin: process.argv[1], settingsFile: '/dev/null',"
              " systemPrompt: 's', log: () => {}, pinned: [], mode: 'default', route: readRoute(process.argv[2]) });"
              "const r = await h.done; console.log(JSON.stringify({ isError: r.isError, rl: Boolean(r.rateLimit) }));"
              % (json.dumps("file://" + str(SHARED / "claude-run.mjs")), json.dumps("file://" + str(SHARED / "claude-route.mjs"))))
        home.mkdir()
        p = subprocess.run([NODE, "--input-type=module", "-e", js, str(fake), str(home)], capture_output=True, text=True, timeout=60)
        f = home / "Library" / "Application Support" / "breakthrough-company-os" / "claude-usage.json"
        kept = json.loads(f.read_text()) if f.exists() else {}
        check("R8-40g shared/claude-run.mjs (the Gate bot, the Watcher, the Auditor, the Remote Port): a run's rate_limit_event "
              "is kept as this user's reading", kept.get("windows") == want["windows"] and kept.get("isUsingOverage") is False,
              "kept", (p.stdout + p.stderr)[-400:])


def r8_heartbeat_lines(server):
    """R40: the heartbeat copies the reading (the real sample) into Machine Health, and the two alert lines."""
    w = built_world(server)
    try:
        install_keys(w)
        cr = load_source("claude_route_r8h", SHARED / "claude_route.py")
        rd = route_dir(w)
        cr.record_stream_rate_limit({"dir": str(rd)}, RATE_SAMPLE.read_text())
        u = json.loads((rd / "claude-usage.json").read_text())
        code, out, hb = beat(w)
        r = list(w.health_rows().values())[0]
        sent = [json.loads(x) for x in Path(str(w.lark_calls) + ".bodies").read_text().splitlines()]
        at_ms = [v.get("Usage read at") for b in sent for v in ((b.get("create_records") or []) + list((b.get("update_records") or {}).values()))]
        import datetime as dt
        want_ms = int(dt.datetime.fromisoformat(u["at"]).timestamp() * 1000)
        check("R8-40h the heartbeat copies the real sample: Usage from rate_limit_event, weekly 59, Usage read at = when the run saw it, "
              "no warning at 0.59", r.get("Usage from") == ["rate_limit_event"] and r.get("Weekly usage %") == 59.0 and not r.get("Note")
              and at_ms and at_ms[-1] == want_ms and r.get("Five-hour usage %") is None and not hb.get("warning"),
              "59, quiet", "%s %s %s" % (json.dumps(r)[:300], at_ms[-1:], want_ms))
        set_usage(w, weekly_percent=80.0)
        code, out, hb = beat(w)
        r80 = list(w.health_rows().values())[0]
        set_usage(w, weekly_percent=20.0, overage=True)
        code, out, hb = beat(w)
        rov = list(w.health_rows().values())[0]
        check("R8-40i the two alert lines (Q8 re-ruled): weekly 80% warns in the row; isUsingOverage true says extra usage has started",
              "weekly use 80.0% (line 80%)" in (r80.get("Note") or "") and
              "extra usage has started; open claude.ai to see the amount" in (rov.get("Note") or "") and rov.get("Weekly usage %") == 20.0,
              "both lines", "%s | %s" % (r80.get("Note"), rov.get("Note")))
        # the bots' own login probe keeps its reading (as root, in the state folder); the beat and accept then read it
        for f in (rd / "claude-usage.json",):
            f.unlink()
        w.set_claude(rate_limit_event=sample_line())
        code, out = w.fixed_cmd("login-probe")
        st = w.base / "state" / "claude-usage.json"
        beat(w)
        code2, out2 = accept(w, "run")
        res = json.loads((w.base / "state" / "acceptance.json").read_text())["checks"]
        check("R8-40j login-probe keeps its run's reading in the state folder (root never writes in the bot user's home); the beat "
              "copies it and accept's usage line passes",
              code == 0 and "usage reading (rate_limit_event): weekly 59.0%" in out and st.exists() and mode(st) == 0o644
              and res["usage-reaches-machine-health"]["ok"], res["usage-reaches-machine-health"]["why"], out[-300:] + str(res.get("usage-reaches-machine-health")))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8_no_usage_user(server):
    """R39: a fresh kit has no usage user or reader; an old layout is migrated and its account left alone."""
    w = built_world(server)
    try:
        lay = w.layout()
        sh_text = (w.kit / "install.sh").read_text()
        fresh = ("usage" not in lay["users"] and "usage" not in lay["homes"] and "usage" not in lay["paths"]
                 and not (w.kit / "fixed" / "usage-reader").exists() and not (w.fixed / "usage-reader").exists()
                 and OLD_USAGE not in w.sys().get("users", {}) and "Company usage reader" not in sh_text
                 and not (w.root / "Library" / "LaunchDaemons" / "com.breakthrough-company-os.usage-reader.plist").exists())
        code, out = w.kitpy("show", "--kit", str(w.kit))
        acc = (FIXED / "accept").read_text()
        bf = (FIXED / "bcos-fixed").read_text()
        check("R8-39a a fresh kit has no usage user and no usage reader: layout, kit, install.sh, the installed root, show, accept, bcos-fixed",
              fresh and "usage" not in out.split("Accounts:")[1].split("\n")[0] and "usage-user" not in acc and '"usage"' not in bf
              and "usage-reader" not in bf, "none", "fresh %s / %s" % (fresh, out[:200]))
        # an install from before this round: the reader's plist, its fixed file, its job loaded, and the account
        old_plist = w.root / "Library" / "LaunchDaemons" / "com.breakthrough-company-os.usage-reader.plist"
        old_plist.write_bytes(plistlib.dumps({"Label": "com.breakthrough-company-os.usage-reader"}))
        (w.fixed / "usage-reader").write_text("# old\n")
        st = w.sys()
        st["users"][OLD_USAGE] = {"IsHidden": "1", "UniqueID": "402"}
        st["loaded"]["com.breakthrough-company-os.usage-reader"] = {"runs": 3}
        w.sys_state.write_text(json.dumps(st))
        (w.kit / "LaunchDaemons" / "com.breakthrough-company-os.usage-reader.plist").write_bytes(old_plist.read_bytes())
        w.kitpy("write-install", "--kit", str(w.kit))
        n = len(w.sys_calls())
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        calls = w.sys_calls()[n:]
        deleted = [c for c in calls if (c["cmd"] == "dscl" and "-delete" in c["args"]) or (c["cmd"] == "sysadminctl" and "-deleteUser" in c["args"])]
        check("R8-39b an old layout: install.sh boots the usage reader out and removes its plist and fixed file, leaves the account, "
              "says it is unused and how the admin removes it; it never deletes an account",
              code == 0 and not old_plist.exists() and not (w.fixed / "usage-reader").exists()
              and "com.breakthrough-company-os.usage-reader" not in w.sys().get("loaded", {}) and OLD_USAGE in w.sys()["users"]
              and "%s is no longer used" % OLD_USAGE in out and "sysadminctl -deleteUser %s" % OLD_USAGE in out and not deleted
              and not (w.kit / "LaunchDaemons" / "com.breakthrough-company-os.usage-reader.plist").exists(),
              "migrated, account kept", "exit %s deleted %s %s" % (code, deleted, out[-600:]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)
    # round 8 re-run (hcos-cc, 2026-11-23): a kit made by round C's code (1a5a3ab) has a machine.json
    # with no cmp or sleep in its bins and the usage user's three keys; write-install crashed on it
    # with KeyError 'cmp', so no pre-round-8 computer could reach install.sh's migration at all
    w = built_world(server)
    try:
        mj = w.kit / "machine.json"
        old = json.loads(mj.read_text())
        for k in ("cmp", "sleep"):
            old["bins"].pop(k, None)
        old["users"]["usage"] = OLD_USAGE
        old["homes"]["usage"] = str(w.root / "Users" / OLD_USAGE)
        old["paths"]["usage"] = old["paths"]["base"] + "/usage"
        # and machines added before round 8: no Umask in their plists, no private folders on the backup
        for m in old["machines"]:
            m.pop("private", None)
            if m["kind"] == "backup":
                bcp = Path(m["home"]) / "backup-config.json"
                bc = json.loads(bcp.read_text())
                bc.update(local=str(w.bot_home / "backups"), offsite=str(w.tmp / "offsite"))
                bcp.write_text(json.dumps(bc))
            pp = w.kit / "LaunchDaemons" / ("%s.plist" % m["label"])
            pd = plistlib.loads(pp.read_bytes())
            pd.pop("Umask", None)
            pp.write_bytes(plistlib.dumps(pd))
        mj.write_text(json.dumps(old))
        (w.kit / "fixed" / "usage-reader").write_text("# old\n")
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        new = json.loads(mj.read_text())
        stand_in = os.path.dirname(old["bins"]["cat"])
        shaped = (code == 0 and "brought up to this version" in out and "usage" not in new["users"]
                  and "usage" not in new["homes"] and "usage" not in new["paths"]
                  and new["bins"].get("cmp") == os.path.join(stand_in, "cmp")
                  and new["bins"].get("sleep") == os.path.join(stand_in, "sleep"))
        umasks = [plistlib.loads((w.kit / "LaunchDaemons" / ("%s.plist" % m["label"])).read_bytes()).get("Umask")
                  for m in new["machines"]]
        backup_private = [m.get("private") for m in new["machines"] if m["kind"] == "backup"]
        shaped = (shaped and umasks and all(u == 0o077 for u in umasks) and backup_private and all(backup_private)
                  and not (w.kit / "fixed" / "usage-reader").exists())
        for d in sum(backup_private, []):
            os.makedirs(d, exist_ok=True)  # the copies a backup made before round 8
        sh_text = (w.kit / "install.sh").read_text() if (w.kit / "install.sh").exists() else ""
        icode, iout = run(["/bin/sh", str(w.kit / "install.sh")], w.env) if sh_text else (None, "")
        installed = json.loads((w.root / "Library" / "BreakthroughCompanyOS" / "machine.json").read_text()) if icode == 0 else {}
        check("R8-39c a kit made before round 8 (bins without cmp and sleep, the usage user's keys, machines with no Umask and a backup "
              "with no private folders): write-install brings the kit up to this version and says so, and install.sh then runs, "
              "installs that shape and closes the copies",
              shaped and "running, unchanged" in sh_text and icode == 0 and "usage" not in installed.get("users", {"usage": 1})
              and "cmp" in installed.get("bins", {}) and "the copies open for" in iout,
              "upgraded and installed", "exit %s shaped %s umasks %s private %s / install %s %s" % (
                  code, shaped, umasks, backup_private, icode, iout[-500:]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8_install_key():
    """R41: a cut setup-token is refused naming only its length; a whole one goes in; the echoing fallback is refused."""
    bf = load_source("bcos_fixed_r8", FIXED / "bcos-fixed")
    with tempfile.TemporaryDirectory() as t:
        lay = {"paths": {"keys": os.path.join(t, "keys")}, "users": {"bot": BOT, "bot_group": "staff"}, "bins": {"chown": "/usr/bin/true"}}

        class A:
            service, account = "claude", "setup-token"

        import io
        import getpass as gp
        cut = SETUP_TOKEN[:81]
        old_stdin = sys.stdin
        try:
            sys.stdin = io.StringIO(cut + "\n")
            code, line, nxt = bf.v_install_key(lay, A)
            c1 = (code == 2 and "this is not a whole setup-token (it is 81 characters, a setup-token is 108); paste it again" in line
                  and cut not in line + (nxt or "") and not os.path.exists(os.path.join(t, "keys", "claude", "setup-token")))
            sys.stdin = io.StringIO(SETUP_TOKEN + "\n")
            code2, line2, _ = bf.v_install_key(lay, A)
            f = os.path.join(t, "keys", "claude", "setup-token")
            c2 = code2 == 0 and open(f).read().strip() == SETUP_TOKEN and SETUP_TOKEN not in line2
            sys.stdin = io.StringIO("sk-ant-api03-" + "z" * 95 + "\n")
            code3, line3, _ = bf.v_install_key(lay, A)
            c3 = code3 == 2 and "108" in line3

            class Tty(io.StringIO):
                def isatty(self):
                    return True
            reads = []

            def echoing(prompt="", stream=None):
                return gp.fallback_getpass(prompt, io.StringIO())  # what getpass does when it cannot turn echo off
            real_fallback_input = gp._raw_input
            gp._raw_input = lambda *a, **k: reads.append(1) or SETUP_TOKEN
            real = bf.getpass.getpass
            bf.getpass.getpass = echoing
            sys.stdin = Tty("")
            try:
                code4, line4, nxt4 = bf.v_install_key(lay, A)
            finally:
                bf.getpass.getpass = real
                gp._raw_input = real_fallback_input
            c4 = code4 == 2 and "cannot hide what you type" in line4 and not reads and "| tee" in (nxt4 or "")
        finally:
            sys.stdin = old_stdin
    check("R8-41a install-key refuses a cut setup-token (81 of 108 characters), naming only its length; nothing is written", c1,
          "refused", "%s %s" % (code, line))
    check("R8-41b a whole setup-token (sk-ant-oat01-, 108 characters) goes in; a 108-character value of another kind does not", c2 and c3,
          "installed, refused", "%s %s / %s %s" % (code2, line2, code3, line3))
    check("R8-41c when getpass cannot turn echo off (the `| tee` case, GetPassWarning), install-key refuses before reading anything",
          c4, "refused, nothing read", "%s %s reads %s" % (code4, line4, reads))


def r8_refused_token(server):
    """R42: the exact round C refusal is read as refused, never as 'did not answer'."""
    w = built_world(server)
    try:
        w.fixed_cmd("install-key", "--service", "claude", "--account", "setup-token", stdin=REVOKED_TOKEN + "\n")
        w.set_claude(refusal="Failed to authenticate. API Error: 401 OAuth access token is invalid.")  # round-c/transcript.md:146, :150
        code, out = w.fixed_cmd("login-probe")
        check("R8-42 login-probe reads round C's '401 OAuth access token is invalid' as refused, with what to do",
              code == 6 and "x the bots' Claude login was refused: the setup-token is cut, expired or revoked; make a new one with "
              "`claude setup-token`" in out and "did not answer" not in out, "refused", out[-400:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8_reinstall(server):
    """R43: install.sh again never leaves a machine down."""
    w = built_world(server)
    try:
        watcher = "com.breakthrough-company-os.watcher"
        n = len(w.sys_calls("launchctl"))
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        lc = [c["args"][:2] for c in w.sys_calls("launchctl")[n:] if c["args"][0] in ("bootout", "bootstrap")]
        check("R8-43a install.sh again: a loaded machine whose plist is unchanged is left alone (no bootout, no bootstrap)",
              code == 0 and not lc and ("%s running, unchanged" % watcher) in out, "left alone", "exit %s %s %s" % (code, lc, out[-400:]))
        # N6 (8c F6): an interval job that is loaded but idle between runs is "loaded, unchanged" with how often it runs,
        # never "running" (the backup's plist runs every 3600 seconds here; the heartbeat every 60 on this paid kit).
        bl = [m["label"] for m in w.layout()["machines"] if m["kind"] == "backup"][0]
        check("N6 (8c F6) install.sh again: an interval job reads 'loaded, unchanged' with its interval, never 'running'",
              ("%s loaded, unchanged (it runs every 3600 seconds)" % bl) in out
              and "com.breakthrough-company-os.heartbeat loaded, unchanged (it runs every 60 seconds)" in out
              and ("%s running" % bl) not in out and "heartbeat running" not in out,
              "loaded, with intervals", out[-700:])
        kitp = w.kit / "LaunchDaemons" / ("%s.plist" % watcher)
        pl = plistlib.loads(kitp.read_bytes())
        pl["ThrottleInterval"] = 45
        kitp.write_bytes(plistlib.dumps(pl))
        w.set_sys(bootout_lingers=3, bootstrap_io_errors=2)
        n = len(w.sys_calls("launchctl"))
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        lc = [c["args"][0] for c in w.sys_calls("launchctl")[n:] if c["args"][-1].endswith(watcher) or c["args"][-1].endswith(watcher + ".plist")]
        boot_i = lc.index("bootout") if "bootout" in lc else -1
        check("R8-43b a changed plist: booted out, waited for until launchd no longer lists it, then started, retried on the I/O error",
              code == 0 and boot_i >= 0 and lc[boot_i + 1:].count("print") >= 3 and lc.count("bootstrap") == 3 and watcher in w.sys()["loaded"]
              and ("%s started" % watcher) in out, "out, waited, started", "exit %s %s %s" % (code, lc, out[-400:]))
        pl["ThrottleInterval"] = 50
        kitp.write_bytes(plistlib.dumps(pl))
        w.set_sys(launchctl_fail="bootstrap", bootout_lingers=0, bootstrap_io_errors=0)
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        check("R8-43c a bootstrap that keeps failing: launchctl's own words are printed, nothing blames a pause, install.sh fails",
              code == 3 and ("x %s NOT started: launchctl said: Bootstrap failed: 5: Input/output error" % watcher) in out
              and "paused" not in out and "Next:" in out, "named, exit 3", "exit %s %s" % (code, out[-500:]))
        w.set_sys(launchctl_fail=None)
        run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        w.fixed_cmd("pause", "ZZ lark watcher")
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        others = [x for x in out.splitlines() if "paused" in x]
        check("R8-43d 'paused' only when bcos-fixed pause's marker is there: the paused machine is left off, no other is called paused",
              code == 0 and len(others) == 1 and watcher in others[0] and watcher not in w.sys()["loaded"]
              and (w.base / "state" / "paused" / watcher).exists(), others[:1], "exit %s %s" % (code, out[-500:]))
        w.fixed_cmd("resume", "ZZ lark watcher")
        check("R8-43e resume takes the marker away", not (w.base / "state" / "paused" / watcher).exists(), "gone", "still there")
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8_docs():
    """R44 and the doc nits of R45: the setup file says what round C proved."""
    setup, move = (f.read_text() for f in REFS)
    sb = (SKILL / "references" / "add-the-support-bot.md").read_text()
    part = lambda n: setup.split("## Part %d" % n, 1)[1].split("\n## ", 1)[0]  # noqa: E731
    musts = {
        "Part 3: no usage user, no /login (R39)": "_bcosusage" not in part(3) and "/login" in part(3) and "no usage user" in part(3).lower()
            and "The usage user" not in setup and "usage reader" not in part(3),
        "Part 3: usage from rate_limit_event, the two lines": "rate_limit_event" in part(3) and "80%" in part(3) and "isUsingOverage" in part(3),
        "Part 4: Heartbeat and Backup scopes from the schema, Bot on": "heartbeat_scopes" in setup and "backup_scopes" in part(4)
            and setup.count("Bot on") >= 2 and "lark_api.py scopes heartbeat" in setup and "lark_api.py scopes backup" in part(4),
        "Part 4: the Backup share is full access on the Data Hub (Q17)": re.search(r"(?i)full access\*?\*? on the Data Hub", part(4)) is not None,
        "Part 4: support_bot.py configure gains --node-bin": re.search(r"support_bot\.py configure [^\n]*--node-bin", part(4)) is not None,
        "Part 5: a record trigger on Last beat + 5 minutes; a schedule runs daily at best": "record trigger" in part(5)
            and "`Last beat`" in part(5) and "5 minutes" in part(5) and re.search(r"(?i)once a day at best|daily at best", part(5)) is not None,
        "Part 6: unlock over the office network; nothing reaches it over Tailscale before unlock": "office network" in part(6)
            and re.search(r"(?i)nothing reaches the computer over Tailscale before the unlock", part(6)) is not None,
        # computer layout Q4: the Tailscale app everywhere, never the open-source tailscaled (replaces "only tailscaled, never the app")
        "Part 1: the Tailscale app on the company's tailnet; no tailscaled install step, and one that is there is removed":
            re.search(r"7\. \*\*Tailscale, the app\b[^\n]*tailnet", setup) is not None
            and re.search(r"(?<!un)install-system-daemon", setup) is None and "brew install tailscale" not in setup
            and re.search(r"(?i)already runs the open-source `tailscaled`, remove it", setup) is not None,
        # computer layout Q4: after the unlock the maintenance account logs in at the screen; only then Tailscale (replaces
        # "with tailscaled, SSH and screen sharing reach it over Tailscale within seconds, with nobody logged in")
        "Part 6: the maintenance account logs in at the screen over Screen Sharing, locks it, stays; only then Tailscale":
            re.search(r"(?i)the maintenance account logs in at the screen", part(6)) is not None and "Screen Sharing" in part(6)
            and re.search(r"(?i)lock(s)? the screen", part(6)) is not None and re.search(r"(?i)only then does Tailscale come back", part(6)) is not None
            and re.search(r"(?i)over Tailscale within seconds, with nobody logged in", setup) is None,
        "time zone, early": setup.index("time zone") < setup.index("FileVault on"),
        "Screen Sharing: the maintenance account": re.search(r"(?i)screen sharing[^\n]*maintenance account", setup) is not None,
        "office network, never behind another machine's NAT": re.search(r"(?i)never behind another machine's NAT", setup) is not None,
        "secure token DISABLED is expected": "DISABLED" in setup and "secure token" in setup,
        # round 8b (B10): the marked place is now master's ruling, checked in full by R8b-10c
        "heartbeat quota: the free plan 10,000, which plan, the ruling in its place": "10,000" in setup
            and "Which Lark plan" in setup and "[the free plan's interval" not in setup,
        "fdesetup's 'Enter the user name:' (R45)": "Enter the user name:" in setup,
        "add-the-support-bot: card.action.trigger is a Callback on its own tab (R45)": re.search(r"callback\*?\*? `card\.action\.trigger`", sb) is not None
            and "own tab" in sb and "both events" not in sb,
        "move-a-machine covers the Support bot and the Auditor (R45)": "| Support bot | moves" in move and "| Auditor | moves" in move
            and "--kind support-bot" in move and "register-machine" in move,
    }
    check("R8-44a the setup file, move-a-machine and add-the-support-bot say what round C proved (R44, R45)", all(musts.values()),
          "all %d points" % len(musts), str([k for k, v in musts.items() if not v]))
    p = subprocess.run([sys.executable, str(SKILL / "scripts" / "auditor" / "auditor.py"), "configure", "--help"], capture_output=True, text=True)
    check("R8-44b auditor.py configure --help shows --security-bin, which Part 4 tells you to pass", "--security-bin" in p.stdout,
          "shown", p.stdout[-300:])


def r8_kit(server):
    """R44 (the heartbeat interval), R45 (branches, fdesetup words, the backup copies' modes), R46 (scopes from the schema)."""
    w = World(server)
    try:
        sch, _ = fixture_schema(w.tmp)
        unsynced, _ = fixture_schema(w.tmp, with_lists=False)
        code, out = w.init("--msb-branch", "some-branch", "--heartbeat-every", "300")
        lay = w.layout(installed=False)
        br = [r["branch"] for r in lay["repos"]]
        code2, out2 = w.init("--heartbeat-every", "5")
        check("R8-45a the kit takes a branch per repo (--cos-branch, --msb-branch), each kept for apply-update", code == 0 and br == ["main", "some-branch"],
              str(br), out[-300:])
        w.init("--msb-branch", "some-branch", "--heartbeat-every", "300")
        code, out = w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                            "--token-url", server.url, "--schema", str(sch))
        hs = json.loads(sch.read_text())["heartbeat_scopes"]["app"]
        c_scope = code == 0 and " ".join(hs) in out and "lark_api.py scopes heartbeat" in out and "Bot on" in out
        code_u, out_u = w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                                "--token-url", server.url, "--schema", str(unsynced))
        c_un = code_u == 0 and "has no heartbeat_scopes yet" in out_u and "base:app:read" not in out_u
        bh = add_backup_files(w)
        cfgp = bh / "backup-config.json"
        local, off = w.bot_home / "backups", w.tmp / "offsite"
        for d in (local / "2026-11-23_0200", off / "2026-11-23_0200"):
            d.mkdir(parents=True)
            (d / "manifest.json").write_text("{}")
            os.chmod(d / "manifest.json", 0o644)
            os.chmod(d, 0o755)
        bc = json.loads(cfgp.read_text())
        bc.update(local=str(local), offsite=str(off))
        cfgp.write_text(json.dumps(bc))
        code_b, out_b = w.kitpy("add-machine", "--kit", str(w.kit), "--kind", "backup", "--name", "Backup", "--home", str(bh),
                                "--state", str(registry_state(w)), "--schema", str(sch))
        bs = json.loads(sch.read_text())["backup_scopes"]["app"]
        c_bs = code_b == 0 and " ".join(bs) in out_b and "lark_api.py scopes backup" in out_b
        la = load_source("lark_api_r8", SHARED / "lark_api.py")
        try:
            bi = la.batch_import("backup", json.loads(sch.read_text()))["scopes"]["tenant"] == bs
        except Exception as exc:  # noqa: BLE001
            bi = "%s" % exc
        kt = KITPY.read_text()
        held = [x for x in ("docs:document.media:download", "base:app:read") if x in kt]
        check("R8-46 the kit prints the Heartbeat and Backup apps' scopes from the synced schema (lark_api.py scopes resolves them "
              "through its lists), says so when the schema lacks them, and holds no copy of its own",
              c_scope and c_un and c_bs and bi is True and not held, "from the schema", "%s %s %s %s held %s | %s | %s" % (
                  c_scope, c_un, c_bs, bi, held, out[-300:], out_u[-300:]))
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        hbp = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.heartbeat.plist").read_bytes())
        check("R8-44c the heartbeat interval is a kit setting: --heartbeat-every 300 reaches the LaunchDaemon; out of range is refused; "
              "the default stays 60", hbp["StartInterval"] == 300 and code2 == 2 and "--heartbeat-every" in out2, hbp["StartInterval"], out2[-200:])
        sh_text = (w.kit / "install.sh").read_text()
        check("R8-45b install.sh's password line names fdesetup's 'Enter the user name:' prompt", "Enter the user name:" in sh_text,
              "named", "missing")
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        bpl = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.backup.plist").read_bytes())
        closed = all(mode(p) & 0o077 == 0 for p in (local, local / "2026-11-23_0200", local / "2026-11-23_0200" / "manifest.json",
                                                   off, off / "2026-11-23_0200", off / "2026-11-23_0200" / "manifest.json"))
        check("R8-45c the backup's local and off-machine copies open for the bot user only (S5), and its LaunchDaemon writes with Umask 077",
              code == 0 and closed and bpl.get("Umask") == 0o077, "closed", "exit %s closed %s umask %s %s" % (code, closed, bpl.get("Umask"), out[-300:]))
        # Docs pass, item 7: the heartbeat is no exception. Everything it writes (its log, its state, lark-cli's files)
        # lives in the bot user's home and is read only by the bot user or root, so it writes with Umask 077 like every
        # machine; heartbeat.json keeps its own explicit mode.
        hbp = plistlib.loads((w.kit / "LaunchDaemons" / "com.breakthrough-company-os.heartbeat.plist").read_bytes())
        check("D7 the heartbeat's LaunchDaemon writes with Umask 077, like every machine's", hbp.get("Umask") == 0o077,
              "077", "%s" % (oct(hbp["Umask"]) if isinstance(hbp.get("Umask"), int) else hbp.get("Umask")))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8_words(server):
    """R45: the company computer's words: install-key, not a Keychain line; no 'this Pipe'; resend-stuck Backup; status."""
    w = built_world(server)
    try:
        code, out, hb = beat(w)  # no heartbeat key installed yet
        check("R8-45d the heartbeat's missing-key Next says bcos-fixed install-key, never a Keychain line or 'this Pipe's App Secret'",
              code in (2, 3) and "bcos-fixed install-key --service breakthrough-company-os --account computer-zz-office-mac" in out
              and "security add-generic-password" not in out and "this Pipe" not in out and "heartbeat app's App Secret" in out,
              "install-key", out[-400:])
        ms = load_source("machine_status_r8", SHARED / "machine_status.py")
        kf = str(w.fixed / "keyfile-security")
        py = ms.key_line(kf, "breakthrough-company-os", "support-bot-x")
        js = ("import { keyLine } from %s; console.log(keyLine(process.argv[1], 'breakthrough-company-os', 'support-bot-x'))"
              % json.dumps("file://" + str(SHARED / "util.mjs")))
        p = subprocess.run([NODE, "--input-type=module", "-e", js, kf], capture_output=True, text=True)
        srcs = {f: (SKILL / "scripts" / f).read_text() for f in ("support-bot/support_bot.py", "support-bot/daemon/support-bot.mjs",
                                                                  "auditor/auditor.py", "auditor/daemon/auditor.mjs")}
        own = [f for f, t in srcs.items() if "security add-generic-password" in t]
        check("R8-45e the Support bot and the Auditor word the key through one helper (machine_status.py key_line, util.mjs keyLine): "
              "on the company computer bcos-fixed install-key", ("%s install-key --service breakthrough-company-os --account support-bot-x"
              % (w.fixed / "bcos-fixed")) in py and p.stdout.strip() == py and not own and "security add-generic-password" in
              ms.key_line("/usr/bin/security", "s", "a"), "one helper", "%s | %s | own %s" % (py, p.stdout + p.stderr, own))
        code, out = w.fixed_cmd("resend-stuck", "Backup")
        check("R8-45f resend-stuck Backup says it backs up only if its last good backup is 20 hours old, never 'runs now'",
              code == 0 and "20 hours or more" in out and "runs now" not in out, "said", out[-300:])
        sb = load_source("support_bot_r8", SKILL / "scripts" / "support-bot" / "support_bot.py")
        cc = sb.start_words({"security_bin": kf, "name": "Support bot"})
        mac = sb.start_words({"security_bin": "/usr/bin/security"})
        check("R8-45g the Support bot's status on the company computer names bcos-fixed (restart, as nothing paused it), not "
              "prepare-schedule's LaunchAgent lines",
              "bcos-fixed restart" in cc and "PAUSED there" in cc and "prepare-schedule" not in cc and "prepare-schedule" in mac, cc, cc + " / " + mac)
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def part_8(server):
    for f in (r8_usage_helpers, r8_install_key, r8_docs, r8_heartbeat_lines, r8_no_usage_user, r8_refused_token, r8_reinstall,
              r8_kit, r8_words):
        try:
            f(server) if f.__code__.co_argcount else f()
        except Exception as exc:  # a broken world is a failed check, never a traceback that hides the rest
            import traceback
            fail("%s did not finish" % f.__name__, "%s: %s | %s" % (exc.__class__.__name__, exc, traceback.format_exc().splitlines()[-3:]))


# [part 8b: round 8b, what the round 8 re-run's judge found (B1, B2, B4 to B7)]

def iso_ago(seconds=0):
    import datetime
    return (datetime.datetime.now().astimezone() - datetime.timedelta(seconds=seconds)).isoformat(timespec="seconds")


def watcher_up(w, state="running", **extra):
    """The Watcher's own status file, as its daemon writes it once it runs (the world has no real daemon)."""
    d = w.watcher_home / "state"
    d.mkdir(parents=True, exist_ok=True)
    (d / "status.json").write_text(json.dumps(dict({"state": state, "since": iso_ago(), "pid": os.getpid()}, **extra)))


def results(w):
    return json.loads((w.base / "state" / "acceptance.json").read_text())


def accepted_world(server):
    """A world whose list reads ACCEPTED: every automatic line, a real restart, and the four person's lines. The
    stand-in Watcher has no real config for watcher.py to prepare, so apply-update prepares it with a stand-in (as F16)."""
    w = built_world(server)
    for where in (w.base, w.kit):  # the kit's too, so install.sh again installs the same machine.json
        lay = json.loads((where / "machine.json").read_text())
        for m in lay["machines"]:
            if m["kind"] == "watcher":
                m["prepare"] = [sys.executable, "-c", "print('PREPARED: stand-in')"]
        (where / "machine.json").write_text(json.dumps(lay))
    install_keys(w)
    set_usage(w, weekly_percent=20.0)
    beat(w)
    accept(w, "run")
    accept(w, "before-restart")
    w.set_sys(boot=int(w.sys().get("boot", 1000)) + 1000)
    watcher_up(w)
    hbp = w.bot_home / "state" / "heartbeat.json"
    hb = json.loads(hbp.read_text())
    hb["lark_ok_at"] = "2099-01-01T00:00:00+08:00"
    hbp.write_text(json.dumps(hb))
    accept(w, "after-restart")
    for cid in ("heartbeat-alarm-sounds", "ssh-from-super-admin-laptop", "screen-sharing-from-super-admin-laptop",
                "remote-unlock-after-restart"):
        code, out = accept(w, "mark", cid, "yes", "seen in the test")
    return w, code, out


def r8b_restart_line(server):
    """B1 (R8J-F1, R8J-F3): launchd lists a parked daemon as running; the restart line reads its own status too."""
    w = built_world(server)
    try:
        install_keys(w)
        accept(w, "before-restart")
        w.set_sys(boot=2000)
        (w.bot_home / "state" / "heartbeat.json").write_text(json.dumps({"lark_ok_at": "2099-01-01T00:00:00+08:00"}))
        watcher_up(w, "parked", reason="another Watcher daemon is running (pid 565)", exit_code=2,
                   next="stop the other one first, then let launchd start this one")
        n = len(w.sys_calls())
        accept(w, "after-restart")
        r = results(w)["checks"]["bots-start-after-restart"]
        asked = [c for c in w.sys_calls()[n:] if c["cmd"] == "run-as" and c["args"][0] == BOT and "status" in c["args"]]
        check("R8b-1a after a restart, a machine launchd calls running whose own status says parked fails the line, named, with its park reason",
              not r["ok"] and "ZZ lark watcher" in r["why"] and "another Watcher daemon is running (pid 565)" in r["why"]
              and "launchd lists it" in r["why"], r["why"], str(r))
        check("R8b-1b the restart line asks each machine's own status as the bot user, and starts nothing", len(asked) >= 3 and not [
            c for c in w.sys_calls("launchctl")[0:] if c["args"][:1] == ["kickstart"]], "%d status reads" % len(asked), str(asked)[:300])
        watcher_up(w)
        accept(w, "after-restart")
        r = results(w)["checks"]["bots-start-after-restart"]
        check("R8b-1c the same machine whose own status says it is running passes", r["ok"], r["why"], str(r))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_expiry(server):
    """B2 (R8J-F2): every result carries the version it was proved on; another version reads `?` until proved again."""
    w, code, out = accepted_world(server)
    try:
        check("R8b-2a the starting point: every line proved on this install reads ACCEPTED", code == 0 and "ACCEPTED" in out, "ACCEPTED", out[-600:])
        stamped = [c for c, r in results(w)["checks"].items() if not r.get("version")]
        check("R8b-2b every result carries the version it was proved on", not stamped, "all stamped", str(stamped))
        run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        code, out = accept(w, "report")
        check("R8b-2c install.sh again with nothing changed keeps every result", code == 0 and "ACCEPTED" in out, "still ACCEPTED", out[-600:])
        # a result from an install before this version has no version and no first acceptance: it is not carried
        keep = results(w)
        old = copy.deepcopy(keep)
        for r in old["checks"].values():
            r.pop("version", None)
        for k in ("accepted", "restart_print", "alarm_print"):
            old.pop(k, None)
        (w.base / "state" / "acceptance.json").write_text(json.dumps(old))
        code, out = accept(w, "report")
        check("R8b-2d results with no version and no first acceptance (an earlier install's) read `?` and the list is NOT YET",
              code == 1 and "NOT YET" in out and out.count("proved on an earlier install; prove it again") == 17, "17 lines ?", out[-900:])
        (w.base / "state" / "acceptance.json").write_text(json.dumps(keep))
        # pre-release, the lean acceptance: after the first acceptance the list is a record; a changed machine list owes
        # the restart test only, shown and never blocking
        before = (w.base / "machine.json").read_text()
        lay = json.loads(before)
        lay["machines"].append(dict(lay["machines"][0], name="ZZ moved in later"))
        (w.base / "machine.json").write_text(json.dumps(lay))
        code, out = accept(w, "report")
        cs, outs = w.fixed_cmd("status")
        check("P3-1 after the first acceptance a changed machine list owes the restart test only: still ACCEPTED (exit 0), no `?`, "
              "and status says so in its acceptance line",
              code == 0 and "ACCEPTED" in out and "owed: the restart test" in out and "owed: the alarm test" not in out
              and "prove it again" not in out and "Acceptance: 17 of 17 hold" in outs and "owed: the restart test" in outs,
              "restart owed", out[-600:] + " | " + outs[-400:])
        (w.base / "machine.json").write_text(before)
        code, out = accept(w, "report")
        check("P3-2 the same machine list again owes nothing", code == 0 and "owed" not in out, "nothing owed", out[-300:])
        # apply-update moves a repo: the stamp holds the fixed scripts and machine.json only, so nothing is owed
        (w.breakthrough_work / "NEW-8B").write_text("v2\n")
        git(["-C", str(w.breakthrough_work), "add", "-A"])
        git(["-C", str(w.breakthrough_work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v2"])
        git(["-C", str(w.breakthrough_work), "push", "-q", str(w.breakthrough_origin), "main"])
        cu, ou = w.fixed_cmd("apply-update")
        code, out = accept(w, "report")
        check("P3-3 a bot's code moved by apply-update leaves the acceptance as it was (no repo commit in the stamp), and apply-update "
              "ends with the automatic checks' one acceptance line",
              "UPDATED" in ou and "Acceptance: 17 of 17 hold" in ou and code == 0 and "ACCEPTED" in out and "owed" not in out
              and "prove it again" not in out, "still accepted", ou[-400:] + " | " + out[-400:])
        # the Lark plan (or the heartbeat's interval) changed: the alarm test is owed, until it is marked again
        lay = json.loads(before)
        lay["lark_plan"], lay["heartbeat_every"] = "free", 600
        (w.base / "machine.json").write_text(json.dumps(lay))
        code, out = accept(w, "report")
        owed_alarm = code == 0 and "owed: the alarm test" in out and "owed: the restart test" not in out
        code, out = accept(w, "mark", "heartbeat-alarm-sounds", "yes", "came after 15 minutes")
        check("P3-4 a changed Lark plan owes the alarm test only (never by age); marking it again clears it",
              owed_alarm and code == 0 and "owed" not in out, "alarm owed, then cleared", out[-400:])
        (w.base / "machine.json").write_text(before)
        accept(w, "mark", "heartbeat-alarm-sounds", "yes", "came after 5 minutes")
        # a changed fixed script owes the restart test; a restart that passes clears it
        (w.fixed / "accept").chmod(0o755)
        before_fixed = (w.fixed / "claude-route.json").read_text()
        (w.fixed / "claude-route.json").write_text(before_fixed + "\n")
        code, out = accept(w, "report")
        owed_restart = code == 0 and "owed: the restart test" in out and "prove it again" not in out
        accept(w, "before-restart")
        w.set_sys(boot=int(w.sys().get("boot", 1000)) + 1000)
        watcher_up(w)
        code, out = accept(w, "after-restart")
        check("P3-5 a changed fixed script owes the restart test, never `?`; a restart test that passes clears it",
              owed_restart and code == 0 and "owed" not in out, "restart owed, then cleared", out[-400:])
        (w.fixed / "claude-route.json").write_text(before_fixed)
        cs, outs = w.fixed_cmd("status", "--json")
        try:
            v = json.loads(outs.strip().splitlines()[0])
        except (ValueError, IndexError):
            v = {}
        names = {m.get("name"): m for m in v.get("machines", [])}
        check("P3-6 status --json is one JSON line: each machine with its state, the heartbeat, the acceptance and the backup's read-back",
              set(names) == {"ZZ Test Shop pipe", "ZZ lark watcher", "Backup"} and all(m.get("state") in ("running", "idle", "failed", "paused")
              for m in names.values()) and names["Backup"]["state"] == "idle" and names["Backup"].get("last_good")
              and v.get("acceptance", {}).get("holds") == 17 and "Acceptance:" in v.get("acceptance", {}).get("line", "")
              and v.get("heartbeat") is not None and (v.get("backup_read_back") or {}).get("machine") == "Backup"
              and len(outs.strip().splitlines()) == 1, "%d machines" % len(names), outs[-800:])
        cs, outs = w.fixed_cmd("status")
        check("P3-7 status prints the acceptance line and the backup's last read-back",
              "Acceptance: 17 of 17 hold" in outs and "Backup's last read-back: 2026-11-19" in outs, "two lines", outs[-500:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_before_restart_clears(server):
    """B2: before-restart clears the restart line, so only a restart after it passes; a note from an earlier install is refused."""
    w, code, out = accepted_world(server)
    try:
        code, out = accept(w, "before-restart")
        r = results(w)["checks"].get("bots-start-after-restart")
        check("R8b-2i before-restart clears bots-start-after-restart: after the first acceptance the restart test is owed, shown, never blocking",
              r is None and code == 0 and "bots-start-after-restart" in out and "still owed" in out and "owed: the restart test" in out,
              "owed", "%s | %s" % (r, out[-500:]))
        code, out = accept(w, "after-restart")
        r = results(w)["checks"].get("bots-start-after-restart") or {}
        check("R8b-2j with no restart since that note, after-restart fails the line", not r.get("ok") and "not restarted" in r.get("why", ""),
              r.get("why"), str(r))
        res = results(w)
        res["before_restart"].pop("version", None)
        (w.base / "state" / "acceptance.json").write_text(json.dumps(res))
        w.set_sys(boot=int(w.sys().get("boot", 1000)) + 1000)
        code, out = accept(w, "after-restart")
        check("R8b-2k a before-restart note made on an earlier install is refused: note again, then restart",
              code == 2 and "earlier install" in out and "before-restart" in out, "exit 2", out[-300:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_starting(server):
    """B5 (R8J-F5): right after a boot, a machine that has not written its status yet is starting, not failed."""
    w = built_world(server)
    try:
        install_keys(w)
        hstate = w.bot_home / "state" / "heartbeat-state.json"
        w.set_sys(boot=int(time.time()) - 40)

        def row():
            rows = list(w.health_rows().values())
            f = (rows[0] if rows else {}).get("fields", rows[0] if rows else {})
            text = lambda v: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)  # noqa: E731
            return text(f.get("Running") or ""), text(f.get("Stopped") or "")

        code, out, hb = beat(w)
        run1, stop1 = row()
        check("R8b-5a the first beats after a boot list a machine that has not started yet as 'starting' in Running, never failed in Stopped",
              "ZZ lark watcher (starting)" in run1 and "ZZ lark watcher" not in stop1 and ["ZZ lark watcher", "starting", None] in hb.get("machines", []),
              "Running: %r" % run1, "Running %r | Stopped %r | %s" % (run1, stop1, hb.get("machines")))
        st = json.loads(hstate.read_text())
        st["first_beat_since_boot"] = iso_ago(600)
        hstate.write_text(json.dumps(st))
        code, out, hb = beat(w)
        run2, stop2 = row()
        check("R8b-5b once its first chance has passed (3 minutes after the first beat since the boot), it reads failed in Stopped",
              "ZZ lark watcher: failed (exit 2)" in stop2 and "starting" not in run2, "Stopped: %r" % stop2, "Running %r | Stopped %r" % (run2, stop2))
        w.set_sys(boot=int(time.time()) - 20)
        watcher_up(w, "parked", reason="the owner is not paired with the Watcher bot yet", exit_code=2, next="pair")
        code, out, hb = beat(w)
        run3, stop3 = row()
        check("R8b-5c a machine that has written its status since the boot and says parked is stopped at once, not starting "
              "(round 8c: named parked, with its reason)",
              "ZZ lark watcher: parked (exit 2): the owner is not paired with the Watcher bot yet" in stop3 and "starting" not in run3,
              "Stopped: %r" % stop3, "Running %r | Stopped %r" % (run3, stop3))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_status_stale(server):
    """B7 (R8J-F13): status says how old the last beat is, and never OK past twice the interval."""
    w = built_world(server)
    try:
        install_keys(w)
        beat(w)
        code, out = w.fixed_cmd("status")
        line = [x for x in out.splitlines() if x.startswith("Last beat:")]
        fresh_ok = line and " ago, " in line[0] and "STALE" not in line[0]
        hbp = w.bot_home / "state" / "heartbeat.json"
        hb = json.loads(hbp.read_text())
        hb["at"] = iso_ago(300)
        hbp.write_text(json.dumps(hb))
        code, out = w.fixed_cmd("status")
        line2 = [x for x in out.splitlines() if x.startswith("Last beat:")]
        check("R8b-7a status gives the last beat's age; past twice the interval it says STALE, never OK, and exits 6",
              fresh_ok and line2 and "STALE" in line2[0] and "5 minutes ago" in line2[0] and ", OK" not in line2[0] and code == 6,
              line2[0] if line2 else "", "%s | %s | exit %s" % (line, line2, code))
        # N3 (8c F3): on the free plan (beat every 600 s, alarm at + 15 minutes) status says STALE once the alarm would
        # have rung, not only past twice the interval (20 minutes); before it, it still says the beat's state.
        lp = w.base / "machine.json"
        lay = json.loads(lp.read_text())
        lay.update(lark_plan="free", heartbeat_every=600, alarm_after_minutes=15)
        lp.write_text(json.dumps(lay))
        hb["at"] = iso_ago(17 * 60)
        hbp.write_text(json.dumps(hb))
        code, out = w.fixed_cmd("status")
        line3 = [x for x in out.splitlines() if x.startswith("Last beat:")]
        hb["at"] = iso_ago(10 * 60)
        hbp.write_text(json.dumps(hb))
        code4, out4 = w.fixed_cmd("status")
        line4 = [x for x in out4.splitlines() if x.startswith("Last beat:")]
        check("N3 (8c F3) free plan: 17 minutes after the last beat status says STALE (the alarm rang at 15), exit 6; at 10 minutes "
              "it does not", line3 and "STALE" in line3[0] and "the alarm rings 15 minutes after the last beat" in line3[0]
              and code == 6 and line4 and "STALE" not in line4[0],
              line3[0] if line3 else "", "%s | %s | exit %s" % (line3, line4, code))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_start_words(server):
    """B7: on the company computer the Watcher's, a Gate bot's and the Remote Port's NOT STARTED Next is bcos-fixed resume."""
    w = built_world(server)
    try:
        fixed = str(w.fixed / "bcos-fixed")
        code, out = run([sys.executable, str(SKILL / "scripts" / "watcher" / "watcher.py"), "status", "--home", str(w.watcher_home)], w.env)
        # N5 (8c F5): nothing paused it, so no resume: status again, then restart; once paused, resume
        ok_w = code == 2 and "NOT STARTED" in out and ("sudo %s restart 'ZZ lark watcher'" % fixed) in out and "resume" not in out \
            and "prepare-schedule's lines" not in out
        w.fixed_cmd("pause", "ZZ lark watcher")
        code_p, out_p = run([sys.executable, str(SKILL / "scripts" / "watcher" / "watcher.py"), "status", "--home", str(w.watcher_home)], w.env)
        w.fixed_cmd("resume", "ZZ lark watcher")
        ok_p = ("Next: on the company computer: sudo %s resume 'ZZ lark watcher'" % fixed) in out_p
        check("N5 (8c F5) a machine not in paused.json is never told to resume (status again, then restart); a paused one is",
              ok_w and ok_p, "restart, then resume once paused", "%s || %s" % (out[-300:], out_p[-300:]))
        others = []
        for script, folder in (("gate_bot.py", "gate-bot"), ("remote_port.py", "remote-port")):
            home = w.tmp / ("start-words-%s" % folder)
            home.mkdir()
            (home / "config.json").write_text(json.dumps({"security_bin": str(w.fixed / "keyfile-security"), "name": "ZZ", "machine": "ZZ Office Mac"}))
            c, o = run([sys.executable, str(SKILL / "scripts" / folder / script), "status", "--home", str(home)], w.env)
            others.append((script, c, o))
        ok_o = all(c == 2 and "NOT STARTED" in o and ("on the company computer: sudo %s" % fixed) in o and "prepare-schedule's lines" not in o
                   for _s, c, o in others)
        check("R8b-7b on the company computer, watcher.py, gate_bot.py and remote_port.py status name bcos-fixed, not prepare-schedule",
              ok_w and ok_o, "three Next lines", "%s | %s" % (out[-300:], [(s, c, o[-200:]) for s, c, o in others]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_docs():
    """B6, rewritten for computer layout Q4: step 7 is the Tailscale app (the steps that took the app off are gone, and a
    tailscaled already there is removed); the upgrade note's Screen Sharing line and Tailscale line."""
    setup = REFS[0].read_text()
    step7 = setup.split("7. **Tailscale", 1)[1].split("\n8. ", 1)[0]
    up = setup.split("**A computer installed by an older version of the kit**", 1)[1].split("\nThen the two clones", 1)[0]
    musts = {
        # replaces "quit it", "its VPN configuration removed", "its network extension removed", "the shim", "then restart":
        # those steps took the app off; now the app is what goes on
        "step 7 no longer takes the app off (no quit, VPN configuration, extension, shim steps)":
            not re.search(r"(?i)quit tailscale|delete configuration|systemextensionsctl|/usr/local/bin/tailscale", step7),
        "step 7: the app, App Store or standalone, signed in to the company's tailnet": re.search(r"(?i)App Store", step7) is not None
            and re.search(r"(?i)standalone", step7) is not None and "tailnet" in step7,
        "step 7: the app updates itself (the reason it was chosen)": re.search(r"(?i)updates itself", step7) is not None,
        "step 7: the app runs only while someone is logged in at the screen, and Part 6 says who": re.search(r"(?i)logged in at the screen", step7)
            is not None and "Part 6" in step7,
        # replaces "said for a computer that already has the app": now said for a computer that already has tailscaled
        "step 7: never both; a computer that already runs tailscaled removes it in one line": re.search(r"(?i)never both", step7) is not None
            and re.search(r"(?i)already runs the open-source `tailscaled`, remove it", step7) is not None
            and not re.search(r"(?i)a computer that already has the Tailscale app", setup),
        "Part 2 upgrade: Screen Sharing stays at Administrators until set to the maintenance account alone":
            "Screen Sharing" in up and "Administrators" in up and "maintenance account alone" in up,
        # replaces the :84 line "the Tailscale app beside tailscaled: take it off": now tailscaled goes, the app comes
        "Part 2 upgrade: a computer running tailscaled moves to the app, as step 7 says": re.search(r"(?i)tailscaled", up) is not None
            and "Part 1, step 7" in up and not re.search(r"(?i)beside `tailscaled`", up),
        "Part 2 upgrade: results proved on an earlier install are asked again": "proved on an earlier install" in up,
    }
    check("R8b-6a the setup file's step 7 is the Tailscale app on the tailnet (tailscaled removed if there), and the upgrade note "
          "names Screen Sharing and the move to the app", all(musts.values()), "all %d points" % len(musts), str([k for k, v in musts.items() if not v]))


def r8b_no_outside_paths():
    """B7: the dev tests read their fixtures from the repo only, never a path outside it."""
    me = Path(__file__).read_text()
    outside = ["side-session" + "-notes", "expanduser(" + '"~', "Application " + "Support/Claude"]
    found = [x for x in outside if x in me]
    check("R8b-7c dev/company-computer-accept.py reads no path outside the repo (the rate_limit_event sample is the dev fixture)",
          not found and RATE_SAMPLE.is_relative_to(REPO), "none", str(found))


def r8b_backup_scopes(server):
    """B9 (Q17 re-ruled): the backup's last-run.json scopes_checked false puts one line in Note; true, or no key, says nothing."""
    w = built_world(server)
    try:
        install_keys(w)
        local = w.tmp / "backups-local"
        local.mkdir()
        cfgp = w.backup_home / "backup-config.json"
        cfg = json.loads(cfgp.read_text())
        cfg["local"] = str(local)
        cfgp.write_text(json.dumps(cfg))

        def note_after(fixture=None, change=None):
            last = json.loads((FIX / fixture).read_text()) if fixture else None
            if last is not None and change:
                last.update(change)
            if last is None:
                (local / "last-run.json").unlink(missing_ok=True)
            else:
                (local / "last-run.json").write_text(json.dumps(last))
            code, out, hb = beat(w)
            row = list(w.health_rows().values())[0]
            f = row.get("fields", row)
            return code, str(f.get("Note") or ""), hb

        code, note, hb = note_after("last-run-scopes-not-checked.json")
        want = "backup scopes not checked last night (scopes not checked: Lark's scope list came back empty, nothing was judged)"
        check("R8b-9a a last run with scopes_checked false puts one Note line with the run's own sentence (kept to one Note part), "
              "and the beat needs a look", note == want and want in hb.get("problems", []) and code == 6,
              note, "exit %s | %r | %s" % (code, note, hb.get("problems")))
        code, note, hb = note_after("last-run-scopes-not-checked.json", {"scopes_checked": True,
                                                                          "scopes": "scopes checked: the app holds all of its 5 read scopes and nothing else"})
        c_true = "scopes" not in note
        code, note2, hb = note_after("last-run-before-8b.json")
        c_old = "scopes" not in note2
        code, note3, hb = note_after("last-run-scopes-not-checked.json", {"scopes_checked": None})
        c_none = "scopes" not in note3
        code, note4, hb = note_after(None)
        c_missing = "scopes" not in note4
        code, note5, hb = note_after("last-run-scopes-not-checked.json", {
            "result": "FAILED: the backup app holds a scope outside its 5 read scopes (base:record:update); nothing was read",
            "scopes": "scopes refused: the app holds base:record:update, outside its 5 read scopes"})
        check("R8b-9c alarm once: a failed run with scopes_checked false (refused for an extra scope) writes no scopes line; the "
              "failed backup alarms on its own", "scopes" not in note5, "quiet", repr(note5))
        check("R8b-9b scopes_checked true says nothing, and so do a last-run.json without the key (before 8b), a null and no file",
              c_true and c_old and c_none and c_missing, "four quiet beats", str([note, note2, note3, note4]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8b_lark_plan(server):
    """B10: the free plan's heartbeat every 600 seconds, a paid plan's every 60, --heartbeat-every over either, no plan refused."""
    def kit_for(*extra):
        w = World(server)
        code, out = w.init(*extra)
        if code == 0:
            w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                    "--token-url", server.url)
            code, out = w.kitpy("write-install", "--kit", str(w.kit))
        return w, code, out

    def plist_every(w):
        with open(w.kit / "LaunchDaemons" / "com.breakthrough-company-os.heartbeat.plist", "rb") as fh:
            return plistlib.load(fh).get("StartInterval")

    worlds = []
    try:
        w, code, out = kit_for("--lark-plan", "free")
        worlds.append(w)
        free = (code, plist_every(w) if code == 0 else None, w.layout(installed=False).get("alarm_after_minutes"), out)
        w, code, out = kit_for("--lark-plan", "paid")
        worlds.append(w)
        paid = (code, plist_every(w) if code == 0 else None, w.layout(installed=False).get("alarm_after_minutes"), out)
        w, code, out = kit_for("--lark-plan", "free", "--heartbeat-every", "300")
        worlds.append(w)
        both = (code, plist_every(w) if code == 0 else None)
        check("R8b-10a the free plan writes a heartbeat every 600 seconds (alarm + 15 minutes), a paid one every 60 (+ 5), "
              "and an explicit --heartbeat-every wins over the plan",
              free[:3] == (0, 600, 15) and "Last beat + 15 minutes" in free[3] and paid[:3] == (0, 60, 5) and both == (0, 300),
              "600, 60, 300", "%s | %s | %s" % (free, paid, both))
        w = World(server)
        worlds.append(w)
        code, out = run([sys.executable, str(KITPY), "init", "--kit", str(w.kit), "--computer", "ZZ Office Mac", "--root", str(w.root),
                         "--bin-dir", str(w.bin), "--cos-checkout", str(w.cos), "--msb-checkout", str(w.msb),
                         "--claude-bin", "c", "--node-bin", "n", "--lark-bin", "l"], w.env)
        check("R8b-10b init with no --lark-plan is refused, names the two plans and writes no kit",
              code == 2 and "--lark-plan free or --lark-plan paid" in out and not (w.kit / "machine.json").exists(), "exit 2", out[-300:])
        # a kit from before 8b (no plan): write-install refuses with the whole set-heartbeat line; set-heartbeat --lark-plan mends it
        w = worlds[1]
        lay = json.loads((w.kit / "machine.json").read_text())
        lay.pop("lark_plan", None)
        lay.pop("alarm_after_minutes", None)
        (w.kit / "machine.json").write_text(json.dumps(lay))
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        refused = code == 2 and "does not know the company's Lark plan" in out and "set-heartbeat --kit" in out and "--app-id cli_HEART" in out
        code2, out2 = w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                              "--lark-plan", "free")
        code3, out3 = w.kitpy("write-install", "--kit", str(w.kit))
        check("R8b-10c a kit that does not know its plan (made before 8b) is refused by write-install, naming the set-heartbeat line; "
              "set-heartbeat --lark-plan free then brings 600 seconds",
              refused and code2 == 0 and code3 == 0 and plist_every(w) == 600, "refused, then 600",
              "%s | %s | %s %s" % (out[-300:], out2[-200:], code3, out3[-200:]))
        # accept's alarm words follow the kit
        w = worlds[0]
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        (w.root / "etc").mkdir(exist_ok=True)
        code, out = accept(w, "stop-heartbeat")
        check("R8b-10d accept stop-heartbeat says the alarm comes about 15 minutes after the last beat on the free plan",
              "about 15 minutes after the last beat" in out and "600 seconds on the Lark free plan" in out, "15 minutes", out[-400:])
    finally:
        for w in worlds:
            shutil.rmtree(w.tmp, ignore_errors=True)
    src = KITPY.read_text()
    setup = REFS[0].read_text()
    p2 = setup.split("## Part 2", 1)[1].split("\n## ", 1)[0]
    p5 = setup.split("## Part 5", 1)[1].split("\n## ", 1)[0]
    musts = {
        "the ruling in the code, its basis beside it": '"free_plan": 600' in src and "MASTER RULES HERE" not in src and "1,650" in src and "50,000" in src,
        "Part 2: --lark-plan in init's line, required": "--lark-plan free|paid" in p2 and "required" in p2,
        "Part 2: the ruling replaces the placeholder (600 free, 60 paid, the measured figure)": "[the free plan" not in setup
            and "every 600 seconds" in p2 and "every 60 seconds" in p2 and "50,000" in p2 and "1.15" in p2,
        "Part 5: Last beat + 15 minutes free, + 5 minutes paid": "15 minutes after it on the free plan, 5 minutes on a paid plan" in p5,
        "Part 2 upgrade: an old kit is refused until set-heartbeat --lark-plan": "--lark-plan free` or `--lark-plan paid`" in p2
            and "A kit made by an older version" in p2,
    }
    check("R8b-10e the ruling and its basis in company_computer.py; the setup file's Part 2 and Part 5 say it (B10)",
          all(musts.values()), "all %d points" % len(musts), str([k for k, v in musts.items() if not v]))


def part_8b(server):
    for f in (r8b_restart_line, r8b_expiry, r8b_before_restart_clears, r8b_starting, r8b_status_stale, r8b_start_words, r8b_docs,
              r8b_no_outside_paths, r8b_backup_scopes, r8b_lark_plan):
        try:
            f(server) if f.__code__.co_argcount else f()
        except Exception as exc:  # a broken world is a failed check, never a traceback that hides the rest
            import traceback
            fail("%s did not finish" % f.__name__, "%s: %s | %s" % (exc.__class__.__name__, exc, traceback.format_exc().splitlines()[-3:]))



# [round 8c: what the round 8b live run found (R8bJ-F1 to F8)]

HB_LABEL = "com.breakthrough-company-os.heartbeat"


def set_installed(w, **k):
    """Change the installed machine.json (the kit's interval, say) as the kit would have written it."""
    lay = json.loads((w.base / "machine.json").read_text())
    lay.update(k)
    (w.base / "machine.json").write_text(json.dumps(lay))


def hb_kicks(w):
    return [c["args"] for c in w.sys_calls("launchctl") if c["args"][:1] == ["kickstart"] and c["args"][-1] == "system/" + HB_LABEL]


def bodies(w):
    p = Path(str(w.lark_calls) + ".bodies")
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [f for b in rows for f in ((b.get("create_records") or []) + list((b.get("update_records") or {}).values()))]


def r8c_probe_beat(server):
    """C1 (R8bJ-F1): login-probe asks the heartbeat for one beat and waits for it, so accept's usage line holds right
    after it on either plan; the beat that does not come in time, and a stopped heartbeat, are said honestly."""
    w = built_world(server)
    try:
        install_keys(w)
        set_installed(w, heartbeat_every=600, lark_plan="free")  # the free plan: a beat every 600 seconds
        beat(w)  # the row exists, carrying no reading
        w.set_claude(rate_limit_event=sample_line())
        w.set_sys(kickstart_runs={HB_LABEL: [str(w.fixed / "heartbeat")]})  # launchd starts the heartbeat when asked
        code, out = w.fixed_cmd("login-probe")
        kicks = hb_kicks(w)
        check("R8c-1a login-probe asks the heartbeat for one beat (kickstart without -k: never a second heartbeat) and says which "
              "beat copied its reading into Machine Health",
              code == 0 and kicks == [["kickstart", "system/" + HB_LABEL]] and "copied into Machine Health by the beat at" in out,
              out.strip().splitlines()[-1], "exit %s, kicks %s | %s" % (code, kicks, out[-500:]))
        code2, out2 = accept(w, "run")
        res = results(w)["checks"]["usage-reaches-machine-health"]
        check("R8c-1b accept run straight after login-probe passes usage-reaches-machine-health on the free plan (no 600 second wait)",
              res["ok"], res["why"], "%s | %s" % (res, out[-300:]))
        w.set_sys(kickstart_runs={})  # the beat does not come
        code, out = w.fixed_cmd("login-probe")
        check("R8c-1c a beat that does not come in time is said, never FAILED: the next beat, within the kit's interval, carries it",
              code == 0 and "not in Machine Health yet" in out and "Next: the next beat, within 600 seconds, will carry it; then sudo" in out
              and "accept run" in out and "FAILED" not in out and len(hb_kicks(w)) == 2, out.strip().splitlines()[-1],
              "exit %s | %s" % (code, out[-500:]))
        code2, out2 = accept(w, "run")
        res = results(w)["checks"]["usage-reaches-machine-health"]
        check("R8c-1d accept's own words for a reading newer than the last beat: the next beat, within the kit's interval, then accept "
              "run again (never 'a minute')", not res["ok"] and "the next beat, within 600 seconds (this computer beats every 600 seconds)"
              in res["why"], res["why"], str(res))
        accept(w, "stop-heartbeat")
        n = len(hb_kicks(w))
        code, out = w.fixed_cmd("login-probe")
        check("R8c-1e with the heartbeat stopped, login-probe asks for no beat and says why, with start-heartbeat as its Next",
              code == 0 and len(hb_kicks(w)) == n and "the heartbeat is stopped (it was stopped by accept stop-heartbeat at" in out
              and "start-heartbeat" in out and "FAILED" not in out, out.strip().splitlines()[-1], "exit %s | %s" % (code, out[-500:]))
        setup = REFS[0].read_text()
        part7 = setup.split("## Part 7.", 1)[1]
        acc = (FIXED / "accept").read_text()
        kit = KITPY.read_text()
        musts = {
            "Part 7 no longer promises a minute": "a minute later the heartbeat has copied it" not in setup,
            "Part 7 says login-probe asks for one beat and waits": "asks the heartbeat for one beat and waits for it" in part7
                and "copied into Machine Health by the beat at" in part7,
            "Part 7 says the not in time case and the free plan's 600 seconds": "600 seconds on the free plan" in part7,
            "accept never says wait a minute": "wait a minute" not in acc,
            "install's printed chain still ends login-probe, self-check, accept run (true now that login-probe waits)":
                "bcos-fixed login-probe && sudo %s/bcos-fixed self-check && sudo %s/accept run" in kit,
        }
        check("R8c-1f the setup file, accept and the install's Next say what is true on either plan", all(musts.values()),
              "all %d" % len(musts), str([k for k, v in musts.items() if not v]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8c_extra_beat(server):
    """C2 (R8bJ-F2): while a machine reads starting, one more beat as soon as the first chance is over (once per boot);
    a parked machine never reads starting."""
    w = built_world(server)
    try:
        install_keys(w)
        set_installed(w, heartbeat_every=600, lark_plan="free")
        w.set_sys(boot=int(time.time()) - 40)
        n0 = len(bodies(w))
        code, out, hb = beat(w)
        wrote = bodies(w)[n0:]
        first, last = (wrote[0] if wrote else {}), (wrote[-1] if wrote else {})
        sleeps = [c["args"] for c in w.sys_calls("sleep")]
        check("R8c-2a on the free plan, a boot's 'starting' row is followed by one more beat at the end of the first chance (3 "
              "minutes), which judges the machine: no '(starting)' left standing for 600 seconds",
              len(wrote) == 2 and "ZZ lark watcher (starting)" in str(first.get("Running")) and
              "(starting)" not in str(last.get("Running")) and "ZZ lark watcher: failed (exit 2)" in str(last.get("Stopped"))
              and "one more beat at the end of its first chance" in out and sleeps and 170 <= int(sleeps[-1][0]) <= 181,
              "2 writes, slept %s" % (sleeps[-1:]), "%d writes %s | sleeps %s | %s" % (len(wrote), wrote, sleeps, out[-400:]))
        n1 = len(bodies(w))
        code, out, hb = beat(w)
        check("R8c-2b at most one extra beat a boot: the next beat of the same boot writes once", len(bodies(w)) - n1 == 1,
              "1 write", "%d writes | %s" % (len(bodies(w)) - n1, out[-300:]))
        set_installed(w, heartbeat_every=60, lark_plan="paid")
        w.set_sys(boot=int(time.time()) - 30)
        n2 = len(bodies(w))
        code, out, hb = beat(w)
        check("R8c-2c on the paid plan the regular beats (every 60 seconds) end the first chance themselves: no extra beat",
              len(bodies(w)) - n2 == 1 and "ZZ lark watcher (starting)" in str(bodies(w)[-1].get("Running")), "1 write",
              "%d writes | %s" % (len(bodies(w)) - n2, out[-300:]))
        # a park record from before this boot: its status was not written since the boot, and it still says parked
        w.set_sys(boot=int(time.time()) - 20)
        watcher_up(w, "parked", reason="config.json is missing keychain_account", exit_code=2, next="configure it again")
        old = time.time() - 3600
        os.utime(w.watcher_home / "state" / "status.json", (old, old))
        code, out, hb = beat(w)
        f = bodies(w)[-1]
        check("R8c-2d a parked machine never reads '(starting)', even right after a boot: Stopped, with its park reason",
              "(starting)" not in str(f.get("Running")) and
              "ZZ lark watcher: parked (exit 2): config.json is missing keychain_account" in str(f.get("Stopped")),
              str(f.get("Stopped")), "Running %r | Stopped %r" % (f.get("Running"), f.get("Stopped")))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8c_self_check(server):
    """C3 (R8bJ-F3): self-check reads each machine's own status too; a parked one makes it say so and exit non-zero."""
    w = built_world(server)
    try:
        install_keys(w)
        lay = json.loads((w.base / "machine.json").read_text())
        for m in lay["machines"]:
            if m["kind"] in ("watcher", "pipe"):  # their configuration checks pass, as the Support bot's did on hcos-cc
                m["check"] = [sys.executable, "-c", "print('OK: the configuration holds')"]
        (w.base / "machine.json").write_text(json.dumps(lay))
        watcher_up(w)
        code0, out0 = w.fixed_cmd("self-check")
        watcher_up(w, "parked", reason="config.json is missing keychain_account", exit_code=2,
                   next="sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed resume 'ZZ lark watcher' (then status again)")
        code, out = w.fixed_cmd("self-check")
        check("R8c-3a self-check with a parked machine: x with its own status's reason, exit 6, never 'everything holds', and a "
              "restart or resume Next",
              code0 == 0 and code == 6 and "x ZZ lark watcher: parked by its own status: FAILED: config.json is missing keychain_account. "
              "(exit 2)" in out and "everything holds" not in out and "its Next: sudo" in out and
              "restart \"ZZ lark watcher\"" in out and "resume \"ZZ lark watcher\"" in out,
              out.strip().splitlines()[-1], "before %s %s | after %s %s" % (code0, out0[-200:], code, out[-700:]))
        # N4 (8c F4): the live shape, a parked bot whose own check also fails with nothing on stdout: it is counted once,
        # and its check line carries the check's stderr, never an empty tail.
        lay = json.loads((w.base / "machine.json").read_text())
        for m in lay["machines"]:
            if m["kind"] == "watcher":
                m["check"] = [sys.executable, "-c", "import sys; sys.stderr.write('FAILED: the daemon is parked.\\n'); sys.exit(1)"]
        (w.base / "machine.json").write_text(json.dumps(lay))
        code5, out5 = w.fixed_cmd("self-check")
        check("N4 (8c F4) one parked bot whose check fails too: counted once ('1 thing(s)'), and no check line ends empty",
              code5 == 6 and "SELF-CHECK: 1 thing(s) need a look" in out5 and "x ZZ lark watcher: exit 1: FAILED: the daemon is parked." in out5
              and not any(x.rstrip() != x for x in out5.splitlines() if ": exit " in x),
              out5.strip().splitlines()[-1], out5[-700:])
        both = [m for m in ("accept", "heartbeat", "bcos-fixed") if "C.own_status(" in (FIXED / m).read_text()]
        check("R8c-3b one shared reading of a machine's own status (bcos_common.own_status) for accept, the heartbeat and self-check",
              both == ["accept", "heartbeat", "bcos-fixed"] and "C.as_user(lay, lay[\"users\"][\"bot\"], m[\"status\"]" not in (FIXED / "accept").read_text(),
              "all three", str(both))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8c_backup_reason(server):
    """C5 (R8bJ-F8): a failed backup's Stopped words carry its last run's reason, cut, and never a secret shaped word."""
    w = built_world(server)
    try:
        install_keys(w)
        local = w.tmp / "backups-local"
        local.mkdir()
        cfgp = w.backup_home / "backup-config.json"
        cfg = json.loads(cfgp.read_text())
        cfg["local"] = str(local)
        cfgp.write_text(json.dumps(cfg))
        (w.backup_home / "backup" / "status.out").write_text("FAILED: the last run failed.")
        # past the first chance after the boot (a backup writes no status.json, so it would read starting until then)
        hstate = w.bot_home / "state" / "heartbeat-state.json"
        st = json.loads(hstate.read_text()) if hstate.exists() else {}
        st.update(boot=int(w.sys().get("boot", 1000)), first_beat_since_boot=iso_ago(600))
        hstate.parent.mkdir(parents=True, exist_ok=True)
        hstate.write_text(json.dumps(st))

        def stopped(message, result="failed"):
            # my-second-brain's own shape (backup.py write_last): the bare word in `result`, the sentence in `message`
            (local / "last-run.json").write_text(json.dumps({"last_run": iso_ago(60), "result": result, "message": message,
                                                              "next": "fix it, then run it again", "scopes_checked": False,
                                                              "scopes": "scopes refused: the app holds base:record:update"}))
            beat(w)
            return str(bodies(w)[-1].get("Stopped") or "")

        refused = ("FAILED: the backup refused to run: its app cli_zz00000000000002 holds base:record:update, outside its 5 read scopes "
                   "(backup_scopes, Plan Q17). Nothing was read.")
        s1 = stopped(refused)
        line = [x for x in s1.splitlines() if x.startswith("Backup:")]
        why = line[0].split("failed (exit 1): ", 1)[1] if line and "failed (exit 1): " in line[0] else ""
        check("R8c-5a a backup refused for an extra scope: 'Backup: failed (exit 1): <its reason>', the first sentence cut to about 100 "
              "characters", why.startswith("the backup refused to run: its app cli_zz00000000000002 holds base:record:update")
              and why.endswith("…") and len(why) <= 103 and "Nothing was read" not in why, line[0] if line else s1, s1)
        secret = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        s2 = stopped("FAILED: the backup could not use %s as its key; nothing was read." % secret)
        check("R8c-5b the cut never keeps a word shaped like an App Secret (the backup's sentence never holds one; kept so here)",
              secret not in s2 and "[hidden]" in s2 and "Backup: failed (exit 1): the backup could not use [hidden] as its key" in s2,
              s2, s2)
        s3 = stopped("BACKED UP: backup 2026-11-23_164319, both read back", result="ok")
        check("R8c-5c a failed status whose last run did not fail says no run reason (it would not be this failure's)",
              "Backup: failed (exit 1)" in s3.splitlines() and "BACKED UP" not in s3, s3, s3)
        s4 = stopped("FAILED: the backup refused to run: its app holds base:record:update. Nothing was read.")
        check("N1 (8c F1) the reason comes from last-run.json `message`, as my-second-brain writes it: never the bare word in `result`",
              "Backup: failed (exit 1): the backup refused to run: its app holds base:record:update" in s4
              and "failed (exit 1): failed" not in s4, s4, s4)
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8c_backup_rerun(server):
    """C7 (R8bJ-F7): the backup's plist carries MSB_BACKUP_RERUN, the line that reruns it the way launchd runs it, with the
    installed fixed path and the kit's machine name; a backup added before round 8c gets it at write-install."""
    w = built_world(server)
    try:
        want = "sudo %s restart 'Backup'" % (w.fixed / "bcos-fixed")
        lay = w.layout()
        b = [m for m in lay["machines"] if m["kind"] == "backup"][0]
        with open(w.root / "Library" / "LaunchDaemons" / ("%s.plist" % b["label"]), "rb") as fh:
            env = plistlib.load(fh).get("EnvironmentVariables") or {}
        check("R8c-7a the installed backup plist's environment carries exactly MSB_BACKUP_RERUN, with the installed fixed path and the "
              "kit's name for the backup", env.get("MSB_BACKUP_RERUN") == want and str(w.fixed) in env["MSB_BACKUP_RERUN"]
              and "MSB_BACKUP_RERUN" in env, env.get("MSB_BACKUP_RERUN"), json.dumps(env)[:400])
        others = [m for m in lay["machines"] if m["kind"] != "backup"]
        clean = True
        for m in others:
            with open(w.root / "Library" / "LaunchDaemons" / ("%s.plist" % m["label"]), "rb") as fh:
                clean &= "MSB_BACKUP_RERUN" not in (plistlib.load(fh).get("EnvironmentVariables") or {})
        kp = w.kit / "LaunchDaemons" / ("%s.plist" % b["label"])
        with open(kp, "rb") as fh:
            d = plistlib.load(fh)
        d["EnvironmentVariables"].pop("MSB_BACKUP_RERUN", None)  # a backup added before round 8c
        with open(kp, "wb") as fh:
            plistlib.dump(d, fh)
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        with open(kp, "rb") as fh:
            env2 = plistlib.load(fh).get("EnvironmentVariables") or {}
        check("R8c-7b only the backup carries it, and write-install brings a backup added before round 8c up to it",
              clean and code == 0 and env2.get("MSB_BACKUP_RERUN") == want and "Backup rerun line (MSB_BACKUP_RERUN)" in out,
              out.strip().splitlines()[0][:160], "clean %s | %s | %s" % (clean, env2.get("MSB_BACKUP_RERUN"), out[-300:]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def r8c_docs():
    """C4 (R8bJ-F4, F5, F6): Part 1 step 7.3 before and after the restart, who does steps 1 to 3; Part 5's message minutes;
    Part 3's rate_limit_event proved."""
    setup, move = (f.read_text() for f in REFS)
    part3 = setup.split("## Part 3.", 1)[1].split("## Part 4.", 1)[0]
    part5 = setup.split("## Part 5.", 1)[1].split("## Part 6.", 1)[0]
    up = setup.split("**A computer installed by an older version of the kit**", 1)[1].split("\nThen the two clones", 1)[0]
    buy = setup.split("## What to buy", 1)[1].split("\n## ", 1)[0]
    one = setup.split("\n## One desktop\n", 1)[1].split("\n## ", 1)[0] if "\n## One desktop\n" in setup else ""
    kit_tool = (SKILL / "scripts" / "company-computer" / "company_computer.py").read_text()
    musts = {
        # computer layout Q4 replaces the four step 7.3/7 pins (the app's removal, before and after its restart; who did
        # steps 1 to 3; names between macOS versions): that sub-section is gone, so these pin what stands in its place
        "7: the app's removal steps are gone ('terminated waiting to uninstall', 'after step 5's restart', 'Network Extensions')":
            "[terminated waiting to uninstall on reboot]" not in setup and "step 5's restart" not in setup
            and "Login Items & Extensions > Network Extensions" not in setup,
        "what to buy: a UPS against power cuts, since every restart needs someone on the office network": re.search(r"\bUPS\b", buy) is not None
            and "office network" in buy,
        "what to buy: macOS updates only download, installed when someone is at the office (an update restarts it)":
            re.search(r"(?i)download", buy) is not None and re.search(r"(?i)someone is at the office", buy) is not None
            and re.search(r"(?i)update restarts", buy) is not None,
        "One desktop: a section of its own": bool(one),
        "One desktop: the Super Admin stays the Chief; a Lead means the second desktop": re.search(r"(?i)Super Admin stays the Chief", one) is not None
            and re.search(r"(?i)second desktop", one) is not None,
        "One desktop: the weaker separation said (Homebrew node and claude, install source, home readable)": "Homebrew" in one
            and "node" in one and "claude" in one and re.search(r"(?i)install source", one) is not None and re.search(r"(?i)home folder", one) is not None,
        "One desktop: chmod go-rx on the Chief's home is a step done by hand, checked afterwards with self-check, and not in install.sh":
            "chmod go-rx" in one and "self-check" in one and re.search(r"(?i)no script does this step", one) is not None and "go-rx" not in kit_tool,
        "One desktop: after a restart the Chief logs in at the screen, not the maintenance account": re.search(
            r"(?i)the Chief logs in at the screen", one) is not None and "LaunchAgent" in one,
        "One desktop: Screen Sharing lets in the maintenance account and the Chief; Remote Login stays maintenance alone":
            re.search(r"(?i)Screen Sharing[^\n]*maintenance account and the Chief", one) is not None and "remote-login-on" in one,
        "One desktop: the Chief's way in is Screen Sharing only, said plainly": re.search(r"(?i)Screen Sharing only", one) is not None,
        "One desktop: two Machine Registry names on the one Mac": re.search(r"(?i)two names", one) is not None and "Machine Registry" in one,
        "Part 5: the message names the same minutes as the trigger": "message names the same minutes" in part5 and "15 minutes too" in part5,
        "Part 2 upgrade: the message changes with the trigger": "its message to say 15 minutes" in up,
        "Part 3: no 'not yet proven', proved in round 8 and 8b (66.0%)": "not yet proven" not in part3 and "seen in live tests" in part3 and "66.0%" in part3,
        # computer layout: on one desktop the Chief's own WhatsApp Watcher shares the Mac, so the acceptance line says what it reads
        "accept: no-whatsapp-watcher says it reads only what this kit installed": re.search(
            r'\("no-whatsapp-watcher", "no WhatsApp Watcher is installed by this kit"\)', (FIXED / "accept").read_text()) is not None,
        "move-a-machine: on one desktop the old computer is the same Mac": "One desktop" in move and re.search(r"(?i)same Mac", move) is not None,
    }
    check("R8c-4a the setup file: Part 5's message, Part 3 proved, UPS and updates, the One desktop section; the accept line "
          "and move-a-machine fit one desktop",
          all(musts.values()), "all %d" % len(musts), str([k for k, v in musts.items() if not v]))


def part_8c(server):
    for f in (r8c_probe_beat, r8c_extra_beat, r8c_self_check, r8c_backup_reason, r8c_backup_rerun, r8c_docs):
        try:
            f(server) if f.__code__.co_argcount else f()
        except Exception as exc:  # a broken world is a failed check, never a traceback that hides the rest
            import traceback
            fail("%s did not finish" % f.__name__, "%s: %s | %s" % (exc.__class__.__name__, exc, traceback.format_exc().splitlines()[-3:]))


# [pre-release: the install's own finish, the fixed scripts on update, desktop only, the backup's log folders, doors]

def all_keys(w):
    """Every key the kit's list names (show), installed, but the API key switch's (only for that switch)."""
    code, out = w.kitpy("show", "--kit", str(w.kit))
    for line in out.splitlines():
        m = re.match(r"^\s*key: (\S+) / (\S+) \((.*)\)$", line)
        if not m or m.group(3).startswith("only if"):
            continue
        val = SETUP_TOKEN if (m.group(1), m.group(2)) == ("claude", "setup-token") else SECRET
        code, o = w.fixed_cmd("install-key", "--service", m.group(1), "--account", m.group(2), stdin=val + "\n")
        if code != 0:
            raise RuntimeError("install-key %s/%s: %s" % (m.group(1), m.group(2), o))


def pre_install_tail(server):
    w = built_world(server)
    try:
        install_keys(w)  # not every key: the Watcher's, the backup's and the Pipe's source app's are still missing
        n = len(w.sys_calls("launchctl"))
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env)
        kicks = [c for c in w.sys_calls("launchctl")[n:] if c["args"][:1] == ["kickstart"]]
        last = (out.strip().splitlines() or [""])[-1]
        check("P3-8a with a key missing, install.sh prints the keys and the finish as before, restarts nothing, and ends with "
              "the acceptance's one line", code == 0 and "INSTALLED. Next" in out and "install-key" in out and not kicks
              and last.startswith("Acceptance: NOT YET"), last, out[-700:])
        all_keys(w)
        n = len(w.sys_calls("launchctl"))
        code, out = run(["/bin/sh", str(w.kit / "install.sh")], w.env, timeout=600)
        kicks = [c for c in w.sys_calls("launchctl")[n:] if c["args"][:1] == ["kickstart"]]
        last = (out.strip().splitlines() or [""])[-1]
        check("P3-8b with every key in place, install.sh finishes itself: restart all, login probe, self-check, then the "
              "acceptance's one line", code == 0 and "finishes itself" in out and "RESTARTED" in out and "LOGIN PROBE" in out
              and "SELF-CHECK" in out and kicks and last.startswith("Acceptance:"), last, out[-900:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def pre_fixed_on_update(server):
    w = built_world(server)
    try:
        f = w.breakthrough_work / "breakthrough-company-os" / "scripts" / "company-computer" / "fixed" / "accept"
        f.write_text(f.read_text() + "\n# a newer fixed script\n")
        git(["-C", str(w.breakthrough_work), "add", "-A"])
        git(["-C", str(w.breakthrough_work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "v2 fixed"])
        git(["-C", str(w.breakthrough_work), "push", "-q", str(w.breakthrough_origin), "main"])
        head = lambda: subprocess.run(["/usr/bin/git", "-C", str(w.cos), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        before = head()
        code, out = w.fixed_cmd("apply-update")
        check("P3-9 apply-update whose new version changes a fixed script says the admin must run the install, and changes nothing",
              code == 2 and "NEEDS THE ADMIN" in out and "accept" in out and "install.sh" in out and head() == before
              and "UPDATED" not in out, "refused, HEAD unchanged", out[-500:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def pre_desktop_only(server):
    w = World(server, battery=True)
    try:
        w.init()
        w.kitpy("set-heartbeat", "--kit", str(w.kit), "--app-id", "cli_HEART", "--base", "basOPS", "--table", "tblHEALTH",
                "--token-url", server.url)
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        check("P3-10 write-install refuses a Mac with an internal battery (pmset -g batt): a desktop Mac that never sleeps",
              code == 2 and "desktop Mac that never sleeps" in out and "Next:" in out and not (w.kit / "install.sh").exists(),
              "refused", out[-400:])
        w.set_sys(battery=False)
        code, out = w.kitpy("write-install", "--kit", str(w.kit))
        check("P3-10b a desktop (no InternalBattery) is written as before", code == 0 and "KIT WRITTEN" in out, "written", out[-300:])
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def pre_log_dirs(server):
    w = built_world(server)
    try:
        cfg = json.loads((w.backup_home / "backup-config.json").read_text())
        check("P3-11 add-machine --kind backup fills the backup config's log_dirs with each machine's log folder, the backup's own home left out",
              cfg.get("log_dirs") == [str(w.bot_home / "logs")] and cfg.get("identity") == "app", str(cfg.get("log_dirs")), json.dumps(cfg))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def ssh_key_line(seed, comment):
    import base64
    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes([seed]) * 32
    return "ssh-ed25519 %s %s" % (base64.b64encode(blob).decode(), comment), blob


def pre_doors(server):
    import base64
    import hashlib
    w = built_world(server)
    try:
        ssh = w.root / "Users" / MAINT / ".ssh"
        ssh.mkdir(parents=True, exist_ok=True)
        (k1, b1), (k2, b2) = ssh_key_line(1, "old-admin@laptop"), ssh_key_line(2, "new-admin@laptop")
        fp2 = "SHA256:" + base64.b64encode(hashlib.sha256(b2).digest()).decode().rstrip("=")
        (ssh / "authorized_keys").write_text(k1 + "\n" + k2 + "\n")
        st = w.sys()
        st["users"].setdefault(MAINT, {})["passwordLastSetTime"] = time.time()
        w.sys_state.write_text(json.dumps(st))
        code, out = w.fixed_cmd("doors")
        two = code == 6 and "SSH keys: 2" in out and "2 SSH keys, not one" in out
        (ssh / "authorized_keys").write_text("# the new Super Admin's only\n" + k2 + "\n")
        code, out = w.fixed_cmd("doors")
        one = code == 0 and "SSH keys: 1" in out and fp2 in out and "DOORS: one SSH key, and the password was set today." in out
        no_value = k2.split()[1] not in out
        st = w.sys()
        st["users"][MAINT]["passwordLastSetTime"] = time.time() - 40 * 86400
        w.sys_state.write_text(json.dumps(st))
        code, out = w.fixed_cmd("doors")
        old = code == 6 and "not set today" in out
        check("P3-12 bcos-fixed doors: the maintenance account's key count with fingerprints and its password date; one key and "
              "today pass, two keys or an old date need a look; the key itself is never printed",
              two and one and no_value and old, "two, one, old", "two %s one %s no_value %s old %s | %s" % (two, one, no_value, old, out[-400:]))
    finally:
        shutil.rmtree(w.tmp, ignore_errors=True)


def part_pre(server):
    for f in (pre_install_tail, pre_fixed_on_update, pre_desktop_only, pre_log_dirs, pre_doors):
        try:
            f(server)
        except Exception as exc:  # a broken world is a failed check, never a traceback that hides the rest
            import traceback
            fail("%s did not finish" % f.__name__, "%s: %s | %s" % (exc.__class__.__name__, exc, traceback.format_exc().splitlines()[-3:]))


def main():
    server = TokenServer()
    only = sys.argv[1:] in (["--part-8"], ["--part-8b"], ["--part-8c"], ["--part-pre"])  # one round's checks alone (the before/after runs)
    if only:
        {"--part-8": part_8, "--part-8b": part_8b, "--part-8c": part_8c, "--part-pre": part_pre}[sys.argv[1]](server)
        for n, d in passes:
            print("PASS - %s%s" % (n, (": " + str(d)[:200]) if d else ""))
        for n, d in failures:
            print("FAIL - %s: %s" % (n, str(d)[:1500]))
        print("\n%d checks, %d passed, %d failed" % (len(passes) + len(failures), len(passes), len(failures)))
        return 1 if failures else 0
    part_a()
    h_not_run_yet()
    part_r_docs()
    for part in (part_k, part_m, part_i, part_f, part_c, part_h, part_x, part_r_restart, part_r_bot_read, part_r_path, part_r_source, part_8, part_8b, part_8c, part_pre):
        try:
            part(server)
        except Exception as exc:  # a broken world is a failed part, never a traceback that hides the rest
            import traceback
            fail("%s did not finish" % part.__name__, "%s: %s | %s" % (exc.__class__.__name__, exc,
                                                                      traceback.format_exc().splitlines()[-3:]))
    for n, d in passes:
        print("PASS - %s%s" % (n, (": " + str(d)[:200]) if d else ""))
    for n, d in failures:
        print("FAIL - %s: %s" % (n, str(d)[:1500]))
    total = len(passes) + len(failures)
    print("\n%d checks, %d passed, %d failed" % (total, len(passes), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
