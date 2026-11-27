#!/usr/bin/env python3
"""Stand-in for `lark-cli` run as the Chief's own login (`--as user --profile <p>`), for dev/handover-accept.py only.

It answers from the same world as the Auditor's fake (dev/fixtures/auditor/fake-lark-cli.py), which it runs with
the identity swapped, and keeps one line per call in $FAKE_LARK_DIR/user-calls.jsonl (argv only). Anything not
asked as a user with a profile is refused, so a call that should have gone as the Chief cannot pass as the app.
"""
import json
import os
import sys

D = os.environ.get("FAKE_LARK_DIR") or sys.exit("FAKE_LARK_DIR not set")
argv = sys.argv[1:]


def flag(name):
    return next((argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name), None)


if flag("--as") != "user" or not flag("--profile"):
    sys.stderr.write(json.dumps({"ok": False, "error": {"code": 99991663, "type": "auth",
                                                        "message": "this fake answers only --as user with a --profile"}}) + "\n")
    sys.exit(1)
with open(os.path.join(D, "user-calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": argv}) + "\n")
i = argv.index("--profile")
rest = argv[:i] + argv[i + 2:]
rest[rest.index("--as") + 1] = "bot"
app_fake = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "auditor", "fake-lark-cli.py")
os.execve(sys.executable, [sys.executable, app_fake] + rest, dict(os.environ, LARKSUITE_CLI_TENANT_ACCESS_TOKEN="t-founder-fake"))
