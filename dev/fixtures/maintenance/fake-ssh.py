#!/usr/bin/env python3
"""Stand-in for ssh, for dev/maintenance-accept.py only.

It plays a company computer reached as its maintenance account. The remote command is parsed the way
the remote shell would (the words after `--`, joined and split again), and only what the one sudoers
line allows runs: `sudo [-n] /Library/BreakthroughCompanyOS/fixed/bcos-fixed ...`, mapped into the
host's throwaway root (company-computer-accept's World) and run there in its test mode. Anything else
is refused the way sudo refuses it. Nothing is ever run on this Mac outside that throwaway root.

State, $FAKE_SSH_STATE:
  {"hosts": {"<host>": {"root": "<throwaway root>", "user": "maintenance", "key": true, "up": true,
                        "locked": false, "hostkey_changed": false, "nosudo": false}}}
("nosudo": the sudoers line is missing, so sudo asks for a password and -n refuses.)
Every call is appended to $FAKE_SSH_CALLS: {"argv", "dest", "remote", "batch", "tty"}.
"""
import json
import os
import shlex
import subprocess
import sys

FIXED = "/Library/BreakthroughCompanyOS/fixed/bcos-fixed"
WITH_VALUE = {"-o", "-p", "-i", "-l", "-F", "-J", "-L", "-R", "-D", "-E", "-b", "-c", "-m", "-S", "-W", "-w", "-e", "-Q", "-O"}


def main():
    argv = sys.argv[1:]
    opts, i = [], 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] != "--":
        if argv[i] in WITH_VALUE and i + 1 < len(argv):
            opts += [argv[i], argv[i + 1]]
            i += 2
        else:
            opts.append(argv[i])
            i += 1
    dest = argv[i] if i < len(argv) else ""
    rest = argv[i + 1:]
    if rest[:1] == ["--"]:
        rest = rest[1:]
    remote = shlex.split(" ".join(rest)) if rest else []
    batch = "BatchMode=yes" in opts
    tty = "-t" in opts
    if os.environ.get("FAKE_SSH_CALLS"):
        with open(os.environ["FAKE_SSH_CALLS"], "a") as fh:
            fh.write(json.dumps({"argv": argv, "dest": dest, "remote": remote, "batch": batch, "tty": tty}) + "\n")
    with open(os.environ["FAKE_SSH_STATE"]) as fh:
        state = json.load(fh)
    user, _, host = dest.rpartition("@")
    h = state.get("hosts", {}).get(host)
    if not h or not h.get("up", True):
        sys.stderr.write("ssh: connect to host %s port 22: Operation timed out\n" % host)
        return 255
    if h.get("hostkey_changed"):
        sys.stderr.write("@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\nHost key verification failed.\n")
        return 255
    if user != h.get("user", "maintenance") or h.get("locked") or not h.get("key", True):
        # At the FileVault unlock stage macOS takes a password only; BatchMode never types one.
        sys.stderr.write("%s@%s: Permission denied (publickey,password,keyboard-interactive).\n" % (user, host))
        return 255
    if not remote:
        sys.stderr.write("fake-ssh: an interactive login is not played here\n")
        return 255
    if remote[0] != "sudo":
        sys.stderr.write("fake-ssh: this stand-in runs only sudo bcos-fixed\n")
        return 127
    cmd = [x for x in remote[1:] if x != "-n"]
    if not cmd or cmd[0] != FIXED or h.get("nosudo"):
        sys.stderr.write("sudo: a password is required\n")
        return 1
    real = h["root"].rstrip("/") + FIXED
    env = dict(os.environ, FAKE_AS_USER="root", SUDO_USER=user)
    return subprocess.run([real] + cmd[1:], env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
