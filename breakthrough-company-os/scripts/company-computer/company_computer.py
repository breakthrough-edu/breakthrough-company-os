#!/usr/bin/env python3
"""company_computer.py: build the install kit of a company computer.

The company computer is the always-on computer the company's machines live on: Pipes, the Lark-chat
and Intake Watchers, the backup, and its own heartbeat. Two OS accounts beside the company
machine admin account (the owner's):

    the bot user          hidden, no password, cannot log in. Owns the machines' code, their homes,
                          their logins and the key files. Every machine runs as a LaunchDaemon
                          under it, so nobody has to be logged in on the screen (FileVault on,
                          auto-login off: after a restart the computer waits locked until someone
                          unlocks it over SSH, then runs with no one at the screen).
    the maintenance account
                          a normal standard account with a password: the Super Admin's door over
                          SSH. Reads code and logs, runs the fixed scripts as root through
                          one sudoers line, can unlock FileVault after a restart; cannot read a key
                          or change code.

The subscription's usage is
the rate_limit_event each bot's own Claude run carries, and the heartbeat copies the newest one. On
a computer installed by an older version of the kit, install.sh boots out and removes the old usage program's
LaunchDaemon and says how the admin removes the old account; it never deletes an account itself.

This script only writes files into a kit folder. It never creates an account, never runs
launchctl, pmset or fdesetup, and loads nothing. The admin account runs the kit's install.sh
with sudo at the company computer, and the kit's acceptance (fixed/accept) proves the results.

The one command it runs is a read: each machine is configured as the bot user, and
its home is the bot user's and 0700, so add-machine and write-install read a machine's files with
`sudo -u <bot user> cat <file>` (sudo asks for the admin account's own password once). They are
run as the admin account, never with sudo in front: root never runs code from the bot user's clone.
A file that cannot be read stops the verb, naming the path; nothing is skipped.

    python3 company_computer.py init --kit <folder> --computer "<computer name>" \\
        --cos-checkout <bot user's clone of breakthrough-company-os> \\
        --msb-checkout <bot user's clone of my-second-brain> --claude-bin <path> --node-bin <path> --lark-bin <path> \\
        --lark-plan free|paid [--cos-branch main] [--msb-branch main] [--heartbeat-every <seconds>]
    python3 company_computer.py set-heartbeat --kit <folder> --app-id cli_... --base <Operations Base token> --table <Machine Health tbl> \\
        [--lark-plan free|paid] [--every <seconds>]
    python3 company_computer.py add-machine --kit <folder> --kind pipe|watcher|gate-bot|backup|support-bot|auditor --name "<name>" --home <home> \\
        [--state <registry state, backup only>]
    python3 company_computer.py write-install --kit <folder>
    python3 company_computer.py show --kit <folder>

`init --root <throwaway folder> --bin-dir <stand-ins>` builds the same kit with every system path
under the throwaway folder and every system command a stand-in: that is how
dev/company-computer-accept.py runs the install and the fixed scripts on a computer that is not
the company computer. Without --root nothing in the kit points anywhere but the real places.

EXIT 0 written · 2 usage or a refused machine (every FAILED line has a Next: line)
"""
import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIXED_SRC = os.path.join(HERE, "fixed")
sys.path.insert(0, FIXED_SRC)
import bcos_common as C  # noqa: E402

FIXED_FILES = ("bcos-fixed", "bcos_common.py", "keyfile-security", "claude-bot", "heartbeat", "accept",
               "claude-route.json")
# What an install by an older version (one with a usage account) left that is ours to take away. The account
# itself is never deleted by anything here: install.sh says how the admin removes it.
OLD_USAGE = {"user": "_bcosusage", "label": "com.breakthrough-company-os.usage-reader", "fixed_file": "usage-reader"}
# The heartbeat's interval (a kit setting), by the company's Lark plan. A live test measured the Heartbeat app
# at the 60 second default from the developer console's
# Log Search: 13 calls in 680 seconds, about 1.15 Lark calls a beat, about 1,650 a day, about 50,000 a month.
# Lark's free plan allows 10,000 calls a month for the whole company, shared by every app. So on the free plan
# the heartbeat beats every 600 seconds (about 5,000 calls a month); on a paid plan every 60. The plan is told
# to init (--lark-plan, required), and --heartbeat-every still wins over either.
HEARTBEAT_EVERY = {"default": 60, "lo": 30, "hi": 3600, "free_plan": 600, "paid_plan": 60}
LARK_PLANS = ("free", "paid")
# The Chief's stale-row alarm (Part 5 of the setup file): `Last beat` + this many minutes, by plan, so a
# free plan's ten minute beat does not ring between two good beats.
ALARM_AFTER_MINUTES = {"free": 15, "paid": 5}
SCHEMA = os.path.join(HERE, "..", "pipe", "registry-schema.json")  # the synced copy: scope lists come from it
# Files of the kit's fixed/ folder that come from elsewhere in the repo: the Claude route switch's rules,
# which bcos_common.py reads rather than copies.
FIXED_FROM = {"claude-route.json": os.path.join(HERE, "..", "shared", "claude-route.json")}
LABEL_PREFIX = "com.breakthrough-company-os"
COS_URL = "https://github.com/breakthrough-edu/breakthrough-company-os.git"
MSB_URL = "https://github.com/breakthrough-edu/my-second-brain.git"
REAL_BINS = {
    "launchctl": "/bin/launchctl", "sysadminctl": "/usr/sbin/sysadminctl", "dscl": "/usr/bin/dscl",
    "dseditgroup": "/usr/sbin/dseditgroup", "fdesetup": "/usr/bin/fdesetup", "pmset": "/usr/bin/pmset",
    "visudo": "/usr/sbin/visudo", "chown": "/usr/sbin/chown", "systemsetup": "/usr/sbin/systemsetup",
    "defaults": "/usr/bin/defaults", "id": "/usr/bin/id", "git": "/usr/bin/git", "sudo": "/usr/bin/sudo",
    "sysctl": "/usr/sbin/sysctl", "stat": "/usr/bin/stat", "cat": "/bin/cat", "touch": "/usr/bin/touch",
    "ls": "/bin/ls", "env": "/usr/bin/env", "cmp": "/usr/bin/cmp", "sleep": "/bin/sleep",
}
NAME_OK = re.compile(r"^_?[a-z][a-z0-9_-]{1,30}$")


def fail(line, nxt):
    return 2, "FAILED: " + line, nxt


def kit_layout(kit):
    p = os.path.join(kit, "machine.json")
    if not os.path.exists(p):
        raise C.Stop(2, "FAILED: %s has no machine.json." % kit,
                     "python3 company_computer.py init --kit %s --computer \"<name>\" ..." % shlex.quote(kit))
    return upgrade_layout(C.load_layout(p))


def upgrade_layout(lay):
    """A kit made by an older version (same layout_version) is brought up to this code in memory; the verb
    that saves the kit writes it back. Its bins lack the commands added since (cmp, sleep),
    and it still names the old usage account, which install.sh leaves alone (OLD_USAGE)."""
    done = []
    bins = lay.setdefault("bins", {})
    stand_in = os.path.dirname(bins["cat"]) if lay.get("test_mode") and bins.get("cat") else ""
    for k in REAL_BINS:
        if k not in bins:
            bins[k] = os.path.join(stand_in, k) if stand_in else REAL_BINS[k]
            done.append("bins.%s" % k)
    for part in ("users", "homes", "paths"):
        if "usage" in lay.get(part, {}):
            lay[part].pop("usage")
            done.append("%s.usage" % part)
    lay["_upgraded"] = done
    return lay


# How a person runs the backup again on the company computer. launchd runs it now, in its own
# environment (its plist's PATH holds node's folder), so a plain SSH shell without node on its PATH cannot break it.
# The kit puts this line into the backup's plist environment under exactly this name, and my-second-brain's backup.py
# uses it in every Next that tells a person to run it again.
BACKUP_RERUN_ENV = "MSB_BACKUP_RERUN"


def backup_rerun_line(lay, name):
    """sudo <the installed fixed folder>/bcos-fixed restart '<the kit's machine name>'"""
    return "sudo %s restart '%s'" % (os.path.join(lay["paths"]["fixed"], "bcos-fixed"), name.replace("'", "'\\''"))


def agent_of(m):
    """The plist a machine's prepare-schedule writes in its home (named in machine.json from v1.1.0 on)."""
    if m.get("agent"):
        return m["agent"]
    if m.get("kind") == "backup":
        return os.path.join(m["home"], "com.my-second-brain.backup.plist")
    return os.path.join(m["home"], "%s.plist" % m["label"])


def prepared_daemon(lay, m, kit_plist):
    """The LaunchDaemon the machine's prepared plist makes now (read as the bot user), keeping the kit's Label and
    its own environment lines; None when there is none to read. A prepared plist that runs a program outside the
    bot user's home and the fixed folder is refused, as add-machine refuses it."""
    text = bot_read(lay, agent_of(m))
    try:
        agent = plistlib.loads(text.encode("utf-8")) if text is not None else None
    except (ValueError, plistlib.InvalidFileException):
        agent = None
    if not isinstance(agent, dict):
        return None
    for p in [x for x in agent.get("ProgramArguments", []) if os.sep in x][1:]:
        if not (under(p, lay["homes"]["bot"]) or under(p, lay["paths"]["fixed"])):
            raise C.Stop(2, "FAILED: '%s''s prepared schedule runs %s, outside the bot user's home. Nothing was written."
                         % (m["name"], p), "prepare it again as the bot user, with its home inside %s." % lay["homes"]["bot"])
    d = C.daemon_plist(agent, lay)
    d["Label"] = m["label"]
    for k in C.KIT_ENV:
        if k in (kit_plist.get("EnvironmentVariables") or {}):
            d["EnvironmentVariables"][k] = kit_plist["EnvironmentVariables"][k]
    for k in ("Umask", "UserName", "GroupName", "InitGroups"):
        if k in kit_plist:
            d[k] = kit_plist[k]
    return d


def upgrade_machines(kit, lay):
    """For machines added by an older version: every machine's kit plist gets Umask 077, a
    backup gets the private folders its config names, and a backup's plist gets its rerun
    line. Returns the plists to write; lay["_upgraded"] says what changed, and write-install saves
    machine.json when it did."""
    done, plists = lay.setdefault("_upgraded", []), []
    for m in lay["machines"]:
        path = os.path.join(kit, "LaunchDaemons", "%s.plist" % m["label"])
        if os.path.exists(path):
            with open(path, "rb") as fh:
                d = plistlib.load(fh)
            changed = False
            # A new version may change how a machine starts: its prepare (run by apply-update as the bot user) wrote a
            # new plist in its home, and bcos-fixed apply-update then asked for this install. The kit's LaunchDaemon is
            # rebuilt from it by add-machine's own rule; the kit's Label and its own lines stay.
            fresh = prepared_daemon(lay, m, d)
            if fresh is not None and C.job_of(fresh) != C.job_of(d):
                d = fresh
                changed = True
                done.append("%s launchd file, from its newly prepared plist" % m["name"])
            if d.get("Umask") != 0o077:
                d["Umask"] = 0o077
                changed = True
                done.append("%s Umask 077" % m["name"])
            env = d.setdefault("EnvironmentVariables", {})
            if m.get("kind") == "backup" and env.get(BACKUP_RERUN_ENV) != backup_rerun_line(lay, m["name"]):
                env[BACKUP_RERUN_ENV] = backup_rerun_line(lay, m["name"])
                changed = True
                done.append("%s rerun line (%s)" % (m["name"], BACKUP_RERUN_ENV))
            if changed:
                plists.append((path, d))
        if m.get("kind") == "backup" and "private" not in m:
            b = bot_json(lay, os.path.join(m["home"], "backup-config.json"))
            if b is None:
                raise C.Stop(2, "FAILED: %s has no backup-config.json the bot user can read, so the copies' folders "
                             "cannot be closed. Nothing was written." % m["home"],
                             "run backup.py prepare-schedule as the bot user, then write-install again.")
            m["private"] = [x for x in (b.get("local"), b.get("offsite")) if isinstance(x, str) and x.startswith("/")]
            done.append("%s private folders" % m["name"])
    return plists


def save(kit, lay):
    if lay.get("lark_plan") in LARK_PLANS:
        lay["alarm_after_minutes"] = alarm_minutes(lay)  # what accept and the setup file's Part 5 say
    lay = {k: v for k, v in lay.items() if not k.startswith("_")}
    C.write_json(os.path.join(kit, "machine.json"), lay)


# [init]

def verb_init(a):
    kit = os.path.abspath(a.kit)
    root = os.path.abspath(a.root) if a.root else ""
    if bool(a.root) != bool(a.bin_dir):
        return fail("--root and --bin-dir go together: a throwaway folder is only ever used with stand-in commands.",
                    "give both, or neither for the real company computer.")
    if root and root in ("/", os.path.expanduser("~")):
        return fail("--root must be a throwaway folder, not %s." % root, "make an empty folder and pass it.")
    for who in (a.bot_user, a.maintenance_user):
        if not NAME_OK.match(who):
            return fail("%r is not an account name this kit makes (lowercase, 2 to 31 characters)." % who, "pick another.")
    if a.maintenance_user == a.bot_user:
        return fail("the bot user and the maintenance account are two different accounts.", "pick two names.")
    if a.lark_plan not in LARK_PLANS:
        return fail("the kit needs the company's Lark plan (--lark-plan free or paid): the heartbeat's interval follows it "
                    "(free: every %d seconds, paid: every %d)." % (HEARTBEAT_EVERY["free_plan"], HEARTBEAT_EVERY["paid_plan"]),
                    "ask the owner which Lark plan the company is on, then init again with --lark-plan free or --lark-plan paid.")
    every = a.heartbeat_every if a.heartbeat_every is not None else plan_every(a.lark_plan)
    if not HEARTBEAT_EVERY["lo"] <= every <= HEARTBEAT_EVERY["hi"]:
        return fail("--heartbeat-every is seconds from %(lo)d to %(hi)d." % HEARTBEAT_EVERY,
                    "leave it out for the plan's interval, or pass a number in that range.")
    if not re.match(r"^cli_[0-9a-zA-Z]+$|^$", a.heartbeat_app_id or ""):
        return fail("--heartbeat-app-id is an App ID (cli_...).", "pass the App ID, never the Secret.")
    if a.bin_dir:
        bins = {k: os.path.join(os.path.abspath(a.bin_dir), k) for k in REAL_BINS}
        bins["run_as"] = [os.path.join(os.path.abspath(a.bin_dir), "run-as"), "{user}"]
    else:
        bins = dict(REAL_BINS)
        bins["run_as"] = [REAL_BINS["sudo"], "-n", "-H", "-u", "{user}"]
    base = root + "/Library/BreakthroughCompanyOS"
    bot_home = root + "/Users/%s" % a.bot_user
    lay = {
        "layout_version": C.LAYOUT_VERSION,
        "computer": " ".join(a.computer.split()),
        "slug": C.slug_of(a.computer),
        "test_mode": bool(root),
        "users": {"bot": a.bot_user, "maintenance": a.maintenance_user, "bot_group": "staff"},
        "homes": {"bot": bot_home},
        "paths": {"base": base, "fixed": base + "/fixed", "state": base + "/state", "settings": base + "/settings.json",
                  "keys": bot_home + "/keys", "bot_state": bot_home + "/state",
                  "logs": bot_home + "/logs", "launchdaemons": root + "/Library/LaunchDaemons",
                  "sudoers": root + "/etc/sudoers.d/breakthrough-company-os"},
        "bins": bins,
        "python": a.python,
        "node": a.node_bin,
        "lark_cli": a.lark_bin,
        "claude": {"bin": a.claude_bin},
        # a branch per repo, never one for both
        "repos": [{"name": "breakthrough-company-os", "path": a.cos_checkout, "url": a.cos_url, "branch": a.cos_branch},
                  {"name": "my-second-brain", "path": a.msb_checkout, "url": a.msb_url, "branch": a.msb_branch}],
        "heartbeat": {},
        "lark_plan": a.lark_plan,
        "heartbeat_every": every,
        "machines": [],
    }
    os.makedirs(kit, exist_ok=True)
    save(kit, lay)
    if a.heartbeat_app_id:
        return verb_set_heartbeat(argparse.Namespace(kit=kit, app_id=a.heartbeat_app_id, base=a.heartbeat_base,
                                                     table=a.heartbeat_table, token_url=None, every=None, schema=None,
                                                     lark_plan=None))
    return 0, "KIT STARTED: %s for '%s', Lark %s plan, a heartbeat every %d seconds." % (kit, lay["computer"], a.lark_plan, every), \
        "python3 company_computer.py set-heartbeat --kit %s --app-id cli_... --base <Operations Base> --table <Machine Health>" % shlex.quote(kit)


def heartbeat_keychain(lay):
    """The heartbeat app's key item: same service as every machine's, account computer-<slug>.
    The rule is the registry contract's `company_computer_keychain` block."""
    return "breakthrough-company-os", "computer-%s" % lay["slug"]


def verb_set_heartbeat(a):
    kit = os.path.abspath(a.kit)
    lay = kit_layout(kit)
    if not re.match(r"^cli_[0-9a-zA-Z]+$", a.app_id or ""):
        return fail("--app-id is the App ID (cli_...), never the App Secret.", "pass the App ID.")
    if not (a.base and a.table and a.table.startswith("tbl")):
        return fail("--base is the Operations Base token and --table the Machine Health table ID (tbl...).",
                    "read both from the registry state file (the registry setup writes them).")
    service, account = heartbeat_keychain(lay)
    cos = lay["repos"][0]["path"]
    lay["heartbeat"] = {"app_id": a.app_id, "base": a.base, "table": a.table, "keychain_service": service,
                        "keychain_account": account, "lark_cmd": [lay["node"], lay["lark_cli"]],
                        "pipe_py": os.path.join(cos, "breakthrough-company-os", "scripts", "pipe", "pipe.py")}
    if getattr(a, "token_url", None):
        lay["heartbeat"]["token_url"] = a.token_url
    plan = getattr(a, "lark_plan", None)
    if plan:
        # a change of plan brings the plan's interval with it, unless --every says otherwise
        lay["lark_plan"] = plan
        lay["heartbeat_every"] = plan_every(plan)
    if lay.get("lark_plan") not in LARK_PLANS:
        return fail("this kit does not know the company's Lark plan (it was made by an older version), and the heartbeat's interval "
                    "follows it.", "set-heartbeat again with --lark-plan free or --lark-plan paid (ask the owner which).")
    if getattr(a, "every", None) is not None:
        if not HEARTBEAT_EVERY["lo"] <= a.every <= HEARTBEAT_EVERY["hi"]:
            return fail("--every is seconds from %(lo)d to %(hi)d." % HEARTBEAT_EVERY, "pass a number in that range.")
        lay["heartbeat_every"] = a.every
    save(kit, lay)
    print_scopes("Heartbeat", "heartbeat_scopes", getattr(a, "schema", None))
    return 0, "HEARTBEAT SET: app %s writes '%s' into Machine Health %s every %d seconds." % (
        a.app_id, lay["computer"], a.table, every_of(lay)), \
        "after install, the owner installs its Secret: sudo %s/bcos-fixed install-key --service %s --account %s" % (
            lay["paths"]["fixed"], service, account)


def alarm_minutes(lay):
    """The Chief's stale-row alarm, in minutes after Last beat (Part 5): 15 on the free plan, 5 on a paid one, and
    never before one whole beat of this kit's own interval and a minute more (an --every over the plan's)."""
    return max(ALARM_AFTER_MINUTES.get(lay.get("lark_plan"), 5), -(-every_of(lay) // 60) + 1)


def plan_every(plan):
    """The heartbeat's interval for a Lark plan."""
    return HEARTBEAT_EVERY["free_plan"] if plan == "free" else HEARTBEAT_EVERY["paid_plan"]


def every_of(lay):
    v = lay.get("heartbeat_every")
    return v if isinstance(v, int) and not isinstance(v, bool) and HEARTBEAT_EVERY["lo"] <= v <= HEARTBEAT_EVERY["hi"] \
        else HEARTBEAT_EVERY["default"]


def scope_list(key, schema_path=None):
    """An app's scopes, read from the synced registry-schema.json: never a copy held here.
    -> (lark_api.py's kind name, [scopes], bot on) or raises LookupError naming what is missing."""
    try:
        with open(schema_path or SCHEMA) as fh:
            schema = json.load(fh)
    except (OSError, ValueError) as exc:
        raise LookupError("registry-schema.json could not be read (%s)" % exc.__class__.__name__)
    block = schema.get(key)
    if not isinstance(block, dict) or not block.get("app"):
        raise LookupError("registry-schema.json has no %s yet" % key)
    lists = (schema.get("scope_check") or {}).get("lists") or {}
    kind = next((k for k, v in lists.items() if v == key), None)
    return kind, [str(x) for x in block["app"]], block.get("bot_capability") is True


def print_scopes(what, key, schema_path=None):
    """The app's scope lines for the owner, from the schema; a schema without the list says so, never guesses."""
    try:
        kind, scopes, bot = scope_list(key, schema_path)
    except LookupError as exc:
        print("%s app's scopes: not listed here, because %s; sync the schema (my-second-brain owns it), then run this again." % (what, exc))
        return False
    print("%s app's scopes, exactly these (registry-schema.json %s), with Bot %s:" % (what, key, "on" if bot else "as the schema says"))
    print("  " + " ".join(scopes))
    if kind:
        print("  in the developer console, Permissions & Scopes, Batch import, paste what this prints: "
              "python3 <this skill>/scripts/shared/lark_api.py scopes %s" % kind)
    return True


# [add-machine: one machine, configured as the bot user, made a LaunchDaemon]

def bot_read(lay, path):
    """A file inside the bot user's home, read as the bot user -> its text, or None when it is
    not there. Every other failure stops the verb naming the path: a file this script cannot read is
    never taken as absent, so no machine and no key line is skipped quietly."""
    bot = lay["users"]["bot"]
    # Without -n: at the company computer sudo may ask for the admin account's own password.
    pre = [x.replace("{user}", bot) for x in lay["bins"]["run_as"] if x != "-n"]
    try:
        code, so, se = C.run(pre + [lay["bins"]["cat"], path], timeout=300)
    except ValueError:
        code, so, se = 1, "", "it is not a text file"
    if code == 0:
        return so
    if code not in (124, 127) and "No such file" in (se or ""):
        # cat itself ran and said so; a sudo or cat that could not start is never taken as "not there"
        return None
    raise C.Stop(2, "FAILED: %s could not be read as the bot user %s (exit %s: %s); nothing was written." % (
        path, bot, code, (se or "").strip()[:160] or "no reason given"),
        "run it again from the admin account at the computer, without sudo in front, and type your own password "
        "when sudo asks for it (references/move-a-machine.md, step 4).")


def bot_json(lay, path):
    text = bot_read(lay, path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        raise C.Stop(2, "FAILED: %s is not JSON." % path, "configure that machine again as the bot user.")


def read_cfg(lay, home):
    return bot_json(lay, os.path.join(home, "config.json"))


def daemon_plist(agent, lay):
    """A prepared LaunchAgent plist -> the same job as a LaunchDaemon under the bot user (the rule lives in the
    fixed bcos_common.py, so apply-update compares with the very rule that wrote it)."""
    return C.daemon_plist(agent, lay)


def under(path, folder):
    path, folder = os.path.abspath(path), os.path.abspath(folder)
    return path == folder or path.startswith(folder + os.sep)


def verb_add_machine(a):
    kit = os.path.abspath(a.kit)
    lay = kit_layout(kit)
    name = " ".join(a.name.split())
    home = os.path.abspath(a.home)
    py = lay["python"]
    bot_home = lay["homes"]["bot"]
    if not under(home, bot_home):
        return fail("%s is not inside the bot user's home %s: a machine on this computer is configured as the bot user."
                    % (home, bot_home), "configure it again as the bot user (references/move-a-machine.md, step 3).")
    if any(m["name"].lower() == name.lower() for m in lay["machines"]):
        return fail("'%s' is already in this kit." % name, "python3 company_computer.py show --kit %s" % shlex.quote(kit))
    cfg = read_cfg(lay, home) if a.kind != "backup" else None
    cos_scripts = os.path.join(lay["repos"][0]["path"], "breakthrough-company-os", "scripts")
    if a.kind == "pipe":
        if not cfg:
            return fail("%s has no Pipe config.json." % home, "run pipe.py configure as the bot user first.")
        slug = cfg["slug"]
        label = "%s.pipe.%s" % (LABEL_PREFIX, slug)
        agent_path = os.path.join(home, "%s.plist" % label)
        log_dir = cfg.get("log_dir") or os.path.join(bot_home, "Library/Logs/breakthrough-company-os")
        m = {"status": [py, os.path.join(home, "code", "pipe.py"), "status", "--home", home],
             "check": [py, os.path.join(home, "code", "pipe.py"), "check", "--home", home],
             "prepare": [py, os.path.join(cos_scripts, "pipe", "pipe.py"), "prepare-schedule", "--home", home, "--python", py],
             "logs": [os.path.join(log_dir, "%s.log" % slug), os.path.join(log_dir, "%s.launchd.log" % slug)]}
        if cfg.get("security_bin") != os.path.join(lay["paths"]["fixed"], "keyfile-security"):
            return fail("the Pipe reads its key with %s, not this computer's key files." % (cfg.get("security_bin") or "/usr/bin/security"),
                        "configure it again with --security-bin %s/keyfile-security." % lay["paths"]["fixed"])
    elif a.kind == "watcher":
        if not cfg:
            return fail("%s has no Watcher config.json." % home, "run watcher.py configure as the bot user first.")
        routes = sorted({w.get("route") for w in cfg.get("watchers", [])})
        if "whatsapp" in routes:
            return fail("a WhatsApp Watcher stays on the Mac where WhatsApp Desktop is open in v1: it needs WhatsApp "
                        "running in a logged-in screen session, and this computer runs with nobody logged in.",
                        "remove that Watcher from this home (watcher.py remove --watcher \"<name>\") and keep it on its Mac; "
                        "references/move-a-machine.md says why.")
        if cfg.get("security_bin") != os.path.join(lay["paths"]["fixed"], "keyfile-security"):
            return fail("the Watcher reads its key with %s, not this computer's key files." % (cfg.get("security_bin") or "/usr/bin/security"),
                        "configure it again with --security-bin %s/keyfile-security." % lay["paths"]["fixed"])
        if cfg.get("claude_bin") != os.path.join(lay["paths"]["fixed"], "claude-bot"):
            return fail("the Watcher starts Claude with %s; on this computer it is claude-bot." % cfg.get("claude_bin"),
                        "configure it again with --claude-bin %s/claude-bot." % lay["paths"]["fixed"])
        label = "%s.watcher" % LABEL_PREFIX
        agent_path = os.path.join(home, "%s.plist" % label)
        code = os.path.join(home, "code", "watcher.py")
        m = {"status": [py, code, "status", "--home", home], "check": [py, code, "check", "--home", home],
             "prepare": [py, os.path.join(cos_scripts, "watcher", "watcher.py"), "prepare-schedule", "--home", home],
             "logs": [cfg.get("log_file") or os.path.join(cfg.get("log_dir", ""), "watcher.log"),
                      os.path.join(cfg.get("log_dir", ""), "watcher.launchd.log")], "routes": routes}
    elif a.kind == "gate-bot":
        # a Gate bot runs here like a Watcher, with its people's logins in its own home.
        if not cfg or not cfg.get("slug") or cfg.get("name") is None:
            return fail("%s has no Gate bot config.json." % home, "run gate_bot.py configure as the bot user first.")
        if cfg.get("security_bin") != os.path.join(lay["paths"]["fixed"], "keyfile-security"):
            return fail("the Gate bot reads its key with %s, not this computer's key files." % (cfg.get("security_bin") or "/usr/bin/security"),
                        "configure it again with --security-bin %s/keyfile-security." % lay["paths"]["fixed"])
        if cfg.get("claude_bin") != os.path.join(lay["paths"]["fixed"], "claude-bot"):
            return fail("the Gate bot starts Claude with %s; on this computer it is claude-bot." % cfg.get("claude_bin"),
                        "configure it again with --claude-bin %s/claude-bot." % lay["paths"]["fixed"])
        if cfg.get("settings_file") != lay["paths"]["settings"]:
            return fail("the Gate bot reads its hourly limit and breaker from %s, not this computer's settings."
                        % (cfg.get("settings_file") or "nowhere"),
                        "configure it again with --settings-file %s." % lay["paths"]["settings"])
        label = "com.breakthrough-company-os.gate-bot.%s" % cfg["slug"]
        agent_path = os.path.join(home, "%s.plist" % label)
        code = os.path.join(home, "code", "gate_bot.py")
        log_dir = cfg.get("log_dir", "")
        m = {"status": [py, code, "status", "--home", home], "check": [py, code, "check", "--home", home],
             "prepare": [py, os.path.join(cos_scripts, "gate-bot", "gate_bot.py"), "prepare-schedule", "--home", home],
             "logs": [cfg.get("log_file") or os.path.join(log_dir, "gate-bot-%s.log" % cfg["slug"]),
                      os.path.join(log_dir, "gate-bot-%s.launchd.log" % cfg["slug"])]}
    elif a.kind in ("support-bot", "auditor"):
        # the Support bot and the Auditor: the same checks as a Watcher, from their own config.json.
        what = {"support-bot": "Support bot", "auditor": "Auditor"}[a.kind]
        if not cfg:
            return fail("%s has no %s config.json." % (home, what),
                        "run %s configure as the bot user first." % ("support_bot.py" if a.kind == "support-bot" else "auditor.py"))
        if cfg.get("security_bin") != os.path.join(lay["paths"]["fixed"], "keyfile-security"):
            return fail("the %s reads its key with %s, not this computer's key files." % (what, cfg.get("security_bin") or "/usr/bin/security"),
                        "configure it again with --security-bin %s/keyfile-security." % lay["paths"]["fixed"])
        if a.kind == "auditor" and cfg.get("claude_bin") != os.path.join(lay["paths"]["fixed"], "claude-bot"):
            return fail("the Auditor starts Claude with %s; on this computer it is claude-bot (even with its model checks off, "
                        "so turning them on later needs no new install)." % cfg.get("claude_bin"),
                        "configure it again with --claude-bin %s/claude-bot." % lay["paths"]["fixed"])
        label = "%s.%s" % (LABEL_PREFIX, a.kind)
        agent_path = os.path.join(home, "%s.plist" % label)
        script = os.path.join(cos_scripts, a.kind, "support_bot.py" if a.kind == "support-bot" else "auditor.py")
        m = {"status": [py, script, "status", "--home", home], "check": [py, script, "check", "--home", home],
             "prepare": [py, script, "prepare-schedule", "--home", home],
             "logs": [cfg.get("log_file") or os.path.join(cfg.get("log_dir", ""), "%s.log" % a.kind),
                      os.path.join(cfg.get("log_dir", ""), "%s.launchd.log" % a.kind)]}
    else:
        if not a.state:
            return fail("a backup needs --state, the registry state file its config sits beside.", "pass --state.")
        label = "%s.backup" % LABEL_PREFIX
        agent_path = os.path.join(home, "com.my-second-brain.backup.plist")
        bcfg = os.path.join(home, "backup-config.json")
        b = bot_json(lay, bcfg)
        if b is None:
            return fail("%s has no backup-config.json." % home, "run backup.py prepare-schedule as the bot user first.")
        if b.get("identity") != "app":
            return fail("the backup in %s runs on a person's lark-cli login; on the company computer it runs as an app "
                        "(no person's Lark login lives here, E)." % home,
                        "configure it again as the bot user with --app-id and --security-bin (my-second-brain backup README).")
        script = os.path.join(home, "backup", "backup.py")
        print_scopes("Backup", "backup_scopes", getattr(a, "schema", None))
        m = {"status": [py, script, "status", "--config", bcfg], "check": [py, script, "verify", "--config", bcfg],
             # the copies are the bot user's alone; install.sh closes these to everyone else
             "private": [x for x in (b.get("local"), b.get("offsite")) if isinstance(x, str) and x.startswith("/")],
             "prepare": [py, os.path.join(lay["repos"][1]["path"], "my-second-brain", "scripts", "backup", "backup.py"),
                         "prepare-schedule", "--state", os.path.abspath(a.state), "--home", home, "--python", py],
             "logs": [os.path.join(home, "backup.log")]}
    text = bot_read(lay, agent_path)
    try:
        agent = plistlib.loads(text.encode("utf-8")) if text is not None else None
    except (ValueError, plistlib.InvalidFileException):
        agent = None
    if agent is None:
        return fail("there is no prepared schedule at %s." % agent_path,
                    "run that machine's prepare-schedule as the bot user first; it writes the file and loads nothing.")
    for p in [x for x in agent.get("ProgramArguments", []) if os.sep in x][1:]:
        if not (under(p, bot_home) or under(p, lay["paths"]["fixed"])):
            return fail("the prepared schedule runs %s, outside the bot user's home." % p,
                        "prepare it again as the bot user, with its home inside %s." % bot_home)
    d = daemon_plist(agent, lay)
    d["Label"] = label
    if a.kind == "backup":
        d["EnvironmentVariables"][BACKUP_RERUN_ENV] = backup_rerun_line(lay, name)
    os.makedirs(os.path.join(kit, "LaunchDaemons"), exist_ok=True)
    with open(os.path.join(kit, "LaunchDaemons", "%s.plist" % label), "wb") as fh:
        plistlib.dump(d, fh)
    m.update(name=name, kind=a.kind, label=label, home=home, agent=agent_path,
             plist=os.path.join(lay["paths"]["launchdaemons"], "%s.plist" % label))
    lay["machines"].append(m)
    filled = fill_log_dirs(lay)
    save(kit, lay)
    nxt = "python3 company_computer.py write-install --kit %s" % shlex.quote(kit)
    if a.kind == "auditor":
        # A calendar job: until its first pass its status says NOT RUN YET (exit 5, listed as running); a pass now proves the install end to end.
        nxt += "; after install.sh, its first pass now: sudo %s/bcos-fixed restart %s" % (
            lay["paths"]["fixed"], shlex.quote(name))
    return 0, "ADDED: '%s' (%s) runs as %s from %s.%s" % (name, a.kind, lay["users"]["bot"], m["plist"],
                                                          (" The backup copies the logs of: %s." % ", ".join(filled)) if filled else ""), nxt


LOG_DIRS_WRITE = ("import json, os, sys\n"
                  "p, d = sys.argv[1], json.loads(sys.argv[2])\n"
                  "with open(p) as fh:\n    c = json.load(fh)\n"
                  "c['log_dirs'] = d\n"
                  "t = p + '.tmp-%d' % os.getpid()\n"
                  "with open(t, 'w') as fh:\n    fh.write(json.dumps(c, indent=1, ensure_ascii=False) + '\\n')\n"
                  "os.chmod(t, os.stat(p).st_mode & 0o777)\n"
                  "os.replace(t, p)\n")


def log_folders(lay):
    """Every machine's log folder on this computer (the folders of its `logs` files) and the heartbeat's, never the
    backup's own home: the folders whose files the backup copies with each backup."""
    out = [lay["paths"]["logs"]]
    for m in lay["machines"]:
        if m.get("kind") == "backup":
            continue
        for f in m.get("logs") or []:
            d = os.path.dirname(f)
            if d and os.path.isabs(d) and d not in out:
                out.append(d)
    return out


def fill_log_dirs(lay):
    """The backup's config gets `log_dirs` from this kit's machines, written as the bot user (the config is in its
    0700 home). -> the folders, or [] when the kit has no backup or nothing changed."""
    backups = [m for m in lay["machines"] if m.get("kind") == "backup"]
    if not backups:
        return []
    want = log_folders(lay)
    done = []
    for b in backups:
        path = os.path.join(b["home"], "backup-config.json")
        cfg = bot_json(lay, path)
        if cfg is None or cfg.get("log_dirs") == want:
            continue
        pre = [x.replace("{user}", lay["users"]["bot"]) for x in lay["bins"]["run_as"] if x != "-n"]
        code, so, se = C.run(pre + [lay["python"], "-c", LOG_DIRS_WRITE, path, json.dumps(want)], timeout=300)
        if code != 0:
            raise C.Stop(2, "FAILED: the backup's config %s could not be given its log folders as the bot user (exit %s: %s)." % (
                path, code, (se or "").strip()[:160] or "no reason given"),
                "run add-machine again from the admin account at the computer, without sudo in front.")
        done = want
    return done


# [write-install: the files the admin account installs with sudo]

def own_plist(lay, label, program, user, every, log):
    # Umask 077 like every machine's LaunchDaemon: the heartbeat's log and state live in the bot user's
    # home and only the bot user or root reads them (heartbeat.json is written with its own mode).
    return {"Label": label, "ProgramArguments": program, "UserName": user, "GroupName": "staff", "InitGroups": True,
            "StartInterval": every, "RunAtLoad": True, "ThrottleInterval": 30,
            "StandardOutPath": log, "StandardErrorPath": log, "Umask": 0o077,
            "EnvironmentVariables": {"HOME": lay["homes"]["bot"],
                                     "USER": user, "LOGNAME": user, "PATH": C.tool_path(lay),
                                     "LANG": "en_US.UTF-8"}}


def sudoers_text(lay):
    fixed = os.path.join(lay["paths"]["fixed"], "bcos-fixed").replace(" ", "\\ ")
    return ("# Written by breakthrough-company-os company_computer.py. The maintenance account may run the fixed\n"
            "# scripts as root and nothing else. Never edit by hand: write-install writes it again.\n"
            "%s ALL=(root) NOPASSWD: %s\n" % (lay["users"]["maintenance"], fixed))


def sh(x):
    return shlex.quote(str(x))


def unchanged_words(d):
    """What install.sh says for a loaded job whose plist is unchanged, from the plist: a kept-alive daemon is running;
    an interval or calendar job is loaded and runs when its schedule says (it is not running between runs)."""
    if d.get("KeepAlive"):
        return "running, unchanged"
    if isinstance(d.get("StartInterval"), int):
        return "loaded, unchanged (it runs every %d seconds)" % d["StartInterval"]
    cal = d.get("StartCalendarInterval")
    cal = [cal] if isinstance(cal, dict) else cal if isinstance(cal, list) else []
    at = ["%02d:%02d" % (c.get("Hour", 0), c.get("Minute", 0)) for c in cal if isinstance(c, dict) and "Hour" in c]
    if at:
        return "loaded, unchanged (it runs at %s)" % ", ".join(at)
    return "loaded, unchanged"


def install_text(lay, schedules=None):
    """schedules: {label: the words for a loaded, unchanged job} (unchanged_words of each plist)."""
    b, p, u = lay["bins"], lay["paths"], lay["users"]
    labels = [m["label"] for m in lay["machines"]] + ["%s.heartbeat" % LABEL_PREFIX]
    v = {k: sh(b[k]) for k in REAL_BINS}
    lines = [
        "#!/bin/sh",
        "# install.sh for the company computer '%s', written by company_computer.py write-install." % lay["computer"],
        "# The company machine admin account runs it at the computer: sudo sh install.sh",
        "# It can be run again: every step checks first. It never prints, reads or asks for a Lark key.",
        "set -u",
        "KIT=\"$(cd \"$(dirname \"$0\")\" && pwd)\"",
        "fail() { echo \"FAILED: $1\"; echo \"Next: $2\"; exit 2; }",
        "ok() { echo \"  + $1\"; }",
        "[ \"$(%s -u)\" = 0 ] || [ %s = 1 ] || fail \"it runs as root.\" \"sudo sh $0\"" % (v["id"], "1" if lay.get("test_mode") else "0"),
        "",
        "echo '1. What you set by hand first (references/set-up-the-company-computer.md, part 1)'",
        "%s status | grep -q 'FileVault is On' || fail 'FileVault is off.' 'turn it on in System Settings > Privacy & Security > FileVault, keep the recovery key off this computer, then run this again.'" % v["fdesetup"],
        "ok 'FileVault is on'",
        "if %s read /Library/Preferences/com.apple.loginwindow autoLoginUser >/dev/null 2>&1; then fail 'automatic login is on.' 'turn it off in System Settings > Users & Groups, then run this again.'; fi" % v["defaults"],
        "ok 'nobody is logged in automatically'",
        "%s print system/com.openssh.sshd >/dev/null 2>&1 || fail 'Remote Login is off.' 'turn it on in System Settings > General > Sharing > Remote Login, then run this again.'" % v["launchctl"],
        "ok 'Remote Login is on'",
        "",
        "echo '2. The two accounts'",
        "free_uid() { for n in $(seq 401 499); do %s . -list /Users UniqueID | awk '{print $2}' | grep -qx \"$n\" || { echo \"$n\"; return; }; done; }" % v["dscl"],
        "hidden_user() {",
        "  if %s -u \"$1\" >/dev/null 2>&1; then ok \"$1 is there\"; return; fi" % v["id"],
        "  uid=$(free_uid); [ -n \"$uid\" ] || fail 'no free user ID from 401 to 499.' 'tell whoever set this computer up.'",
        "  %s . -create /Users/\"$1\" || fail \"could not create $1.\" 'run it again; if it repeats, tell the owner.'" % v["dscl"],
        "  %s . -create /Users/\"$1\" UniqueID \"$uid\"" % v["dscl"],
        "  %s . -create /Users/\"$1\" PrimaryGroupID 20" % v["dscl"],
        "  %s . -create /Users/\"$1\" UserShell /usr/bin/false" % v["dscl"],
        "  %s . -create /Users/\"$1\" NFSHomeDirectory \"$2\"" % v["dscl"],
        "  %s . -create /Users/\"$1\" RealName \"$3\"" % v["dscl"],
        "  %s . -create /Users/\"$1\" IsHidden 1" % v["dscl"],
        "  %s . -create /Users/\"$1\" Password '*'" % v["dscl"],
        "  ok \"$1 made (hidden, no password, cannot log in)\"",
        "}",
        "hidden_user %s %s 'Company bots'" % (sh(u["bot"]), sh(lay["homes"]["bot"])),
        "if ! %s -u %s >/dev/null 2>&1; then" % (v["id"], sh(u["maintenance"])),
        "  echo '  Making the maintenance account: type ITS password (the Super Admin keeps it) when asked.'",
        "  %s -addUser %s -fullName 'Maintenance' -password - || fail 'the maintenance account was not made.' 'run it again.'" % (v["sysadminctl"], sh(u["maintenance"])),
        "fi",
        "ok 'the maintenance account is there (standard, not an administrator)'",
        "if ! %s list | grep -q '^%s,'; then" % (v["fdesetup"], u["maintenance"]),
        "  echo '  Letting the maintenance account unlock FileVault after a restart. fdesetup asks three things: \"Enter the user name:\" (type YOUR admin account name), then YOUR password, then the maintenance account password.'",
        "  %s add -usertoadd %s || fail 'the maintenance account cannot unlock FileVault yet.' 'run it again and type both passwords.'" % (v["fdesetup"], sh(u["maintenance"])),
        "fi",
        "ok 'the maintenance account can unlock FileVault'",
        "%s -o edit -a %s -t user com.apple.access_ssh >/dev/null 2>&1 || true" % (v["dseditgroup"], sh(u["maintenance"])),
        "",
        "echo '3. Folders, owners and modes'",
        "mk() { mkdir -p \"$1\" && %s \"$2\" \"$1\" && chmod \"$3\" \"$1\" || fail \"could not set up $1.\" 'run it again.'; }" % v["chown"],
        "mk %s root:wheel 755" % sh(p["base"]),
        "mk %s root:wheel 755" % sh(p["fixed"]),
        "mk %s root:wheel 755" % sh(p["state"]),
        "mk %s %s:staff 755" % (sh(lay["homes"]["bot"]), sh(u["bot"])),
        "mk %s %s:staff 700" % (sh(p["keys"]), sh(u["bot"])),
        "mk %s %s:staff 700" % (sh(p["bot_state"]), sh(u["bot"])),
        "mk %s %s:staff 755" % (sh(p["logs"]), sh(u["bot"])),
        "for f in %s; do" % " ".join(FIXED_FILES),
        "  cp \"$KIT/fixed/$f\" %s/\"$f\" && %s root:wheel %s/\"$f\" && chmod 755 %s/\"$f\" || fail \"could not install $f.\" 'run it again.'" % (sh(p["fixed"]), v["chown"], sh(p["fixed"]), sh(p["fixed"])),
        "done",
        "chmod 644 %s/bcos_common.py %s/claude-route.json" % (sh(p["fixed"]), sh(p["fixed"])),
        # whatever else is in fixed/ (a file left from before, a __pycache__) is root's too, and no
        # group or other account may change any of it: root imports from this folder.
        "%s -R root:wheel %s && chmod -R go-w %s && chmod 755 %s || fail 'could not give %s to root.' 'run it again.'" % (
            v["chown"], sh(p["fixed"]), sh(p["fixed"]), sh(p["fixed"]), p["fixed"]),
        "cp \"$KIT/machine.json\" %s && %s root:wheel %s && chmod 644 %s" % (sh(p["base"] + "/machine.json"), v["chown"], sh(p["base"] + "/machine.json"), sh(p["base"] + "/machine.json")),
        "[ -f %s ] || cp \"$KIT/settings.json\" %s" % (sh(p["settings"]), sh(p["settings"])),
        "%s %s:staff %s && chmod 644 %s" % (v["chown"], sh(u["maintenance"]), sh(p["settings"]), sh(p["settings"])),
        "ok 'code and keys belong to %s; the fixed scripts and machine.json to root; settings.json to %s'" % (u["bot"], u["maintenance"]),
    ] + private_lines(lay, v) + old_usage_lines(lay, v) + [
        "",
        "echo '4. The one sudoers line'",
        "mkdir -p %s" % sh(os.path.dirname(p["sudoers"])),
        "cp \"$KIT/sudoers\" %s.new && chmod 440 %s.new && %s root:wheel %s.new" % (sh(p["sudoers"]), sh(p["sudoers"]), v["chown"], sh(p["sudoers"])),
        "%s -cf %s.new >/dev/null || { rm -f %s.new; fail 'the sudoers line did not check.' 'tell whoever set this computer up; nothing was changed.'; }" % (v["visudo"], sh(p["sudoers"]), sh(p["sudoers"])),
        "mv %s.new %s" % (sh(p["sudoers"]), sh(p["sudoers"])),
        "ok '%s may run %s/bcos-fixed as root, and nothing else'" % (u["maintenance"], p["fixed"]),
        "",
        "echo '5. Power: start again after a power cut, never sleep'",
        # rule N: the power-cut restart only where the platform has it (a macOS VM's pmset -g cap lists no autorestart)
        "if %s -g cap | grep -qw autorestart; then" % v["pmset"],
        "  %s -a autorestart 1 || fail 'pmset refused autorestart.' 'run it again.'" % v["pmset"],
        "  ok 'autorestart 1'",
        "else",
        "  ok 'this computer cannot start again by itself after a power cut (pmset lists no autorestart); nothing to set'",
        "fi",
        "%s -a sleep 0 && %s -a disksleep 0 || fail 'pmset refused.' 'run it again.'" % (v["pmset"], v["pmset"]),
        "ok 'sleep 0, disksleep 0'",
        "",
        "echo '6. The machines, as LaunchDaemons under %s'" % u["bot"],
        "mkdir -p %s" % sh(p["launchdaemons"]),
        # a loaded machine whose plist is unchanged is left alone; a changed one is booted
        # out, waited for until launchd no longer lists it, then started, with a few tries on launchctl's
        # I/O error; a failure prints launchctl's own words; "paused" only when bcos-fixed pause's marker is there.
        "down=''",
        "name_of() { case \"$1\" in %s *) echo '';; esac; }" % "".join(
            "%s) echo %s;; " % (sh(m["label"]), sh(m["name"])) for m in lay["machines"]),
        "is_paused() { [ -f %s/\"$1\" ] && return 0; n=$(name_of \"$1\"); [ -n \"$n\" ] && grep -qF \"\\\"$n\\\"\" %s 2>/dev/null; }" % (
            sh(p["state"] + "/paused"), sh(p["state"] + "/paused.json")),
        "how_of() { case \"$1\" in %s *) echo 'loaded, unchanged';; esac; }" % "".join(
            "%s) echo %s;; " % (sh(k), sh(w)) for k, w in sorted((schedules or {}).items())),
        "for f in \"$KIT\"/LaunchDaemons/*.plist; do",
        "  [ -f \"$f\" ] || continue",
        "  label=$(basename \"$f\" .plist)",
        "  dest=%s/\"$label.plist\"" % sh(p["launchdaemons"]),
        "  if is_paused \"$label\"; then cp \"$f\" \"$dest\" && %s root:wheel \"$dest\" && chmod 644 \"$dest\"; echo \"  - $label is paused (bcos-fixed pause); left off: sudo %s/bcos-fixed resume \\\"$(name_of \"$label\")\\\"\"; continue; fi" % (
            v["chown"], p["fixed"]),
        "  if [ -f \"$dest\" ] && %s -s \"$f\" \"$dest\" && %s print system/\"$label\" >/dev/null 2>&1; then ok \"$label $(how_of \"$label\")\"; continue; fi" % (v["cmp"], v["launchctl"]),
        "  cp \"$f\" \"$dest\" && %s root:wheel \"$dest\" && chmod 644 \"$dest\" || fail \"could not install $label.plist.\" 'run it again.'" % v["chown"],
        "  if %s print system/\"$label\" >/dev/null 2>&1; then" % v["launchctl"],
        "    %s bootout system/\"$label\" >/dev/null 2>&1" % v["launchctl"],
        "    n=0; while %s print system/\"$label\" >/dev/null 2>&1 && [ $n -lt 30 ]; do %s 1; n=$((n+1)); done" % (v["launchctl"], v["sleep"]),
        "  fi",
        "  tries=0; said=''",
        "  while :; do",
        "    said=$(%s bootstrap system \"$dest\" 2>&1) && break" % v["launchctl"],
        "    tries=$((tries+1)); case \"$said\" in *'Input/output error'*) [ $tries -lt 4 ] && { %s 2; continue; };; esac; break" % v["sleep"],
        "  done",
        "  if %s print system/\"$label\" >/dev/null 2>&1; then ok \"$label started\"; else echo \"  x $label NOT started: launchctl said: ${said:-nothing}\"; down=\"$down $label\"; fi" % v["launchctl"],
        "done",
        "[ -z \"$down\" ] || { echo \"FAILED: not running:$down.\"; echo 'Next: run sudo sh install.sh again; if the same line repeats, sudo %s/bcos-fixed logs <its name> and send what launchctl said to whoever set this computer up.'; exit 3; }" % p["fixed"],
        "",
    ]
    keys = key_list(lay)
    # The install finishes itself (restart, login probe, self-check, acceptance) only when every key it needs is
    # in place; the API key line is only for the switch, so it never holds the tail back. Only a file's presence is
    # tested here, never its content.
    needed = [(service, account) for service, account, what in keys if (service, account) != tuple(C.ROUTE["keychain"])]
    fx = sh(p["fixed"])
    lines.append("missing=''")
    for service, account in needed:
        lines.append("[ -f %s ] || missing=\"$missing \"%s" % (sh(os.path.join(p["keys"], service, account)),
                                                            sh("%s/%s" % (service, account))))
    lines += [
        "if [ -z \"$missing\" ]; then",
        "  echo 'INSTALLED. Every key is in place, so the install finishes itself: restart, login probe, self-check, acceptance.'",
        "  %s/bcos-fixed restart all && %s/bcos-fixed login-probe && %s/bcos-fixed self-check || "
        "echo '  x the finish stopped at the FAILED line above; fix what its Next says, then sudo sh install.sh again'" % (fx, fx, fx),
        "else",
        "  echo 'INSTALLED. Next, in this order (references/set-up-the-company-computer.md, part 3):'",
        "  echo '  the keys:       sudo %s/bcos-fixed install-key --service <service> --account <account>   (one per line below)'" % p["fixed"],
    ]
    for service, account, what in keys:
        lines.append("  echo %s" % sh("                  %s / %s   (%s)" % (service, account, what)))
    lines += [
        "  echo '  then:           sudo sh install.sh again (with every key in place it finishes itself), or by hand: sudo %s/bcos-fixed restart all && sudo %s/bcos-fixed login-probe && sudo %s/bcos-fixed self-check && sudo %s/accept run'" % (
            p["fixed"], p["fixed"], p["fixed"], p["fixed"]),
        "fi",
        "# the acceptance's automatic lines, and its one line",
        "%s/accept run --one-line || true" % fx,
        "exit 0",
        "",
    ]
    return "\n".join(lines), labels


def private_lines(lay, v):
    """The backup's local and off-machine copies open for the bot user only. The
    folders come from each backup's own config (add-machine). A folder that is not there yet is
    skipped (the first run makes it, under the daemon's Umask 077); a share that keeps no modes is said."""
    out = []
    for m in lay["machines"]:
        for d in m.get("private") or []:
            out.append("if [ -d %s ]; then chmod -R go-rwx %s 2>/dev/null && ok %s || echo %s; fi" % (
                sh(d), sh(d), sh("%s: the copies open for %s only" % (d, lay["users"]["bot"])),
                sh("  - %s keeps no modes (a share?): make sure only %s can read it there" % (d, lay["users"]["bot"]))))
    return out


def old_usage_lines(lay, v):
    """A computer installed by an older version had a usage account and its usage program. The
    reader's LaunchDaemon and fixed file are ours: booted out and removed. The account is never
    deleted here (an OS account is the admin's to remove); one line says it is unused and how."""
    plist = os.path.join(lay["paths"]["launchdaemons"], "%s.plist" % OLD_USAGE["label"])
    old_fixed = os.path.join(lay["paths"]["fixed"], OLD_USAGE["fixed_file"])
    return [
        "if [ -f %s ] || %s print system/%s >/dev/null 2>&1; then" % (sh(plist), v["launchctl"], OLD_USAGE["label"]),
        "  %s bootout system/%s >/dev/null 2>&1; rm -f %s %s" % (v["launchctl"], OLD_USAGE["label"], sh(plist), sh(old_fixed)),
        "  ok %s" % sh("the old usage program (usage-reader) is stopped and its LaunchDaemon removed (usage now comes from the bots' own runs)"),
        "fi",
        "rm -f %s" % sh(old_fixed),
        "if %s -u %s >/dev/null 2>&1; then echo %s; fi" % (v["id"], OLD_USAGE["user"], sh(
            "  - the account %s is no longer used; it was left in place. To remove it: sudo sysadminctl -deleteUser %s"
            % (OLD_USAGE["user"], OLD_USAGE["user"]))),
    ]


def key_list(lay):
    """Every key this computer needs. A machine's line comes from its own config, read as the bot
    user; a config that is missing or names no key item stops the list, never drops a line."""
    out = [("claude", "setup-token", "the bots' Claude login: the owner runs `claude setup-token` and pastes what it prints")]
    if lay["heartbeat"].get("keychain_account"):
        out.append((lay["heartbeat"]["keychain_service"], lay["heartbeat"]["keychain_account"],
                    "the heartbeat app's App Secret"))
    for m in lay["machines"]:
        start = len(out)
        where = os.path.join(m["home"], "backup-config.json" if m["kind"] == "backup" else "config.json")
        cfg = bot_json(lay, where)
        if cfg is None:
            raise C.Stop(2, "FAILED: '%s' has no %s, so its key line cannot be listed; nothing was written." % (m["name"], where),
                         "configure it again as the bot user (references/move-a-machine.md, step 3), then write-install again.")
        if m["kind"] == "pipe":
            a = cfg.get("auth") or {}
            out.append((a.get("keychain_service"), a.get("keychain_account"), "%s's App Secret" % m["name"]))
            if cfg.get("source"):
                s = cfg["source"]["auth"]
                out.append((s.get("keychain_service"), s.get("keychain_account"), "%s's source app Secret" % m["name"]))
        elif m["kind"] == "watcher":
            out.append((cfg.get("keychain_service"), cfg.get("keychain_account"), "the Watcher app's App Secret"))
        elif m["kind"] == "gate-bot":
            out.append((cfg.get("keychain_service"), cfg.get("keychain_account"), "%s's App Secret (a Gate bot)" % m["name"]))
        elif m["kind"] in ("support-bot", "auditor"):
            out.append((cfg.get("keychain_service"), cfg.get("keychain_account"),
                        "the %s app's App Secret" % {"support-bot": "Support bot", "auditor": "Auditor"}[m["kind"]]))
        elif m["kind"] == "backup":
            out.append((cfg.get("keychain_service"), cfg.get("keychain_account"), "the backup app's App Secret"))
        blank = [what for service, account, what in out[start:] if not (service and account)]
        if blank:
            raise C.Stop(2, "FAILED: %s names no key item (service and account) for %s; nothing was written." % (where, "; ".join(blank)),
                         "configure '%s' again as the bot user with its key account, then write-install again." % m["name"])
    out.append(C.ROUTE["keychain"] + ("only if the owner turns the API key switch on: the company's Claude Console key",))
    seen, uniq = set(), []
    for item in out:
        if item[:2] not in seen and item[0] and item[1]:
            seen.add(item[:2])
            uniq.append(item)
    return uniq


def source_problem(lay, kit):
    """Root runs what write-install copies into fixed/ and what install.sh does, so the bot
    user must not be able to change any of it. Every source file, this program, the kit folder, and
    every folder above each of them must sit outside the bot user's home, belong to root or to the
    account running this, and be writable by nobody else (a sticky folder such as /tmp aside, where
    no other account can replace what is ours). -> (path, why) or None.

    This catches the mistake of running a copy the bot user can change. It cannot make a copy that
    was already changed honest, which is why the files name the admin account's own copy."""
    me = os.geteuid()
    bot_home = os.path.realpath(lay["homes"]["bot"])
    srcs = [os.path.abspath(__file__), FIXED_SRC, kit] + [FIXED_FROM.get(f) or os.path.join(FIXED_SRC, f) for f in FIXED_FILES]
    seen = set()
    for src in srcs:
        real = os.path.realpath(src)
        if under(real, bot_home):
            return real, "it is inside the bot user's home %s, so the bot user can change what root runs" % bot_home
        chain, d = [real], os.path.dirname(real)
        while d not in chain:
            chain.append(d)
            d = os.path.dirname(d)
        for q in chain:
            if q in seen:
                continue
            seen.add(q)
            try:
                st = os.lstat(q)
            except OSError as exc:
                return q, "it cannot be checked (%s)" % exc.__class__.__name__
            if st.st_uid not in (0, me):
                return q, "it belongs to user id %d, not to root or to the account running this (%d)" % (st.st_uid, me)
            sticky_dir = stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX
            if st.st_mode & 0o022 and not sticky_dir:
                return q, "its group or every account may change it (mode %o)" % (st.st_mode & 0o777)
    return None


LAPTOP_LINE = "this Mac has an internal battery, so it is a laptop: these machines must live on a desktop Mac that never sleeps."


def internal_battery(pmset):
    """True when `pmset -g batt` lists an InternalBattery (a laptop). A pmset that does not answer is not taken as one."""
    code, so, se = C.run([pmset, "-g", "batt"])
    return code == 0 and "InternalBattery" in (so or "")


def verb_write_install(a):
    kit = os.path.abspath(a.kit)
    lay = kit_layout(kit)
    if internal_battery(lay["bins"]["pmset"]):
        return fail(LAPTOP_LINE + " Nothing was written.",
                    "set the company computer up on a desktop Mac (a Mac mini, an iMac or a Mac Studio) that stays on "
                    "(references/set-up-the-company-computer.md, what to buy).")
    if not lay["heartbeat"].get("app_id"):
        return fail("the heartbeat has no app yet.", "python3 company_computer.py set-heartbeat --kit %s ..." % shlex.quote(kit))
    if lay.get("lark_plan") not in LARK_PLANS:
        # a kit made by an older version does not know the plan, and the heartbeat's interval follows it
        hb = lay["heartbeat"]
        return fail("this kit does not know the company's Lark plan (it was made by an older version), and the heartbeat's "
                    "interval follows it (free: every %d seconds, paid: every %d). Nothing was written."
                    % (HEARTBEAT_EVERY["free_plan"], HEARTBEAT_EVERY["paid_plan"]),
                    "python3 company_computer.py set-heartbeat --kit %s --app-id %s --base %s --table %s --lark-plan free|paid "
                    "(ask the owner which), then write-install again." % (shlex.quote(kit), hb.get("app_id"), hb.get("base"), hb.get("table")))
    if any(m["kind"] == "watcher" and "whatsapp" in m.get("routes", []) for m in lay["machines"]):
        return fail("a WhatsApp Watcher is in this kit: it stays on its Mac.", "remove it; references/move-a-machine.md.")
    bad = source_problem(lay, kit)
    if bad:
        return fail("%s: %s. install.sh runs as root and installs the fixed scripts from here; nothing was written."
                    % bad, "run company_computer.py from the admin account's own copy of this skill, owned by you and "
                    "writable by nobody else, never the bot user's clone (references/set-up-the-company-computer.md, Part 2).")
    # a machine added by an older version: its plist has no Umask and a backup has no private folders
    # (both written by add-machine now); brought up here, in memory until nothing refuses
    plists = upgrade_machines(kit, lay)
    # First, before any file is written: the key list reads every machine's config as the bot user
    # and stops on one it cannot read, so a refusal leaves the kit as it was.
    schedules = {}
    for m in lay["machines"]:
        path = os.path.join(kit, "LaunchDaemons", "%s.plist" % m["label"])
        d = next((x for pth, x in plists if pth == path), None)
        if d is None and os.path.exists(path):
            with open(path, "rb") as fh:
                d = plistlib.load(fh)
        if isinstance(d, dict):
            schedules[m["label"]] = unchanged_words(d)
    schedules["%s.heartbeat" % LABEL_PREFIX] = unchanged_words({"StartInterval": every_of(lay)})
    text, labels = install_text(lay, schedules)
    for path, d in plists:
        with open(path, "wb") as fh:
            plistlib.dump(d, fh)
    os.makedirs(os.path.join(kit, "fixed"), exist_ok=True)
    for f in FIXED_FILES:
        shutil.copy2(FIXED_FROM.get(f) or os.path.join(FIXED_SRC, f), os.path.join(kit, "fixed", f))
        os.chmod(os.path.join(kit, "fixed", f), 0o644 if f.endswith((".py", ".json")) else 0o755)
    ld = os.path.join(kit, "LaunchDaemons")
    os.makedirs(ld, exist_ok=True)
    bot = lay["users"]["bot"]
    label = "%s.heartbeat" % LABEL_PREFIX
    with open(os.path.join(ld, "%s.plist" % label), "wb") as fh:
        plistlib.dump(own_plist(lay, label, [os.path.join(lay["paths"]["fixed"], "heartbeat")], bot, every_of(lay),
                                os.path.join(lay["paths"]["logs"], "heartbeat.log")), fh)
    # a kit folder written by an older version still holds the old usage program's plist
    for stale in (os.path.join(ld, "%s.plist" % OLD_USAGE["label"]), os.path.join(kit, "fixed", OLD_USAGE["fixed_file"])):
        if os.path.exists(stale):
            os.unlink(stale)
    with open(os.path.join(kit, "install.sh"), "w") as fh:
        fh.write(text)
    os.chmod(os.path.join(kit, "install.sh"), 0o755)
    with open(os.path.join(kit, "sudoers"), "w") as fh:
        fh.write(sudoers_text(lay))
    C.write_json(os.path.join(kit, "settings.json"), {k: v[0] for k, v in C.SETTINGS.items()})
    # a kit made by an older version: its machine.json is written back in this code's shape, so the copy
    # install.sh puts under the base matches what was installed
    upgraded = lay.get("_upgraded") or []
    if upgraded:
        save(kit, lay)
    return 0, "KIT WRITTEN: %s (%d machine(s), heartbeat every %d seconds on the Lark %s plan; the Chief's alarm " \
        "rings at Last beat + %d minutes). Nothing was installed.%s" % (
        kit, len(lay["machines"]), every_of(lay), lay["lark_plan"], alarm_minutes(lay),
        (" The kit was brought up to this version: %s." % ", ".join(upgraded)) if upgraded else ""), \
        "at the company computer, as the admin account: sudo sh %s" % shlex.quote(os.path.join(kit, "install.sh"))


def verb_show(a):
    lay = kit_layout(os.path.abspath(a.kit))
    print("Computer: %s (%s)%s" % (lay["computer"], lay["slug"], "  [TEST ROOT]" if lay.get("test_mode") else ""))
    print("Accounts: bot %(bot)s, maintenance %(maintenance)s" % lay["users"])
    print("Repos: %s" % "; ".join("%s at %s" % (r["name"], r["branch"]) for r in lay["repos"]))
    print("Heartbeat: %s" % (lay["heartbeat"].get("app_id") or "not set"))
    for m in lay["machines"]:
        print("  %s (%s) %s" % (m["name"], m["kind"], m["label"]))
    for service, account, what in key_list(lay):
        print("  key: %s / %s (%s)" % (service, account, what))
    return 0, "OK", None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("init")
    p.add_argument("--kit", required=True)
    p.add_argument("--computer", required=True)
    p.add_argument("--bot-user", default="_bcosbot")
    p.add_argument("--maintenance-user", default="maintenance")
    p.add_argument("--cos-checkout", required=True)
    p.add_argument("--msb-checkout", required=True)
    p.add_argument("--cos-url", default=COS_URL)
    p.add_argument("--msb-url", default=MSB_URL)
    p.add_argument("--cos-branch", default="main", help="the branch the bots' breakthrough-company-os clone follows")
    p.add_argument("--msb-branch", default="main", help="the branch the bots' my-second-brain clone follows")
    p.add_argument("--lark-plan", choices=LARK_PLANS,
                   help="the company's Lark plan, required: free gives a heartbeat every %d seconds, paid every %d"
                        % (HEARTBEAT_EVERY["free_plan"], HEARTBEAT_EVERY["paid_plan"]))
    p.add_argument("--heartbeat-every", type=int,
                   help="seconds between heartbeats, over the plan's (about 1.15 Lark calls each)")
    p.add_argument("--claude-bin", required=True)
    p.add_argument("--node-bin", required=True)
    p.add_argument("--lark-bin", required=True)
    p.add_argument("--python", default="/usr/bin/python3")
    p.add_argument("--heartbeat-app-id")
    p.add_argument("--heartbeat-base")
    p.add_argument("--heartbeat-table")
    p.add_argument("--root", help=argparse.SUPPRESS)
    p.add_argument("--bin-dir", help=argparse.SUPPRESS)
    p = sub.add_parser("set-heartbeat")
    p.add_argument("--kit", required=True)
    p.add_argument("--app-id", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--table", required=True)
    p.add_argument("--token-url", help=argparse.SUPPRESS)
    p.add_argument("--lark-plan", choices=LARK_PLANS, help="the company's Lark plan; the plan's interval comes with it")
    p.add_argument("--every", type=int, help="seconds between heartbeats, over the plan's (about 1.15 Lark calls each)")
    p.add_argument("--schema", help=argparse.SUPPRESS)
    p = sub.add_parser("add-machine")
    p.add_argument("--kit", required=True)
    p.add_argument("--kind", required=True, choices=["pipe", "watcher", "gate-bot", "backup", "support-bot", "auditor"])
    p.add_argument("--name", required=True)
    p.add_argument("--home", required=True)
    p.add_argument("--state")
    p.add_argument("--schema", help=argparse.SUPPRESS)
    for verb in ("write-install", "show"):
        sub.add_parser(verb).add_argument("--kit", required=True)
    a = ap.parse_args(argv)
    verbs = {"init": verb_init, "set-heartbeat": verb_set_heartbeat, "add-machine": verb_add_machine,
             "write-install": verb_write_install, "show": verb_show}
    try:
        code, line, nxt = verbs[a.verb](a)
    except C.Stop as stop:
        code, line, nxt = stop.code, stop.line, stop.nxt
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    return code


if __name__ == "__main__":
    sys.exit(main())
