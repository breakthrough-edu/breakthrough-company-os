#!/usr/bin/env python3
"""machine_code.py: does a machine on this Mac run this skill's code, and the way it takes a new version.

A machine (Pipe, Remote Port, Watcher, Gate bot, Support bot, Auditor) never runs the skill's own files:
prepare-schedule copies them into <home>/code, and `npx skills update` never touches that copy. It was ruled
on 2026-12-02 how that copy is found to be old and how it takes a new one:

  * Found by comparing bytes, not version numbers. Each machine program lists what install would write
    today (its code plan) and this module compares that list with <home>/code, run from the SKILL's copy
    of the program, never the installed one. Findings per file: current, differs, missing, extra,
    changed by hand (the last only when <home>/code/.installed.json, written at every install, shows the
    file changed after it was installed). The plist and claude-settings.json are generated at install
    and never judge "behind"; they are regenerated when the new version is applied.
  * Applied only on the owner's words, "apply the new version to my machines" (「把新版套到我的机器上」),
    by `apply-code`: refuse while a job is in flight; never a Remote Port from a session that came in
    through it; build the new code in code.new/, keep the old in code.previous/ (one generation, with the
    plist, claude-settings.json and config.json it ran with; never state/ or logins/); regenerate; restart a
    daemon the owner already loaded (`launchctl kickstart -k`: the polite SIGTERM, then a kill after
    launchd's exit timeout, measured at 5 seconds on 2026-12-02); an interval job is not restarted; when
    the regenerated plist differs from the loaded one, nothing is restarted and the reload lines are
    printed for the owner (first loads and reloads stay his); prove with the machine's own check; compare
    again; say the one dated line for the vault's machine-installs note. A failed proof offers
    `apply-code --rollback`, never runs it alone.

Nothing in this file is copied into a machine's home: it is used only by the skill's own programs.
"""
import datetime
import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import time

INSTALLED = ".installed.json"
PREVIOUS, NEW, SWAP = "code.previous", "code.new", "code.swap"
WORDS_EN, WORDS_ZH = "apply the new version to my machines", "把新版套到我的机器上"
KEPT = ("config.json", "claude-settings.json")  # beside the plists, kept with the code they ran with
PENDING = ".proof-pending"  # written when the owner must reload first: the next apply proves without swapping
IGNORED = (INSTALLED, PENDING, ".DS_Store")
EXIT_OK, EXIT_BEHIND, EXIT_USAGE, EXIT_PROOF, EXIT_BUSY, EXIT_RELOAD = 0, 1, 2, 3, 4, 5


# [the plan and the comparison]

def digest(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def source_digest(src):
    """src is a path in the skill, or ("text", the exact text install writes)."""
    if isinstance(src, tuple):
        return hashlib.sha256(src[1].encode("utf-8")).hexdigest()
    return digest(src)


def write_plan(plan, code_dir):
    """Carry out a code plan: every file into code_dir, then the record of what was written."""
    for rel, src in plan:
        dest = os.path.join(code_dir, rel)
        os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
        if isinstance(src, tuple):
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(src[1])
        else:
            shutil.copy2(src, dest)
    record = {"installed_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "files": {rel: digest(os.path.join(code_dir, rel)) for rel, _ in plan}}
    with open(os.path.join(code_dir, INSTALLED), "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    return code_dir


def findings(code_dir, plan):
    """({path in code/: finding}, install date or None). Read only."""
    try:
        with open(os.path.join(code_dir, INSTALLED), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        rec = {}
    was = rec.get("files") if isinstance(rec.get("files"), dict) else {}
    out = {}
    for rel, src in plan:
        here = digest(os.path.join(code_dir, rel))
        if here is None:
            out[rel] = "missing"
        elif here == source_digest(src):
            out[rel] = "current"
        elif rel in was and was[rel] != here:
            out[rel] = "changed by hand"
        else:
            out[rel] = "differs"
    planned = {rel for rel, _ in plan}
    for root, dirs, files in os.walk(code_dir):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), code_dir)
            if rel not in planned and f not in IGNORED and not f.endswith(".pyc"):
                out[rel] = "extra"
    return out, rec.get("installed_at")


def behind_files(code_dir, plan):
    found, _ = findings(code_dir, plan)
    return {f: v for f, v in found.items() if v != "current"}


def reload_pending(home, label, loaded):
    """True when the owner still has to reload: an apply said RELOAD NEEDED, or the plist in the home is not the
    one loaded."""
    if os.path.isfile(os.path.join(home, "code", PENDING)):
        return True
    return bool(loaded) and read_plist(os.path.join(home, "%s.plist" % label)) != read_plist(loaded_plist(label))


def report(home, plan, name, loaded, label=None):
    """(behind, lines) for code-status."""
    code_dir = os.path.join(home, "code")
    found, when = findings(code_dir, plan)
    bad = {f: v for f, v in found.items() if v != "current"}
    if not os.path.isdir(code_dir):
        return False, ["NOT INSTALLED: '%s' has no code folder in %s." % (name, home)]
    pending = bool(label) and reload_pending(home, label, loaded)
    if not bad and pending:
        return True, ["RELOAD PENDING: '%s' has its code in place, but its launchd file was not reloaded yet, so it "
                      "still runs the old way." % name, "Schedule: loaded.",
                      "Say: \"%s\" (%s): it prints the three reload lines again, then proves it." % (WORDS_EN, WORDS_ZH)]
    if not bad:
        lines = ["CODE: current: '%s' runs the same code as this skill." % name]
    else:
        lines = ["CODE: older than the skill: %d file(s) in %s are not this skill's." % (len(bad), code_dir)]
        lines += ["  %s: %s" % (f, v) for f, v in sorted(bad.items())]
        if not when and any(v == "differs" for v in bad.values()):
            lines.append("  It was installed before installs kept a record, so a file that differs may be an older "
                         "version or someone's own edit; applying keeps the old folder either way.")
        if any(v == "changed by hand" for v in bad.values()):
            lines.append("  Someone changed a file by hand after it was installed: applying replaces it (the old one "
                         "is kept in %s), so it is asked about on its own." % PREVIOUS)
    if pending:
        lines.append("RELOAD PENDING: its launchd file was not reloaded yet, so it still runs the old way.")
    lines.append("Schedule: %s." % ("loaded" if loaded else
                                    "not loaded (nothing restarts it; applying only replaces its files)"))
    if bad:
        lines.append("Say: \"%s\" (%s). Nothing was changed." % (WORDS_EN, WORDS_ZH))
    return bool(bad), lines


def status_line(home, plan):
    """The one line each machine's status adds when run from the skill: None when current."""
    try:
        bad = behind_files(os.path.join(home, "code"), plan)
    except Exception:
        return None
    if not os.path.isdir(os.path.join(home, "code")):
        return None
    if not bad and os.path.isfile(os.path.join(home, "code", PENDING)):
        return "Code: the new version waits for its launchd file to be reloaded. Say: \"%s\" (%s)." % (WORDS_EN, WORDS_ZH)
    if not bad:
        return None
    hand = len([v for v in bad.values() if v == "changed by hand"])
    return "Code: older than the skill, %d file(s) differ%s. Say: \"%s\" (%s)." % (
        len(bad), " (%d changed by hand)" % hand if hand else "", WORDS_EN, WORDS_ZH)


def gap_warning(home, plan):
    """One line for a verb from a newer skill run against a machine whose code is older: warn, never refuse."""
    line = status_line(home, plan)
    if line:
        return "Note: this machine runs older code than this skill; this verb works on it as it is. " + \
            line.split(". Say:")[0].replace("Code: older than the skill, ", "(") + ")."
    return None


# [launchd, read and restart only]

def launchctl_bin(given=None):
    return given or os.environ.get("BCOS_LAUNCHCTL") or "/bin/launchctl"


def agents_dir():
    return os.path.expanduser("~/Library/LaunchAgents")


def loaded_plist(label):
    return os.path.join(agents_dir(), "%s.plist" % label)


def is_loaded(label):
    return os.path.isfile(loaded_plist(label))


def read_plist(path):
    try:
        with open(path, "rb") as fh:
            return plistlib.load(fh)
    except Exception:
        return None


def reload_lines(home, label):
    agent = "~/Library/LaunchAgents/%s.plist" % label
    return ["launchctl bootout gui/$(id -u)/%s" % label,
            "cp %s %s" % (shlex.quote(os.path.join(home, "%s.plist" % label)), agent),
            "launchctl bootstrap gui/$(id -u) %s" % agent]


def kickstart(label, launchctl=None):
    try:
        p = subprocess.run([launchctl_bin(launchctl), "kickstart", "-k", "gui/%d/%s" % (os.getuid(), label)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
        return p.returncode == 0, (p.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def ancestors():
    """This process's parent chain, pids, nearest first."""
    out, pid = [], os.getppid()
    for _ in range(64):
        if pid <= 1 or pid in out:
            break
        out.append(pid)
        try:
            p = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
            pid = int((p.stdout or "0").strip() or 0)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            break
    return out


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def live_beat(home, stale=180):
    """The heartbeat when it is fresh and its process is alive, else None: a stopped or crashed machine's last
    beat never makes it look busy."""
    hb = read_json(os.path.join(home, "state", "heartbeat.json"))
    try:
        at = datetime.datetime.fromisoformat(str(hb.get("at")).replace("Z", "+00:00")).timestamp()
        os.kill(int(hb.get("pid")), 0)
    except (ValueError, TypeError, OSError):
        return None
    return hb if time.time() - at < stale else None


def came_through(home):
    """True when this process runs under the machine's own daemon (a session that came in through it)."""
    pid = read_json(os.path.join(home, "state", "heartbeat.json")).get("pid")
    try:
        return bool(pid) and int(pid) in ancestors()
    except (TypeError, ValueError):
        return False


# [apply]

def _move_set(home, labels, dest, code_from):
    """Move code_from into dest/code and copy the plists and KEPT files beside it."""
    os.makedirs(dest, mode=0o700)
    os.rename(code_from, os.path.join(dest, "code"))
    for name in KEPT + tuple("%s.plist" % l for l in labels):
        if os.path.isfile(os.path.join(home, name)):
            shutil.copy2(os.path.join(home, name), os.path.join(dest, name))


def repair_interrupted(home):
    """A session that died in the middle of a swap leaves no code/: finish the swap when the new code is there,
    else put the kept code back. Says what it did."""
    code_dir = os.path.join(home, "code")
    if os.path.isdir(code_dir):
        return None
    for src, kind, words in (
            (os.path.join(home, NEW), "new", "finished a swap that was interrupted: the new code is in place"),
            (os.path.join(home, SWAP, "code"), "undo", "undid a rollback that was interrupted: the code that was running is back"),
            (os.path.join(home, PREVIOUS, "code"), "undo", "put back the code kept from before an interrupted swap")):
        if os.path.isdir(src):
            os.rename(src, code_dir)
            print("REPAIRED: %s (%s)." % (words, code_dir))
            return kind
    return None


def _drop(path):
    if os.path.islink(path):
        raise RuntimeError("%s is a link, not this program's own folder" % path)
    if os.path.isdir(path):
        shutil.rmtree(path)


def wait_for_new_daemon(home, old_pid, seconds):
    """Wait for a fresh heartbeat from a pid other than old_pid. -> (new pid or None, status dict)."""
    end = time.time() + seconds
    while True:
        hb = read_json(os.path.join(home, "state", "heartbeat.json"))
        pid = hb.get("pid")
        alive = False
        try:
            os.kill(int(pid), 0)
            alive = True
        except (TypeError, ValueError, OSError):
            pass
        if pid and pid != old_pid and alive:
            return pid, read_json(os.path.join(home, "state", "status.json"))
        if time.time() >= end:
            return None, read_json(os.path.join(home, "state", "status.json"))
        time.sleep(1)


def log_size(path):
    try:
        return os.path.getsize(path) if path else None
    except OSError:
        return None


def log_since(path, size):
    if size is None or not path:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            fh.seek(size)
            return fh.read()
    except OSError:
        return None


def apply_code(m, rollback=False, launchctl=None, wait=90, check_with=None):
    """m: what the machine program knows about itself:
         home, name, kind, labels (main first), daemon (bool), plan (the code plan),
         busy (callable -> a reason or None), regenerate (callable(home) -> None, writes the plists and settings),
         check (argv list: the machine's own check), log_file (or None), lock (callable -> an open lock or None,
         for an interval job's run lock; None when the machine has none), proof_extra (list of (words, argv)),
         check_note (what the check does that a person notices, said before it runs).
       -> exit code; prints every line."""
    home, name, labels = m["home"], m["name"], m["labels"]
    code_dir = os.path.join(home, "code")
    previous = os.path.join(home, PREVIOUS)
    repaired = repair_interrupted(home)
    if repaired == "new":  # the new code was already in place: write what it starts with, then go on as an apply
        m["regenerate"]()
        return after_swap(m, False, is_loaded(labels[0]), launchctl, wait, check_with)
    if not os.path.isdir(code_dir):
        print("FAILED: '%s' has no code folder in %s; nothing to apply to." % (name, home))
        print("Next: install it first, with its add-a-... reference.")
        return EXIT_USAGE
    if m["kind"] == "remote-port" and came_through(home):
        print("REFUSED: this session came in through this Remote Port; applying would restart the Remote Port it runs "
              "inside. Nothing was changed.")
        print("Next: apply it at the computer itself, in a Claude Code session opened there.")
        return EXIT_USAGE
    if rollback and not os.path.isdir(os.path.join(previous, "code")):
        print("FAILED: there is no earlier copy in %s to go back to." % previous)
        print("Next: nothing to roll back; code-status says where '%s' stands." % name)
        return EXIT_USAGE
    loaded = is_loaded(labels[0])
    pending = os.path.isfile(os.path.join(code_dir, PENDING))
    if pending and not rollback:  # the last apply or rollback is waiting for the owner's reload: prove, never swap
        return prove_after_reload(m, loaded, check_with)
    if not rollback and not behind_files(code_dir, m["plan"]):
        print("CURRENT: '%s' already runs this skill's code; nothing was changed." % name)
        return EXIT_OK
    why = m["busy"]()
    if why:
        print("BUSY: '%s' %s; nothing was changed." % (name, why))
        print("Next: wait for it to finish (status says when), then say the words again.")
        return EXIT_BUSY
    lock = m["lock"]() if m.get("lock") else None
    if m.get("lock") and lock is None:
        print("BUSY: '%s' is running right now; nothing was changed." % name)
        print("Next: wait for the run to finish, then say the words again.")
        return EXIT_BUSY
    try:
        staged = os.path.join(home, NEW)
        _drop(staged)
        if rollback:
            swap = os.path.join(home, SWAP)
            _drop(swap)
            _move_set(home, labels, swap, code_dir)            # what runs now: kept as the next "previous"
            os.rename(os.path.join(previous, "code"), code_dir)  # the earlier code back in place
            for f in os.listdir(previous):                      # and the plists and settings it ran with;
                if f != "config.json":                          # never the config: a pairing made since stays
                    shutil.copy2(os.path.join(previous, f), os.path.join(home, f))
            _drop(previous)
            os.rename(swap, previous)
        else:
            write_plan(m["plan"], staged)
            _drop(previous)
            _move_set(home, labels, previous, code_dir)
            os.rename(staged, code_dir)
            m["regenerate"]()
        try:  # a reload the kept code once waited for is not this one's
            os.unlink(os.path.join(previous, "code", PENDING))
        except OSError:
            pass
    finally:
        if lock is not None:
            lock.close()
    return after_swap(m, rollback, loaded, launchctl, wait, check_with)


def after_swap(m, rollback, loaded, launchctl, wait, check_with):
    """Everything after the swap: the launchd file, the restart, the proof."""
    home, name, labels = m["home"], m["name"], m["labels"]
    code_dir, previous = os.path.join(home, "code"), os.path.join(home, PREVIOUS)
    word = "ROLLED BACK" if rollback else "APPLIED"
    print("%s: '%s' now has %s in %s; the code it had before is kept in %s." % (
        word, name, "the code it ran before this apply" if rollback else "this skill's code", code_dir, previous))
    new_plist = read_plist(os.path.join(home, "%s.plist" % labels[0]))
    old_plist = read_plist(loaded_plist(labels[0])) if loaded else None
    if loaded and new_plist != old_plist:
        print("RELOAD NEEDED: the launchd file of '%s' changed, so a restart would keep running the old one. Nothing was "
              "restarted. Run these three lines yourself, in Terminal:" % name)
        for line in reload_lines(home, labels[0]):
            print("    " + line)
        print("Next: after the reload, say the words again: it then proves '%s' and compares once more." % name)
        with open(os.path.join(code_dir, PENDING), "w") as fh:
            json.dump({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                       "after": "rollback" if rollback else "apply"}, fh)
        return EXIT_RELOAD
    log_at = log_size(m.get("log_file"))
    if m["daemon"]:
        if not loaded:
            print("  Not loaded: nothing was restarted; the new code runs when the owner starts it.")
        else:
            old_pid = read_json(os.path.join(home, "state", "heartbeat.json")).get("pid")
            done, said = kickstart(labels[0], launchctl)
            if not done:
                print("FAILED: launchctl did not restart '%s' (%s)." % (name, said[:200]))
                print("Next: launchctl kickstart -k gui/$(id -u)/%s, then say the words again." % labels[0])
                return EXIT_PROOF
            pid, st = wait_for_new_daemon(home, old_pid, wait)
            if not pid:
                print("FAILED: '%s' did not come back within %d seconds (status: %s%s)." % (
                    name, wait, st.get("state", "none"), ": " + st["reason"] if st.get("reason") else ""))
                print("Next: read its log; to go back to the code it ran before, say so and run "
                      "apply-code --rollback --home %s." % shlex.quote(home))
                return EXIT_PROOF
            print("  Restarted: a new process (%s) is beating." % pid)
    else:
        print("  An interval job: nothing to restart; its next run picks up the new code.")
    return proof(m, loaded, check_with, rollback, log_at)


def prove_after_reload(m, loaded, check_with):
    """The owner reloaded the new launchd file after RELOAD NEEDED: the code is already swapped; prove it."""
    home, name, labels = m["home"], m["name"], m["labels"]
    if loaded and read_plist(os.path.join(home, "%s.plist" % labels[0])) != read_plist(loaded_plist(labels[0])):
        print("RELOAD NEEDED: '%s' still has the old launchd file loaded. Run these three lines yourself, in Terminal:" % name)
        for line in reload_lines(home, labels[0]):
            print("    " + line)
        return EXIT_RELOAD
    print("RELOADED: '%s' has its code and its launchd file in place; proving it now." % name)
    if m["daemon"] and loaded:
        pid, st = wait_for_new_daemon(home, None, 30)
        if not pid:
            print("FAILED: '%s' is not running after the reload (status: %s)." % (name, st.get("state", "none")))
            print("Next: read its log; to go back to the code it ran before, run apply-code --rollback --home %s."
                  % shlex.quote(home))
            return EXIT_PROOF
    after = read_json(os.path.join(home, "code", PENDING)).get("after")
    code = proof(m, loaded, check_with, after == "rollback", None)
    if code == EXIT_OK:
        try:
            os.unlink(os.path.join(home, "code", PENDING))
        except OSError:
            pass
    return code


def proof(m, loaded, check_with, rollback, log_at):
    """The machine's own check (and any further proof), then the comparison again."""
    home, name = m["home"], m["name"]
    previous = os.path.join(home, PREVIOUS)
    if m.get("check_note"):
        print("  The check: %s" % m["check_note"])
    steps = [("check", check_with or m["check"], None)]
    sched_env = dict(os.environ)
    sched_env.update((read_plist(os.path.join(home, "%s.plist" % m["labels"][0])) or {}).get("EnvironmentVariables") or {})
    steps += [(w, a, sched_env) for w, a in (m.get("proof_extra") or [])]  # as the schedule runs it: its PATH
    for words, argv, env in steps:
        try:
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               universal_newlines=True, timeout=900, cwd=home, env=env)
            rc, out = p.returncode, p.stdout or ""
        except (OSError, subprocess.TimeoutExpired) as exc:
            rc, out = None, str(exc)
        lines = [x for x in out.strip().splitlines() if x.strip()] or ["(no output)"]
        print("  Proof, %s: %s" % (words, lines[0]))
        if rc != 0:
            if len(lines) > 1:  # a check that crashed says why on its last line, not its first
                print("  Its last line: %s" % lines[-1].strip()[:300])
            print("FAILED: the proof did not pass (%s, exit %s)." % (words, rc))
            print("Next: read the reason first (an expired login is fixed by logging in, not by going back); to go back "
                  "to the code it ran before, run apply-code --rollback --home %s." % shlex.quote(home))
            return EXIT_PROOF
    if m["daemon"] and loaded and m.get("log_file"):
        new = log_since(m["log_file"], log_at)
        if new is not None and "daemon.start" not in new:
            print("  Log: no 'daemon.start' line in %s since the restart." % m["log_file"])
    behind, lines = report(home, m["plan"], name, loaded)
    print("  " + lines[0])
    if rollback:
        print("  It runs the earlier code now, so code-status will read older again until the new version is applied.")
    print("Next: write one dated line in the vault's machine-installs note: \"%s: %s %s, proof passed; previous code in "
          "%s.\"" % (datetime.date.today().isoformat(), name, "rolled back" if rollback else "took the new version",
                     previous))
    return EXIT_OK


def code_status(home, plan, name, label):
    """The read-only verb: prints and returns 0 current, 1 older, 2 not installed."""
    if not os.path.isdir(os.path.join(home, "code")):
        print("NOT INSTALLED: '%s' has no code folder in %s." % (name, home))
        return EXIT_USAGE
    behind, lines = report(home, plan, name, is_loaded(label), label)
    print("\n".join(lines))
    return EXIT_BEHIND if behind else EXIT_OK


# [the verbs, the same in every machine program]

def add_verbs(sub, home_required=True):
    for verb in ("code-status", "apply-code"):
        q = sub.add_parser(verb)
        q.add_argument("--home", required=home_required)
        if verb == "apply-code":
            q.add_argument("--rollback", action="store_true", help="put the code kept in code.previous back")
            q.add_argument("--check-with", help=argparse_suppress())
            q.add_argument("--launchctl", help=argparse_suppress())
            q.add_argument("--wait", type=int, default=90, help=argparse_suppress())


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS


def from_skill(here, home):
    """True when the program at `here` is the skill's own copy, not the one installed in home."""
    return not os.path.realpath(here).startswith(os.path.realpath(home) + os.sep)


def run_verb(args, here, home, program, machine_fn, stop_cls):
    """code-status or apply-code, for a machine program whose machine_fn(home) describes it."""
    if not from_skill(here, home):
        print("FAILED: this is the copy installed in %s, which cannot tell whether it is old." % home)
        print("Next: run %s from the skill's own %s." % (args.verb, program))
        return EXIT_USAGE
    try:
        m = machine_fn(home)
    except stop_cls as stop:
        print(stop.line)
        if getattr(stop, "nxt", None):
            print("Next: %s" % stop.nxt)
        return stop.code
    if args.verb == "code-status":
        return code_status(home, m["plan"], m["name"], m["labels"][0])
    return apply_code(m, rollback=args.rollback, launchctl=getattr(args, "launchctl", None), wait=args.wait,
                      check_with=json.loads(args.check_with) if getattr(args, "check_with", None) else None)


def tail(args, here, home, plan_fn, warn_verbs):
    """After a verb's own lines: status gains the code line, other verbs a one-line warning. Never fails."""
    try:
        if not home or not from_skill(here, home) or not os.path.isdir(os.path.join(home, "code")):
            return
        if args.verb == "status":
            words = status_line(home, plan_fn())
        elif args.verb in warn_verbs:
            words = gap_warning(home, plan_fn())
        else:
            words = None
        if words:
            print(words)
    except Exception:
        pass
