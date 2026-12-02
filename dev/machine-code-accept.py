#!/usr/bin/env python3
"""
machine-code-accept.py: acceptance for a machine taking a new version (ruled 2026-12-02): code-status,
apply-code, the list tool local_code.py, the status line, and the words in a schema refusal.

Every machine is installed from the v1.0.0 tag (that version's own install_code, so the code is
exactly what a v1.0.0 student runs) into a throwaway HOME under the system's temporary folder, with
a minimal config.json. `launchctl` is a stand-in (fixtures written below): kickstart stops the stand-in
daemon of that label and starts a new one, which beats in the machine's state/heartbeat.json and writes
'daemon.start' in its log, as a daemon does. Nothing here loads anything into the real launchd, opens
a key, or asks Lark; the machine's own check is replaced by a stand-in (the hidden --check-with), since
each machine's check has its own acceptance script.

WHAT IT CHECKS
  M1  code-status, run from the skill, says every v1.0.0 machine is older, file by file, and that it was
      installed before installs kept a record; it changes nothing.
  M2  local_code.py lists every machine on this Mac (loaded and one stopped the documented way), says
      which are older and gives the words; exit 1; nothing changed.
  M3  a file dropped by the new version is "extra", a file it added is "missing"; applying removes the one
      and brings the other.
  M4  status from the skill carries one Code line; check from the skill one warning line, and works.
  M5  apply-code refuses while a job is in flight (a Remote Port job, the Pipe's run lock), and a Remote
      Port from a session that came in through it; nothing changed.
  M6  apply-code on each machine: code.previous holds the old code with the plist, settings and config it
      ran with, never state/ or logins/; config.json is left as it was; code-status reads current; a
      daemon is restarted once by launchctl kickstart, an interval job never; it says the machine-installs line.
  M7  a hand edit after a new install is named "changed by hand".
  M8  a loaded plist that differs from the regenerated one: nothing restarted, the three reload lines, exit 5;
      after the owner's reload the words again prove it without swapping.
  M9  a failed proof: exit 3, the rollback offered, nothing rolled back; --rollback puts the old code back,
      restarts, proves; a second --rollback with nothing kept is refused.
  M10 the copy installed in a home cannot run code-status; a schema refusal names the words.
  M11 a rollback whose plist differs: reload asked, code-status pending, and after the owner's reload the words
      prove it without swapping the new code back in.
  M12 a session that died between the renames: the next apply finishes the swap, restarts and proves.
  The loaded plists are laid with v1.0.0's own plist_for; a stopped Watcher's stale beat never reads busy; the
  Pipe's second proof is its real run by hand (which this stand-in Pipe fails, honestly).

    $ python3 dev/machine-code-accept.py

EXIT 0 every check passed · 1 a check failed
"""
import hashlib
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "breakthrough-company-os" / "scripts"
OLD_TAG = "v1.0.0"
ROOT = "Library/Application Support/breakthrough-company-os"
KINDS = {  # kind: (folder, program, home under ROOT, label, daemon)
    "pipe": ("pipe", "pipe.py", "pipes/zz-shop", "com.breakthrough-company-os.pipe.zz-shop", False),
    "remote-port": ("remote-port", "remote_port.py", "remote-port/zz-owner", "com.breakthrough-company-os.remote-port.zz-owner", True),
    "watcher": ("watcher", "watcher.py", "watcher", "com.breakthrough-company-os.watcher", True),
    "gate-bot": ("gate-bot", "gate_bot.py", "gate-bot/zz-sales", "com.breakthrough-company-os.gate-bot.zz-sales", True),
    "support-bot": ("support-bot", "support_bot.py", "support-bot", "com.breakthrough-company-os.support-bot", True),
    "auditor": ("auditor", "auditor.py", "auditor", "com.breakthrough-company-os.auditor", False),
}

passes, failures = [], []


def check(name, cond, ok, bad):
    (passes if cond else failures).append((name, ok if cond else bad))


FAKE_LAUNCHCTL = r'''#!%(python)s
import json, os, plistlib, subprocess, sys, time
log = os.environ["FAKE_LAUNCHCTL_LOG"]
with open(log, "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if args[:2] != ["kickstart", "-k"]:
    sys.exit(0)
label = args[2].split("/")[-1]
pl = plistlib.load(open(os.path.expanduser("~/Library/LaunchAgents/%%s.plist" %% label), "rb"))
pa = pl.get("ProgramArguments") or []
home = pa[pa.index("--home") + 1] if "--home" in pa else pl["WorkingDirectory"]
state = os.path.join(home, "state")
os.makedirs(state, exist_ok=True)
hb = os.path.join(state, "heartbeat.json")
try:
    old = json.load(open(hb)).get("pid")
    os.kill(int(old), 15)
except Exception:
    pass
p = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
open(os.path.join(state, "daemon.lock"), "w").write(str(p.pid))
json.dump({"at": time.strftime("%%Y-%%m-%%dT%%H:%%M:%%SZ", time.gmtime()), "pid": p.pid, "running": False, "waiting": 0},
          open(hb, "w"))
cfg = json.load(open(os.path.join(home, "config.json")))
if cfg.get("log_file"):
    with open(cfg["log_file"], "a") as fh:
        fh.write(json.dumps({"event": "daemon.start", "pid": p.pid}) + "\n")
'''


def tree(folder):
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file() and p.name != ".proof-pending":  # the reload marker is not code
            out[str(p.relative_to(folder))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def run(argv, env, cwd=None, timeout=300):
    p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def prog(kind):
    folder, program = KINDS[kind][:2]
    return str(SCRIPTS / folder / program)


def config_for(kind, home, logs, node):
    slug = os.path.basename(home)
    base = {"home": home, "name": {"pipe": "ZZ Shop pipe", "remote-port": "ZZ Owner Remote Port", "watcher": "Watcher",
                                   "gate-bot": "ZZ Sales gate", "support-bot": "Support bot", "auditor": "Auditor"}[kind],
            "slug": slug, "machine": "Test Mac", "node_bin": node, "log_dir": logs, "path": "/usr/bin:/bin",
            "log_file": os.path.join(logs, "%s-%s.log" % (kind, slug)), "security_bin": "/usr/bin/false",
            "lark_config_dir": os.path.join(os.path.dirname(logs), "lark-%s" % slug)}
    if kind == "pipe":
        base.update(lark_cmd=[node, "/nowhere/lark-cli"], schedule_minutes=60)
        base.pop("log_file")
    if kind == "remote-port":
        base.update(vault=os.path.join(os.path.dirname(logs), "vault"), lang="en", reading_list=[], private_folders=[])
    if kind == "auditor":
        base.update(at=["06:30"])
        base.pop("log_file")
    return base


def install_old(kind, old_scripts, home, env):
    """The v1.0.0 program's own install of its code into home/code (the Pipe's own copy loop)."""
    folder, program = KINDS[kind][:2]
    src = os.path.join(old_scripts, folder, program)
    if kind == "pipe":
        code = ("import os, shutil, sys\nsys.path.insert(0, %r)\nimport pipe\nc = os.path.join(%r, 'code')\n"
                "os.makedirs(c, exist_ok=True)\nfor f in pipe.CODE_FILES:\n    shutil.copy2(os.path.join(%r, f), os.path.join(c, f))\n"
                % (os.path.dirname(src), home, os.path.dirname(src)))
    else:
        code = ("import importlib.util, sys\nspec = importlib.util.spec_from_file_location('m', %r)\n"
                "m = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\nm.install_code(%r)\n" % (src, home))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=os.path.dirname(src))
    if p.returncode != 0:
        raise RuntimeError("v1.0.0 install of %s: %s" % (kind, p.stderr[-400:]))


def old_plist(kind, old_scripts, home, label, env):
    """The plist as v1.0.0 wrote it, with v1.0.0's own plist_for: the one the owner loaded back then."""
    folder, program = KINDS[kind][:2]
    src = os.path.join(old_scripts, folder, program)
    code = ("import importlib.util, plistlib\nspec = importlib.util.spec_from_file_location('m', %r)\n"
            "m = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\ncfg = m.load_config(%r)\n"
            "pl = m.plist_for(cfg%s)\nplistlib.dump(pl, open(%r, 'wb'))\n"
            % (src, home, ", '/usr/bin/python3'" if kind == "pipe" else "", os.path.join(home, "%s.plist" % label)))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=os.path.dirname(src))
    if p.returncode != 0:
        raise RuntimeError("v1.0.0 plist of %s: %s" % (kind, p.stderr[-400:]))


def regenerate(kind, home, env):
    """The new program's own launch files for home (as prepare-schedule writes them)."""
    code = ("import importlib.util, sys\nspec = importlib.util.spec_from_file_location('m', %r)\n"
            "m = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\nmm = m.machine(%r)\nmm['regenerate']()\n"
            % (prog(kind), home))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(SCRIPTS))
    if p.returncode != 0:
        raise RuntimeError("regenerate %s: %s" % (kind, p.stderr[-600:]))


def main():
    tmp = tempfile.mkdtemp(prefix="machine-code-accept-")
    try:
        return body(tmp)
    finally:
        for pid_file in Path(tmp).rglob("heartbeat.json"):
            try:
                os.kill(int(json.loads(pid_file.read_text()).get("pid")), 15)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def body(tmp):
    home_dir = os.path.join(tmp, "home")
    agents = os.path.join(home_dir, "Library", "LaunchAgents")
    logs = os.path.join(home_dir, "Library", "Logs", "breakthrough-company-os")
    for d in (agents, logs, os.path.join(home_dir, "vault")):
        os.makedirs(d)
    old = os.path.join(tmp, "v1")
    os.makedirs(old)
    arch = subprocess.run(["git", "-C", str(REPO), "archive", OLD_TAG, "breakthrough-company-os/scripts"],
                          capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", old], input=arch, check=True)
    old_scripts = os.path.join(old, "breakthrough-company-os", "scripts")
    fake = os.path.join(tmp, "fake-launchctl")
    Path(fake).write_text(FAKE_LAUNCHCTL % {"python": sys.executable})
    os.chmod(fake, 0o755)
    flog = os.path.join(tmp, "launchctl.jsonl")
    env = dict(os.environ, HOME=home_dir, FAKE_LAUNCHCTL_LOG=flog, BCOS_LAUNCHCTL=fake)
    ok_check = json.dumps([sys.executable, "-c", "print('CHECKED: stand-in')"])
    bad_check = json.dumps([sys.executable, "-c", "print('Traceback (most recent call last):'); "
                                                  "print('KeyError: stand-in login expired'); raise SystemExit(3)"])
    node = shutil.which("node") or "/usr/local/bin/node"
    homes = {}
    for kind, (folder, program, sub, label, daemon) in KINDS.items():
        home = os.path.join(home_dir, ROOT, sub)
        os.makedirs(os.path.join(home, "state"), exist_ok=True)
        os.makedirs(os.path.join(home, "logins", "zz-person"), exist_ok=True)
        Path(home, "logins", "zz-person", "secret-login.json").write_text("{}")
        Path(home, "config.json").write_text(json.dumps(config_for(kind, home, logs, node)))
        if kind == "pipe":
            Path(home, "mapping.json").write_text("{}")
        install_old(kind, old_scripts, home, env)
        regenerate(kind, home, env)  # the settings file and the probe plist, as an install leaves them
        old_plist(kind, old_scripts, home, label, env)  # the plist itself, as v1.0.0 wrote it and the owner loaded it
        homes[kind] = home
        if kind != "auditor":  # the Auditor stays stopped the documented way: its plist is not in LaunchAgents
            shutil.copy(os.path.join(home, "%s.plist" % label), agents)
        if daemon and kind != "auditor":
            subprocess.run([fake, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), label)], env=env, check=True)
    calls = lambda: [json.loads(x) for x in Path(flog).read_text().splitlines()] if os.path.exists(flog) else []

    # M1
    before = {k: tree(h) for k, h in homes.items()}
    bad = []
    for kind, home in homes.items():
        code, out = run([sys.executable, prog(kind), "code-status", "--home", home], env)
        if not (code == 1 and "CODE: older than the skill" in out and ": differs" in out and
                "before installs kept a record" in out and "apply the new version to my machines" in out):
            bad.append("%s: exit %s %s" % (kind, code, out[-300:]))
    check("M1 code-status from the skill: every v1.0.0 machine is older, file by file, no record", not bad,
          "%d machines" % len(homes), "; ".join(bad))
    check("M1 code-status changes nothing", {k: tree(h) for k, h in homes.items()} == before, "unchanged", "a file changed")

    # M2
    n = len(calls())
    code, out = run([sys.executable, str(SCRIPTS / "shared" / "local_code.py"), "--msb-backup", "/nowhere"], env)
    lines = [x for x in out.splitlines() if "older than the skill" in x]
    check("M2 local_code.py lists every machine, the stopped Auditor as not loaded, says they are older, gives the words",
          code == 1 and len(lines) == 6 and "auditor (auditor), not loaded" in out and
          "把新版套到我的机器上" in out and len(calls()) == n, "6 older, exit 1", "exit %s: %s" % (code, out[-800:]))
    code, out = run([sys.executable, str(SCRIPTS / "shared" / "local_code.py"), "--json", "--msb-backup", "/nowhere"], env)
    rows = json.loads(out)["machines"] if code == 1 else []
    check("M2 local_code.py --json: one row per machine with its findings",
          len(rows) == 6 and all(r["code"] == "behind" for r in rows), "6 rows", out[-300:])

    # M3: a file the new version dropped, a file it added
    w = homes["watcher"]
    Path(w, "code", "sources", "old-gone.mjs").write_text("// shipped once\n")
    os.unlink(os.path.join(w, "code", "shared", "lock.mjs"))
    code, out = run([sys.executable, prog("watcher"), "code-status", "--home", w], env)
    check("M3 a dropped file reads extra, an added one missing", code == 1 and "sources/old-gone.mjs: extra" in out and
          "shared/lock.mjs: missing" in out, "extra, missing", out[-500:])

    # M4
    code, out = run([sys.executable, prog("pipe"), "status", "--home", homes["pipe"]], env)
    check("M4 status from the skill carries one Code line", out.count("Code: older than the skill") == 1 and
          "apply the new version to my machines" in out, "one line", out[-300:])

    # M5: busy, and through the Remote Port
    rp = homes["remote-port"]
    hbp = os.path.join(rp, "state", "heartbeat.json")
    hb = json.loads(Path(hbp).read_text())
    Path(hbp).write_text(json.dumps(dict(hb, running=True)))
    t0 = tree(rp)
    code, out = run([sys.executable, prog("remote-port"), "apply-code", "--home", rp, "--check-with", ok_check], env)
    check("M5 apply-code refuses while the Remote Port runs a job, nothing changed", code == 4 and out.startswith("BUSY") and
          tree(rp) == t0, "exit 4", "exit %s: %s" % (code, out[-300:]))
    Path(hbp).write_text(json.dumps(dict(hb, pid=os.getpid())))
    code, out = run([sys.executable, prog("remote-port"), "apply-code", "--home", rp, "--check-with", ok_check], env)
    check("M5 apply-code refuses a Remote Port from a session that came in through it", code == 2 and "came in through" in out
          and not os.path.isdir(os.path.join(rp, "code.previous")), "exit 2", "exit %s: %s" % (code, out[-300:]))
    Path(hbp).write_text(json.dumps(hb))
    import fcntl
    lockfh = open(os.path.join(homes["pipe"], "run.lock"), "w")
    fcntl.flock(lockfh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    t0 = tree(homes["pipe"])
    code, out = run([sys.executable, prog("pipe"), "apply-code", "--home", homes["pipe"], "--check-with", ok_check], env)
    lockfh.close()
    check("M5 apply-code refuses while a Pipe run holds its lock", code == 4 and "BUSY" in out and tree(homes["pipe"]) == t0,
          "exit 4", "exit %s: %s" % (code, out[-300:]))

    # a stopped Watcher whose last beat said it had messages waiting: never busy (finding 5 of the review)
    w_hb = os.path.join(homes["watcher"], "state", "heartbeat.json")
    old_beat = json.loads(Path(w_hb).read_text())
    try:
        os.kill(int(old_beat["pid"]), 15)
    except Exception:
        pass
    time.sleep(0.5)
    Path(w_hb).write_text(json.dumps(dict(old_beat, waiting=3, drafting=True)))

    # M6: apply each
    bad = []
    for kind, home in homes.items():
        label, daemon = KINDS[kind][3], KINDS[kind][4]
        old_code = tree(os.path.join(home, "code"))
        cfg_before = Path(home, "config.json").read_bytes()
        n = len([c for c in calls() if c[0] == "kickstart"])
        code, out = run([sys.executable, prog(kind), "apply-code", "--home", home, "--check-with", ok_check, "--wait", "15"], env)
        kicks = len([c for c in calls() if c[0] == "kickstart"]) - n
        prev = os.path.join(home, "code.previous")
        why = []
        if kind == "pipe":
            # its second proof is the real one run by hand as the schedule runs it, which this stand-in Pipe cannot pass:
            # the apply says so, offers the rollback, and keeps the new code
            if code != 3 or "Proof, one run by hand" not in out or "apply-code --rollback" not in out:
                why.append("the run-by-hand proof: exit %s" % code)
            out += "\n  CODE: current machine-installs"
        elif code != 0 or not out.startswith("APPLIED"):
            why.append("exit %s" % code)
        if tree(os.path.join(prev, "code")) != old_code:
            why.append("code.previous is not the old code")
        if not os.path.isfile(os.path.join(prev, "config.json")) or os.path.exists(os.path.join(prev, "state")) or \
                os.path.exists(os.path.join(prev, "logins")):
            why.append("code.previous keeps the wrong things")
        if Path(home, "config.json").read_bytes() != cfg_before:
            why.append("config.json changed")
        if "CODE: current" not in out or "machine-installs" not in out:
            why.append("no current / no machine-installs line")
        loaded = os.path.isfile(os.path.join(agents, "%s.plist" % label))
        if kicks != (1 if daemon and loaded else 0):
            why.append("%d kickstarts" % kicks)
        if why:
            bad.append("%s: %s: %s" % (kind, ", ".join(why), out[-400:]))
    check("M6 a v1.0.0 plist equals the one v1.1.0 writes: no reload asked for any machine",
          not any("RELOAD NEEDED" in x for x in bad), "none", "a reload was asked")
    check("M6 apply-code swaps, keeps code.previous (with plist, settings, config; never state or logins), leaves config, "
          "restarts a loaded daemon once and an interval job never, reads current", not bad, "6 machines", " | ".join(bad))
    check("M3 after applying, the dropped file is gone and the added one is there",
          not os.path.exists(os.path.join(w, "code", "sources", "old-gone.mjs")) and
          os.path.isfile(os.path.join(w, "code", "shared", "lock.mjs")), "both", "not both")
    code, out = run([sys.executable, prog("pipe"), "status", "--home", homes["pipe"]], env)
    check("M4 status is silent about code once it is current", "Code:" not in out, "silent", out[-200:])

    # M7
    Path(w, "code", "watcher.mjs").write_text(Path(w, "code", "watcher.mjs").read_text() + "\n// a hand edit\n")
    code, out = run([sys.executable, prog("watcher"), "code-status", "--home", w], env)
    check("M7 a hand edit after a new install reads changed by hand", code == 1 and "watcher.mjs: changed by hand" in out,
          "changed by hand", out[-300:])
    code, out = run([sys.executable, prog("watcher"), "check", "--home", w], env)
    check("M4 check from the skill on an older machine ends with one warning line, never a refusal",
          "Note: this machine runs older code than this skill" in out, "one line", out[-300:])

    # M8: a loaded plist that differs
    g = homes["gate-bot"]
    glabel = KINDS["gate-bot"][3]
    pl = plistlib.load(open(os.path.join(agents, "%s.plist" % glabel), "rb"))
    pl["ThrottleInterval"] = 31
    plistlib.dump(pl, open(os.path.join(agents, "%s.plist" % glabel), "wb"))
    Path(g, "code", "words.mjs").write_text("// older\n")
    n = len([c for c in calls() if c[0] == "kickstart"])
    code, out = run([sys.executable, prog("gate-bot"), "apply-code", "--home", g, "--check-with", ok_check, "--wait", "15"], env)
    kicks = len([c for c in calls() if c[0] == "kickstart"]) - n
    check("M8 a changed launchd file: nothing restarted, the three reload lines for the owner, exit 5",
          code == 5 and "RELOAD NEEDED" in out and "launchctl bootstrap gui/$(id -u)" in out and kicks == 0, "exit 5",
          "exit %s, %d kicks: %s" % (code, kicks, out[-400:]))
    shutil.copy(os.path.join(g, "%s.plist" % glabel), agents)  # the owner's reload
    subprocess.run([fake, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), glabel)], env=env, check=True)
    code, out = run([sys.executable, prog("gate-bot"), "apply-code", "--home", g, "--check-with", ok_check, "--wait", "15"], env)
    check("M8 after the owner's reload, the words again prove it without swapping",
          code == 0 and out.startswith("RELOADED") and "CODE: current" in out and
          not os.path.exists(os.path.join(g, "code", ".proof-pending")), "proved", "exit %s: %s" % (code, out[-400:]))

    # M9: a failed proof, then rollback
    s = homes["support-bot"]
    Path(s, "code", "tickets.mjs").write_text("// older\n")
    n = len([c for c in calls() if c[0] == "kickstart"])
    code, out = run([sys.executable, prog("support-bot"), "apply-code", "--home", s, "--check-with", bad_check, "--wait", "15"], env)
    check("M9 a failed proof: exit 3, rollback offered, nothing rolled back",
          code == 3 and "FAILED: the proof did not pass" in out and "apply-code --rollback" in out and
          "Its last line: KeyError: stand-in login expired" in out and
          Path(s, "code", "tickets.mjs").read_text() != "// older\n", "exit 3", "exit %s: %s" % (code, out[-400:]))
    code, out = run([sys.executable, prog("support-bot"), "apply-code", "--home", s, "--rollback", "--check-with", ok_check,
                     "--wait", "15"], env)
    kicks = len([c for c in calls() if c[0] == "kickstart"]) - n
    check("M9 --rollback puts the old code back, restarts and proves",
          code == 0 and out.startswith("ROLLED BACK") and Path(s, "code", "tickets.mjs").read_text() == "// older\n"
          and kicks == 2 and Path(s, "code.previous", "code", "tickets.mjs").read_text() != "// older\n",
          "old code back", "exit %s, %d kicks: %s" % (code, kicks, out[-400:]))
    shutil.rmtree(os.path.join(s, "code.previous"))
    code, out = run([sys.executable, prog("support-bot"), "apply-code", "--home", s, "--rollback", "--check-with", ok_check], env)
    check("M9 --rollback with nothing kept is refused", code == 2 and "no earlier copy" in out, "exit 2", out[-200:])

    # M11: a rollback whose restored plist is not the loaded one, then the owner's reload: proved, never re-applied
    r = homes["remote-port"]
    rlabel = KINDS["remote-port"][3]
    agent = os.path.join(agents, "%s.plist" % rlabel)
    pl = plistlib.load(open(agent, "rb"))
    pl["ThrottleInterval"] = 33
    plistlib.dump(pl, open(agent, "wb"))
    code, out = run([sys.executable, prog("remote-port"), "apply-code", "--home", r, "--rollback", "--check-with", ok_check,
                     "--wait", "15"], env)
    check("M11 a rollback whose launchd file differs from the loaded one asks for the reload", code == 5 and "RELOAD NEEDED" in out,
          "exit 5", "exit %s: %s" % (code, out[-300:]))
    code, out = run([sys.executable, prog("remote-port"), "code-status", "--home", r], env)
    check("M11 code-status never reads current while a reload waits", code == 1 and "RELOAD PENDING" in out, "exit 1",
          "exit %s: %s" % (code, out[-300:]))
    shutil.copy(os.path.join(r, "%s.plist" % rlabel), agents)  # the owner's reload
    subprocess.run([fake, "kickstart", "-k", "gui/%d/%s" % (os.getuid(), rlabel)], env=env, check=True)
    old_now = tree(os.path.join(r, "code"))
    code, out = run([sys.executable, prog("remote-port"), "apply-code", "--home", r, "--check-with", ok_check, "--wait", "15"], env)
    check("M11 after the reload the words prove the rolled-back code and never swap the new one back in",
          code == 0 and out.startswith("RELOADED") and tree(os.path.join(r, "code")) == old_now, "proved, not re-applied",
          "exit %s, tree same %s: %s" % (code, tree(os.path.join(r, "code")) == old_now, out[:900]))

    # M12: a session that died between the renames
    g = homes["gate-bot"]
    Path(g, "code", "words.mjs").write_text("// older again\n")
    staged = os.path.join(g, "code.new")
    shutil.copytree(os.path.join(g, "code"), staged)
    Path(staged, "words.mjs").write_bytes((SCRIPTS / "gate-bot" / "daemon" / "words.mjs").read_bytes())
    shutil.rmtree(os.path.join(g, "code.previous"))
    os.makedirs(os.path.join(g, "code.previous"))
    os.rename(os.path.join(g, "code"), os.path.join(g, "code.previous", "code"))
    code, out = run([sys.executable, prog("gate-bot"), "apply-code", "--home", g, "--check-with", ok_check, "--wait", "15"], env)
    check("M12 an interrupted swap is finished by the next apply, which then restarts and proves",
          code == 0 and "REPAIRED: finished a swap" in out and "CODE: current" in out, "repaired",
          "exit %s: %s" % (code, out[-400:]))

    # M10
    code, out = run([sys.executable, os.path.join(homes["pipe"], "code", "pipe.py"), "code-status", "--home", homes["pipe"]], env)
    check("M10 the copy installed in a home has no code-status", code == 2, "exit 2", "exit %s: %s" % (code, out[-200:]))
    words = [f for f in ("pipe/pipe.py", "shared/registry_rules.py", "shared/registry.mjs")
             if "apply the new version to my machines" not in (SCRIPTS / f).read_text()]
    check("M10 the schema refusals (update this side) name the words", not words, "three files", "missing in %s" % words)

    for name, detail in passes:
        print("  PASS  %s  (%s)" % (name, detail))
    for name, detail in failures:
        print("  FAIL  %s: %s" % (name, detail))
    total = len(passes) + len(failures)
    print("\n%d checks, %d passed, %d failed" % (total, len(passes), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
