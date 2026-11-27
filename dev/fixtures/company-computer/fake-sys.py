#!/usr/bin/env python3
"""Stand-ins for the system commands of a company computer, for dev/company-computer-accept.py only.

One program, copied into a throwaway bin folder under every name the kit's layout uses (`id`, `dscl`,
`sysadminctl`, `fdesetup`, `pmset`, `launchctl`, `visudo`, `chown`, `systemsetup`, `defaults`,
`dseditgroup`, `sysctl`, `stat`, `git`, `sudo`, `cat`, `ls`, `touch`, `env`, `cmp`, `sleep`, `run-as`). It answers from
and writes to the JSON file $FAKE_SYS_STATE, and appends every call to $FAKE_SYS_CALLS. It never runs
a real system command except `git` (on throwaway repositories), `env` (it only sets an environment and
starts what follows) and the program `run-as` and `sudo` hand on to.

The operating system's own permission check cannot be faked by running as another account, so
`run-as`, `cat`, `ls`, `touch` and `sudo` play it from the state:
    "denied_read": [folder, ...]    an account other than the bot user is refused reading under it
    "denied_write": [folder, ...]   the maintenance account is refused writing under it
    "leaky": true                   nothing is refused (to prove the acceptance FAILs on a leak)
    "sudo_allowed": [path, ...]     the only programs `sudo -n` runs for the maintenance account
    "bot_only": [folder, ...]       folders kept at mode 000, opened (0700) only while `run-as` runs a
                                    command as the bot user: a 0700 home owned by another account (R27)
Knobs: "filevault" ("On"/"Off"), "autologin" (a name or null), "remote_login" ("On"/"Off": whether
launchd has com.openssh.sshd loaded),
"boot" (seconds), "launchctl_fail" (a verb that fails), "console" (who is at the screen),
"pmset_cap" (what `pmset -g cap` lists, default with autorestart; `pmset -a` refuses a setting not listed),
"pmset_refuse" (settings `pmset -a` refuses even when listed), "battery" (true: `pmset -g batt` lists an
InternalBattery, a laptop),
"bootout_lingers" (round 8, R43: a job booted out stays listed by `launchctl print` for this many prints, and a
bootstrap while it is listed fails with launchd's I/O error), "bootstrap_io_errors" (this many bootstraps fail
with the I/O error first, then they work), "kickstart_runs" (round 8c: {label: argv}: a kickstart of that loaded
label runs argv once, as the bot user, the way launchd would start the job; its output is dropped).
A loaded job's entry in "loaded" may carry "running" (default true), "runs" (default 1) and
"last_exit" (default 0; null prints launchd's "(never exited)").
"""
import json
import os
import subprocess
import sys

STATE = os.environ.get("FAKE_SYS_STATE", "fake-sys.json")
CALLS = os.environ.get("FAKE_SYS_CALLS")
BOT = os.environ.get("FAKE_BOT_USER", "_bcosbot")
REAL_GIT = "/usr/bin/git"


def load():
    try:
        with open(STATE) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save(s):
    with open(STATE, "w") as fh:
        json.dump(s, fh, indent=1)


def under(path, folders):
    p = os.path.abspath(path)
    return any(p == f or p.startswith(f.rstrip("/") + "/") for f in folders)


def main():
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    as_user = os.environ.get("FAKE_AS_USER", "root")
    if CALLS:
        with open(CALLS, "a") as fh:
            fh.write(json.dumps({"cmd": name, "args": args, "as": as_user}) + "\n")
    s = load()
    users = s.setdefault("users", {})
    leaky = s.get("leaky")

    if name == "run-as":
        user, cmd = args[0], args[1:]
        env = dict(os.environ, FAKE_AS_USER=user)
        if user != BOT and not leaky and cmd and os.path.basename(cmd[0]) == "keyfile-security":
            sys.stderr.write("keyfile-security: this account may not read the key files.\n")
            return 51
        opened = [f for f in s.get("bot_only", []) if user == BOT and os.path.isdir(f)]
        try:
            for f in opened:
                os.chmod(f, 0o700)
            return subprocess.run(cmd, env=env).returncode
        finally:
            for f in opened:
                os.chmod(f, 0o000)
    if name == "sleep":
        return 0
    if name == "cmp":
        try:
            return 0 if open(args[-2], "rb").read() == open(args[-1], "rb").read() else 1
        except OSError:
            return 2
    if name == "env":
        return subprocess.run(["/usr/bin/env"] + args).returncode
    if name == "id":
        if args == ["-u"]:
            print("0")
            return 0
        if args[:1] == ["-u"] and len(args) == 2:
            return 0 if args[1] in users else 1
        return 1
    if name == "dscl":
        if args[1:3] == ["-list", "/Users"]:
            for u, d in sorted(users.items()):
                print("%s %s" % (u, d.get("UniqueID", "")))
            print("root 0")
            return 0
        if args[1] == "-create":
            u = args[2].split("/")[-1]
            users.setdefault(u, {})
            if len(args) >= 5:
                users[u][args[3]] = args[4]
            save(s)
            return 0
        if args[1] == "-read" and args[2] == "/Groups/com.apple.access_ssh":
            # Remote Login's "Only these users" group: the state's list, the maintenance account by default; None = no group
            allow = s.get("ssh_allow", [s.get("maintenance", "maintenance")])
            if allow is None:
                sys.stderr.write("<dscl_cmd> DS Error: -14136 (eDSRecordNotFound)\n")
                return 56
            print("GroupMembership: %s" % " ".join(allow))
            if s.get("ssh_nested"):
                print("NestedGroups: %s" % s["ssh_nested"])
            return 0
        if args[1] == "-read" and args[3:4] == ["accountPolicyData"]:
            # a user's "passwordLastSetTime" (epoch seconds) in the state, printed as dscl prints the policy plist
            t = users.get(args[2].split("/")[-1], {}).get("passwordLastSetTime")
            if t is None:
                sys.stderr.write("No such key: accountPolicyData\n")
                return 181
            import plistlib
            print("accountPolicyData:")
            sys.stdout.write(plistlib.dumps({"creationTime": 1700000000.0, "passwordLastSetTime": float(t)}).decode())
            return 0
        return 1
    if name == "sysadminctl":
        if args[0] == "-addUser":
            users.setdefault(args[1], {"standard": True})
            save(s)
            return 0
        return 1
    if name == "fdesetup":
        if args == ["status"]:
            print("FileVault is %s." % s.get("filevault", "On"))
            return 0
        if args == ["list"]:
            for u in s.get("fv_users", ["admin"]):
                print("%s,ABCDEF00-0000-0000-0000-000000000000" % u)
            return 0
        if args[:2] == ["add", "-usertoadd"]:
            s.setdefault("fv_users", ["admin"]).append(args[2])
            save(s)
            return 0
        return 1
    if name == "defaults":
        if s.get("autologin"):
            print(s["autologin"])
            return 0
        sys.stderr.write("The domain/default pair does not exist\n")
        return 1
    if name == "systemsetup":
        print("Remote Login: %s" % s.get("remote_login", "On"))
        return 0
    if name == "dseditgroup":
        return 0
    if name == "chown":
        s.setdefault("chowns", []).append(args)
        save(s)
        return 0
    if name == "visudo":
        text = open(args[-1]).read()
        lines = [x for x in text.splitlines() if x and not x.startswith("#")]
        return 0 if len(lines) == 1 and "NOPASSWD:" in lines[0] else 1
    if name == "pmset":
        if args == ["-g"]:
            print("System-wide power settings:\nCurrently in use:\n standby              0")
            for k, v in sorted(s.get("pmset", {}).items()):
                print(" %-20s %s" % (k, v))
            return 0
        cap = s.get("pmset_cap", ["displaysleep", "disksleep", "sleep", "womp", "autorestart"])
        if args == ["-g", "batt"]:
            # "battery": true plays a laptop (an internal battery), else a desktop on AC power
            print("Now drawing from 'AC Power'")
            if s.get("battery"):
                print(" -InternalBattery-0 (id=4653155)\t100%; charged; 0:00 remaining present: true")
            return 0
        if args == ["-g", "cap"]:
            print("Capabilities for AC Power:")
            for k in cap:
                print(" %s" % k)
            return 0
        if args[0] == "-a":
            pairs = list(zip(args[1::2], args[2::2]))
            if any(k in s.get("pmset_refuse", []) or k not in cap for k, v in pairs):
                sys.stderr.write("pmset: Error setting %s\n" % " ".join(args[1:]))
                return 1
            for k, v in pairs:
                s.setdefault("pmset", {})[k] = v
            save(s)
            return 0
        return 1
    if name == "launchctl":
        verb = args[0]
        if verb == s.get("launchctl_fail"):
            sys.stderr.write("Bootstrap failed: 5: Input/output error\n")
            return 5
        loaded = s.setdefault("loaded", {})
        linger = s.setdefault("lingering", {})
        if verb == "bootstrap":
            label = os.path.basename(args[2])[:-6]
            if label in s.get("disabled", []):
                sys.stderr.write("Bootstrap failed: 119: Service is disabled\n")
                return 119
            if linger.get(label, 0) > 0 or s.get("bootstrap_io_errors", 0) > 0:
                if not linger.get(label, 0):
                    s["bootstrap_io_errors"] -= 1
                save(s)
                sys.stderr.write("Bootstrap failed: 5: Input/output error\n")
                return 5
            loaded[label] = {"runs": 1}
        elif verb == "bootout":
            label = args[1].split("/", 1)[1]
            if loaded.pop(label, None) is None:
                save(s)
                return 3
            if s.get("bootout_lingers"):
                linger[label] = int(s["bootout_lingers"])
        elif verb == "kickstart":
            label = args[-1].split("/", 1)[1]
            if label not in loaded:
                return 113
            loaded[label]["runs"] = loaded[label].get("runs", 0) + 1
            job = (s.get("kickstart_runs") or {}).get(label)
            if job:
                save(s)  # the job reads and writes this state itself (sysctl, run-as)
                subprocess.run(job, env=dict(os.environ, FAKE_AS_USER=BOT), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
                return 0
        elif verb == "disable":
            s.setdefault("disabled", []).append(args[1].split("/", 1)[1])
        elif verb == "enable":
            lab = args[1].split("/", 1)[1]
            s["disabled"] = [x for x in s.get("disabled", []) if x != lab]
        elif verb == "print":
            label = args[1].split("/", 1)[1]
            if label == "com.openssh.sshd":
                return 0 if s.get("remote_login", "On") == "On" else 113
            if linger.get(label, 0) > 0:
                linger[label] -= 1
                save(s)
                print("%s = {\n\tstate = exiting\n}" % label)
                return 0
            if label not in loaded:
                return 113
            last = loaded[label].get("last_exit", 0)
            print("%s = {\n\tstate = %s\n\truns = %d\n\tlast exit code = %s\n}" % (
                label, "running" if loaded[label].get("running", True) else "not running", loaded[label].get("runs", 1),
                "(never exited)" if last is None else last))
            return 0
        save(s)
        return 0
    if name == "sysctl":
        print("{ sec = %d, usec = 0 } Thu Nov 19 00:00:00 2026" % s.get("boot", 1000))
        return 0
    if name == "stat":
        print(s.get("console", "root"))
        return 0
    if name == "git":
        return subprocess.run([REAL_GIT] + args).returncode
    if name == "cat":
        if as_user != BOT and not leaky and under(args[-1], s.get("denied_read", [])):
            sys.stderr.write("cat: %s: Permission denied\n" % args[-1])
            return 1
        try:
            sys.stdout.write(open(args[-1]).read())
            return 0
        except FileNotFoundError:
            sys.stderr.write("cat: %s: No such file or directory\n" % args[-1])
            return 1
        except OSError:
            sys.stderr.write("cat: %s: Permission denied\n" % args[-1])
            return 1
    if name == "ls":
        if as_user != BOT and not leaky and under(args[-1], s.get("denied_read", [])):
            sys.stderr.write("ls: %s: Permission denied\n" % args[-1])
            return 1
        print("\n".join(sorted(os.listdir(args[-1]))))
        return 0
    if name == "touch":
        if as_user == s.get("maintenance", "maintenance") and not leaky and under(args[-1], s.get("denied_write", [])):
            sys.stderr.write("touch: %s: Permission denied\n" % args[-1])
            return 1
        open(args[-1], "a").close()
        return 0
    if name == "sudo":
        cmd = [a for a in args if a != "-n"]
        if not leaky and cmd[0] not in s.get("sudo_allowed", []):
            sys.stderr.write("sudo: a password is required\n")
            return 1
        return subprocess.run(cmd, env=dict(os.environ, FAKE_AS_USER="root")).returncode
    sys.stderr.write("fake-sys: no stand-in for %s\n" % name)
    return 127


if __name__ == "__main__":
    sys.exit(main())
