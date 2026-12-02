#!/usr/bin/env python3
"""local_code.py: the machines on this Mac, and whether each one runs this skill's code. Read only.

It finds the machines the way local_status.py does (this Mac's LaunchAgents: com.breakthrough-company-os.*
and com.my-second-brain.backup, each home read out of its plist), then sweeps the default home folders
for a machine that was stopped the documented way (its plist moved out of LaunchAgents) and shows it as
"not loaded". It asks each machine's own program, the SKILL's copy, `code-status --home <home>`: the
same file-by-file comparison apply-code uses. The backup is asked through my-second-brain's own
backup.py when that skill is installed here. It changes nothing, never asks Lark, never opens a key, a
login or a state folder.

    python3 local_code.py                  one line per machine, then the words when any is behind
    python3 local_code.py --json           every machine with its findings
    python3 local_code.py --state <file>   the Chief's registry state file, so the backup's copy of it is
                                           compared too (a backup installed from my-second-brain v5.3.0 on
                                           records its own and needs no flag)

EXIT 0 every machine current (or none here) · 1 at least one is behind
"""
import argparse
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import local_status as LS  # noqa: E402  the one finder of this Mac's machines

ROOT = "~/Library/Application Support/breakthrough-company-os"
# kind -> the default home folders a stopped machine of that kind is found in
SWEEP = {"pipe": "pipes/*", "remote-port": "remote-port/*", "watcher": "watcher", "gate-bot": "gate-bot/*",
         "support-bot": "support-bot", "auditor": "auditor"}
BACKUP_HOME = "~/Library/Application Support/my-second-brain/backup"
MSB_BACKUP = "~/.claude/skills/my-second-brain/scripts/backup/backup.py"
WORDS_EN, WORDS_ZH = "apply the new version to my machines", "把新版套到我的机器上"


def home_of(kind, d):
    args = [str(x) for x in d.get("ProgramArguments") or []]
    if kind == "backup":
        return d.get("WorkingDirectory")
    return LS.arg_after(args, "--home") or d.get("WorkingDirectory")


def find(agents):
    """[(label, kind, home, loaded)]: LaunchAgents first, then the default homes nobody loaded."""
    out, seen = [], set()
    for label, kind, d in LS.machines(agents):
        h = home_of(kind, d)
        if h and (kind in LS.PROGRAMS or kind == "backup"):
            out.append((label, kind, h, True))
            if h:
                seen.add(os.path.realpath(h))
    for kind, pattern in SWEEP.items():
        for h in sorted(glob.glob(os.path.join(os.path.expanduser(ROOT), pattern))):
            if os.path.isdir(os.path.join(h, "code")) and os.path.realpath(h) not in seen:
                out.append(("(not loaded)", kind, h, False))
                seen.add(os.path.realpath(h))
    b = os.path.expanduser(BACKUP_HOME)
    if os.path.isfile(os.path.join(b, "backup", "backup.py")) and os.path.realpath(b) not in seen:
        out.append(("(not loaded)", "backup", b, False))
    return out


def ask(kind, home, python, state, msb_backup):
    """(finding, lines) from the machine's own program: current, behind, unknown."""
    if kind == "backup":
        prog = os.path.expanduser(msb_backup)
        if not os.path.isfile(prog):
            return "unknown", ["my-second-brain is not installed here, so the backup cannot be compared."]
        argv = [python, prog, "code-status", "--home", home] + (["--state", state] if state else [])
    else:
        folder, prog = LS.PROGRAMS[kind]
        argv = [python, os.path.join(SCRIPTS, folder, prog), "code-status", "--home", home]
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                           universal_newlines=True, timeout=120)
        rc, text = p.returncode, p.stdout or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unknown", ["could not be asked (%s)." % exc.__class__.__name__]
    lines = [x for x in text.splitlines() if x.strip()]
    if rc == 0:
        return "current", lines
    if rc == 1:
        return "behind", lines
    return "unknown", lines or ["no answer (exit %s)" % rc]


def main(argv=None):
    ap = argparse.ArgumentParser(description="The machines on this Mac, and whether each runs this skill's code.")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--state", help="the Chief's registry state file, for the backup's copy of it")
    ap.add_argument("--agents-dir", help=argparse.SUPPRESS)
    ap.add_argument("--python", help=argparse.SUPPRESS)
    ap.add_argument("--msb-backup", default=MSB_BACKUP, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    agents = a.agents_dir or os.path.expanduser("~/Library/LaunchAgents")
    python = a.python or sys.executable
    rows = []
    for label, kind, home, loaded in find(agents):
        finding, lines = ask(kind, home, python, a.state, a.msb_backup)
        rows.append({"label": label, "kind": kind, "home": home, "loaded": loaded, "code": finding, "lines": lines})
    if a.json:
        print(json.dumps({"computer": "this Mac", "machines": rows}, ensure_ascii=False))
    elif not rows:
        print("No machines on this Mac.")
    else:
        for r in rows:
            why = ""
            if r["code"] != "current":
                detail = [x.strip() for x in r["lines"][1:] if x.startswith("  ") and ": " in x]
                why = (": " + "; ".join(detail[:4]) + (" ..." if len(detail) > 4 else "")) if detail else \
                    (": " + r["lines"][0] if r["lines"] else "")
            print("%s (%s), %s%s: %s%s" % (r["kind"], os.path.basename(r["home"].rstrip("/")),
                                          "loaded" if r["loaded"] else "not loaded",
                                          "" if r["label"].startswith("(") else " as " + r["label"],
                                          {"current": "current", "behind": "older than the skill",
                                           "unknown": "not compared"}[r["code"]], why))
        if any(r["code"] == "behind" for r in rows):
            print("Say: \"%s\" (%s). Nothing was changed." % (WORDS_EN, WORDS_ZH))
    return 1 if any(r["code"] == "behind" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
