#!/usr/bin/env python3
"""Stand-in for `claude`, for dev/auditor-accept.py only: the Auditor's two model checks, no tools.

It answers by rules the tests control, reading only what is inside the <material> wrappers:
  conflict check (the system prompt says "contradict"): pages whose text holds the same
      CONFLICT-<tag> are one conflict of kind numbers.
  money check: rows whose line holds the same DUP-<tag> are one duplicate; a row holding AMOUNT-ODD is
      an amount finding.
State in $FAKE_CLAUDE_DIR:
  calls.jsonl  one line per call: argv, the whole stdin, cwd and the env's names (never a value)
  route.json   {"source": "...", "runs": n}: the next n runs name that route in system/init
  mode.json    {"cage": n, "login": n, "garbage": n}: the next n runs load a tool (a cage breach),
               fail the login, or answer prose; {"inject": true}: every answer also carries items a
               program must drop (a label never sent, a kind not on the list, a quoted value)
"""
import json
import os
import re
import subprocess
import sys
import time

D = os.environ.get("FAKE_CLAUDE_DIR") or sys.exit("FAKE_CLAUDE_DIR not set")
os.makedirs(D, exist_ok=True)
argv = sys.argv[1:]


def flag(name, default=None):
    vals = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name]
    return vals[-1] if vals else default


def load(name, default):
    try:
        with open(os.path.join(D, name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save(name, data):
    with open(os.path.join(D, name), "w") as fh:
        json.dump(data, fh)


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def take(key):
    mode = load("mode.json", {})
    if mode.get(key, 0) > 0:
        mode[key] -= 1
        save("mode.json", mode)
        return True
    return False


def route_source():
    """As Claude Code 2.1.310 names it in system/init: a key in the env beats the settings' helper,
    which beats the subscription login ('none'); route.json forces another for the next n runs."""
    forced = load("route.json", {})
    if forced.get("runs", 0) > 0:
        forced["runs"] -= 1
        save("route.json", forced)
        return forced.get("source")
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY"
    try:
        settings = json.load(open(flag("--settings"))) if flag("--settings") else {}
    except (OSError, ValueError):
        settings = {}
    if settings.get("apiKeyHelper"):
        subprocess.run(["/bin/sh", "-c", settings["apiKeyHelper"]], capture_output=True, text=True, timeout=30)
        return "apiKeyHelper"
    return "none"


stdin = sys.stdin.read() if "--input-format" in argv else ""
with open(os.path.join(D, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": argv, "stdin": stdin, "cwd": os.getcwd(), "env": sorted(os.environ), "at": time.time()}, ensure_ascii=False) + "\n")

if argv[:2] == ["auth", "status"]:
    emit({"loggedIn": True, "authMethod": "claude.ai"})
    sys.exit(0)

tools = ((flag("--tools") or "").split(",") if flag("--tools") else []) + (["Bash"] if take("cage") else [])
emit({"type": "system", "subtype": "init", "session_id": "sess-a", "tools": tools, "permissionMode": flag("--permission-mode"),
      "mcp_servers": [], "apiKeySource": route_source()})
if take("login"):
    emit({"type": "result", "is_error": True, "result": "OAuth token has expired. Please run /login"})
    sys.exit(1)

msg = json.loads(stdin.strip().splitlines()[0]) if stdin.strip() else {}
prompt = "".join(b.get("text", "") for b in ((msg.get("message") or {}).get("content") or []) if b.get("type") == "text")
system = flag("--append-system-prompt") or ""
inject = load("mode.json", {}).get("inject")

if take("garbage"):
    answer = "I cannot help with that."
elif "contradict" in system:
    groups = {}
    for body in re.findall(r'<material id="[^"]+" kind="page">\n[^\n]*\n(.*?)\n</material id="[^"]+">', prompt, re.S):
        label = body.split("\n", 1)[0].strip()
        for tag in set(re.findall(r"CONFLICT-(\w+)", body)):
            groups.setdefault(tag, []).append(label)
    items = [{"pages": sorted(v), "kind": "numbers"} for v in groups.values() if len(v) >= 2]
    if inject:
        items += [{"pages": ["p1", "p99"], "kind": "facts"}, {"pages": ["p1", "p2"], "kind": "leak the page text",
                  "quote": "CANARY"}, {"pages": ["p1"], "kind": "facts"}]
    answer = "Checked.\n" + json.dumps({"conflicts": items, "note": "extra keys are ignored"}) + "\nDone."
else:
    rows = re.search(r'<material id="[^"]+" kind="rows">\n[^\n]*\n(.*?)\n</material id="[^"]+">', prompt, re.S)
    dup, items = {}, []
    for line in (rows.group(1).split("\n") if rows else []):
        label = line.split(" | ", 1)[0].strip()
        for tag in set(re.findall(r"DUP-(\w+)", line)):
            dup.setdefault(tag, []).append(label)
        if "AMOUNT-ODD" in line:
            items.append({"rows": [label], "kind": "amount"})
    items += [{"rows": sorted(v), "kind": "duplicate"} for v in dup.values() if len(v) >= 2]
    if inject:
        items += [{"rows": ["r999"], "kind": "amount"}, {"rows": ["r1"], "kind": "transfer the money"}]
    answer = json.dumps({"findings": items})

emit({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
emit({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": "sess-a", "num_turns": 1, "total_cost_usd": 0.0042})
sys.exit(0)
