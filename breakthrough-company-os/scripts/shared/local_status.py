#!/usr/bin/env python3
"""local_status.py: the machines installed on this Mac, and which of them stopped. Read only.

It finds the machines from this Mac's LaunchAgents (com.breakthrough-company-os.*, and
com.my-second-brain.backup), asks each one its own `status`, the same verb its install prints, and
says which stopped. It never asks Lark, never opens a key, a login or a machine's state folder, and
changes nothing. The Chief's Session open runs it, so a machine that stopped on this Mac is the
first line of the morning; the dashboard (dashboard.py) shows the same reading.

    python3 local_status.py           one line per stopped machine; nothing when every machine runs
    python3 local_status.py --json    every machine, for the dashboard

A machine is "stopped" when its own status says it is not working, or a scheduled one (a Pipe, the
backup) is past its due time by more than two of its own tries. A scheduled machine between runs is
idle, not stopped.

EXIT 0 always (a stopped machine is a line, never an error)
"""
import argparse
import json
import os
import plistlib
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
FIXED = os.path.join(SCRIPTS, "company-computer", "fixed")
PREFIX = "com.breakthrough-company-os."
BACKUP_LABEL = "com.my-second-brain.backup"
# kind -> this skill's own program for it; each takes `status --home <home>`
PROGRAMS = {"pipe": ("pipe", "pipe.py"), "watcher": ("watcher", "watcher.py"), "gate-bot": ("gate-bot", "gate_bot.py"),
            "support-bot": ("support-bot", "support_bot.py"), "auditor": ("auditor", "auditor.py"),
            "remote-port": ("remote-port", "remote_port.py")}
SCHEDULED = ("pipe", "backup", "auditor")
NOT_INSTALLED = "No company OS skill here: nothing to check."


def kind_of(label):
    if label == BACKUP_LABEL:
        return "backup"
    if not label.startswith(PREFIX) or label.endswith(".vault-probe"):
        return None
    rest = label[len(PREFIX):]
    for k in PROGRAMS:
        if rest == k or rest.startswith(k + "."):
            return k
    return None


def arg_after(args, flag):
    try:
        return args[args.index(flag) + 1]
    except (ValueError, IndexError):
        return None


def machines(agents):
    """[(label, kind, plist dict)] of this Mac's LaunchAgents that are ours."""
    out = []
    try:
        names = sorted(os.listdir(agents))
    except OSError:
        return out
    for n in names:
        if not n.endswith(".plist"):
            continue
        k = kind_of(n[:-len(".plist")])
        if not k:
            continue
        try:
            with open(os.path.join(agents, n), "rb") as fh:
                d = plistlib.load(fh)
        except (OSError, ValueError, plistlib.InvalidFileException):
            d = {}
        out.append((n[:-len(".plist")], k, d if isinstance(d, dict) else {}))
    return out


def status_argv(kind, d, python):
    """The machine's own status command, from its schedule: this skill's program with --home for ours, the
    backup's own backup.py with --config."""
    args = [str(x) for x in d.get("ProgramArguments") or []]
    if kind == "backup":
        script = next((x for x in args if x.endswith("backup.py")), None)
        config = arg_after(args, "--config")
        return [python, script, "status", "--config", config] if script and config else None
    home = arg_after(args, "--home") or d.get("WorkingDirectory")
    folder, prog = PROGRAMS[kind]
    return [python, os.path.join(SCRIPTS, folder, prog), "status", "--home", home] if home else None


def read_all(agents, python):
    """Every machine here, each as bcos_common.machine_view gives it (the company computer's reading too)."""
    sys.path.insert(0, FIXED)
    import bcos_common as C  # the one place a machine's own status becomes running, idle or failed
    out = []
    for label, kind, d in machines(agents):
        m = {"name": label, "kind": kind}
        argv = status_argv(kind, d, python)
        if not argv:
            s, text = {"code": None, "working": False, "said": "its schedule names no home to ask"}, ""
        else:
            code, so, se = C.run(argv, timeout=60)
            tail = ((so or se or "").strip().splitlines() or [""])[-1]
            working = code == 0 or (code == 5 and kind in ("pipe", "auditor"))
            said = None if working else ((C.first_line(so) or tail).strip()[:200] or "no answer (exit %s)" % code)
            s, text = {"code": code, "working": working, "said": said}, so
        due = arg_after([str(x) for x in d.get("ProgramArguments") or []], "--if-due") if kind == "backup" else None
        every = d.get("StartInterval") if isinstance(d.get("StartInterval"), int) else None
        mv = C.machine_view(m, s, kind in SCHEDULED, text=text, every=every, due=due)
        mv["label"] = label
        mv["code"] = s["code"]
        out.append(mv)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="The machines on this Mac, and which stopped. Read only.")
    ap.add_argument("--json", action="store_true", help="every machine, for the dashboard")
    ap.add_argument("--agents-dir", help=argparse.SUPPRESS)
    ap.add_argument("--python", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not os.path.isfile(os.path.join(FIXED, "bcos_common.py")):
        print(NOT_INSTALLED)
        return 0
    agents = a.agents_dir or os.path.expanduser("~/Library/LaunchAgents")
    try:
        rows = read_all(agents, a.python or sys.executable)
    except Exception as exc:  # a reader never stops a Session's morning
        print("This Mac's machines could not be read (%s)." % exc.__class__.__name__)
        return 0
    if a.json:
        print(json.dumps({"computer": "this Mac", "machines": rows}, ensure_ascii=False))
        return 0
    for r in rows:
        if r["state"] == "failed":
            print("Stopped on this Mac: %s (%s): %s%s" % (r["label"], r["kind"], r["words"],
                                                         ("; last activity: %s" % r["last_activity"]) if r.get("last_activity") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
