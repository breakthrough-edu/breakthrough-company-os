"""machine_status.py: a machine's own beat and status files, read the same way by every install
verb. The daemon side is shared/heartbeat.mjs, which writes them:

    <home>/state/heartbeat.json   {at, pid, ...counts}, rewritten every tick
    <home>/state/status.json      {state, since, pid, reason?, next?, exit_code?, ...}
    <home>/state/daemon.lock      there while a daemon holds the home

    read_status(home)              -> the status dict, or {} when none was written yet
    read_beat(home, stale=180)     -> {at, pid, age, fresh, ...} or None when there is no beat
    daemon_running(home)           -> True when the lock is there and the beat's pid is alive and
                                      ours (by the process, not the clock: a sleeping computer is not
                                      "down"; a pid another user holds is never ours)

    key_line(security_bin, service, account)
                                   -> how the owner types a machine's key here, in words: on the
                                      company computer (its keyfile-security) the fixed
                                      script `bcos-fixed install-key`, never a Keychain line
    kit_machine(security_bin, home, kind=None)
                                   -> on the company computer, this machine's entry in the kit's
                                      machine.json (beside fixed/): the name bcos-fixed knows it by,
                                      which can differ from its registry Name; or None
    kit_paused(security_bin)        -> the names `bcos-fixed pause` paused (the kit's paused.json)
    start_words(security_bin, home, kind)
                                   -> how a machine that is not running is started again, in words:
                                      on the company computer `sudo <fixed>/bcos-fixed resume '<kit
                                      name>'` for a paused one, else status again and then
                                      `restart '<kit name>'` (it may be starting); elsewhere
                                      prepare-schedule's lines

Nothing here reads a key or a message, and nothing writes.
"""
import datetime
import json
import os
import shlex
import time

STALE_SECONDS = 180
KEYFILE_READER = "keyfile-security"  # the company computer's key reader (company-computer/fixed)


def key_line(security_bin, service, account, who="the owner or the Super Admin"):
    """The Next words for typing a key, for the computer the machine runs on."""
    sec = security_bin or "/usr/bin/security"
    if os.path.basename(sec) == KEYFILE_READER:
        return "%s types it on the company computer: sudo %s install-key --service %s --account %s (it asks for it; paste it " \
               "there, never into a chat)" % (who, os.path.join(os.path.dirname(sec), "bcos-fixed"), service, account)
    return "%s types it in Terminal: security add-generic-password -U -s %s -a %s -w (it asks for it; paste it there, " \
           "never into a chat)" % (who, service, account)


def on_company_computer(security_bin):
    return os.path.basename(security_bin or "") == KEYFILE_READER


def kit_paused(security_bin):
    """The names bcos-fixed pause has paused on the company computer (its state folder's paused.json), else an empty set."""
    if not on_company_computer(security_bin):
        return set()
    lay = _read_json(os.path.join(os.path.dirname(os.path.dirname(security_bin)), "machine.json")) or {}
    state = (lay.get("paths") or {}).get("state") if isinstance(lay.get("paths"), dict) else None
    got = _read_json(os.path.join(state, "paused.json")) if isinstance(state, str) and state else None
    names = (got or {}).get("paused")
    return set(x for x in names if isinstance(x, str)) if isinstance(names, list) else set()


def kit_machine(security_bin, home, kind=None):
    """This machine's entry in the company computer's machine.json, or None (not on the company computer,
    or not added to the kit). Matched by its home; by its kind only when the kit has one of that kind."""
    if not on_company_computer(security_bin):
        return None
    lay = _read_json(os.path.join(os.path.dirname(os.path.dirname(security_bin)), "machine.json")) or {}
    machines = [m for m in lay.get("machines") or [] if isinstance(m, dict)]
    want = os.path.realpath(home) if home else None
    hits = [m for m in machines if want and m.get("home") and os.path.realpath(m["home"]) == want]
    if not hits and kind:
        hits = [m for m in machines if m.get("kind") == kind]
        hits = hits if len(hits) == 1 else []
    return hits[0] if hits else None


def start_words(security_bin, home, kind):
    """The Next for a machine that is not running: on the company computer it is a
    LaunchDaemon that bcos-fixed starts, by the name the kit knows it by; prepare-schedule's lines are
    for a personal Mac's LaunchAgent."""
    if not on_company_computer(security_bin):
        return "run prepare-schedule's lines."
    fixed = os.path.join(os.path.dirname(security_bin), "bcos-fixed")
    m = kit_machine(security_bin, home, kind)
    if m and m.get("name"):
        q = shlex.quote(m["name"])
        if m["name"] in kit_paused(security_bin):
            return "on the company computer: sudo %s resume %s (then status again)" % (fixed, q)
        # Not paused by bcos-fixed pause: it is starting (a restart or an update takes a few seconds), or it stopped.
        return ("on the company computer it is not paused, so it may be starting: sudo %s status again in a minute; if it "
                "still says this, sudo %s restart %s" % (fixed, fixed, q))
    return ("on the company computer: sudo %s status lists this machine's name; if it says PAUSED there, sudo %s resume "
            "'<that name>', else sudo %s restart '<that name>'" % (fixed, fixed, fixed))


def _read_json(path):
    try:
        with open(path) as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def read_status(home):
    return _read_json(os.path.join(home, "state", "status.json")) or {}


def read_beat(home, stale=STALE_SECONDS, now=None):
    hb = _read_json(os.path.join(home, "state", "heartbeat.json"))
    if not hb:
        return None
    try:
        at = datetime.datetime.fromisoformat(str(hb.get("at")).replace("Z", "+00:00")).timestamp()
        age = max(0.0, (now if now is not None else time.time()) - at)
    except ValueError:
        age = float("inf")
    return dict(hb, age=age, fresh=age < stale)


def daemon_running(home):
    hb = _read_json(os.path.join(home, "state", "heartbeat.json")) or {}
    if not os.path.exists(os.path.join(home, "state", "daemon.lock")) or not hb.get("pid"):
        return False
    try:
        os.kill(int(hb["pid"]), 0)
        return True
    except PermissionError:
        # EPERM is another user's process (after a restart the old pid can be root's),
        # never this machine's daemon, which runs as the same user as whoever reads its status
        return False
    except (OSError, ValueError, TypeError):
        return False
