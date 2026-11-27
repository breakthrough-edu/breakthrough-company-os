#!/usr/bin/env python3
"""Fault wrapper around fake-lark-cli.py, for the fault sweep in pipe-accept.py.

Counts every lark-cli call in the file $NTH_COUNTER and logs it to $NTH_LOG
("<n> <first three words>"). $NTH_MODE picks the fault at call $NTH_AT:
  none     no fault, the fake answers every call
  blip     call N fails, every other call works (a dropped connection)
  outage   call N and every call after it fail (the network is gone)
  lost     call N reaches the fake and takes effect, then the answer is lost
           (Lark did the work; the caller never heard)
A failed call answers the way lark-cli does: ok false, exit 1.
$NTH_TARGET, when set, is the real lark-cli to run instead of the fake: for
a live run in a test org, never against a real company.
"""
import json
import os
import subprocess
import sys

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake-lark-cli.py")


def main(argv):
    counter = os.environ["NTH_COUNTER"]
    n = int(open(counter).read()) + 1 if os.path.exists(counter) else 1
    with open(counter, "w") as fh:
        fh.write(str(n))
    words = [a for a in argv if not a.startswith("--")][:3]
    if os.environ.get("NTH_LOG"):
        with open(os.environ["NTH_LOG"], "a") as fh:
            fh.write("%d %s\n" % (n, " ".join(words)))
    mode = os.environ.get("NTH_MODE", "none")
    at = int(os.environ.get("NTH_AT", "0"))
    fail = (mode == "blip" and n == at) or (mode == "outage" and n >= at) or (mode == "lost" and n == at)
    target = [os.environ["NTH_TARGET"]] if os.environ.get("NTH_TARGET") else [sys.executable, FAKE]
    if mode == "lost" and n == at:
        subprocess.run(target + argv, capture_output=True)
    if fail:
        print(json.dumps({"ok": False, "error": {
            "message": "simulated %s on call %d (%s)" % (mode, n, " ".join(words))}}))
        return 1
    return subprocess.call(target + argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
