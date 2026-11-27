#!/usr/bin/env python3
"""Stand-in for `claude`, for dev/watcher-accept.py only: a drafting model with no tools.

It drafts by a rule the tests control, from the NEW messages only (never the context, never the
examples): a message whose text holds `table=<Table>` becomes one draft of that table, its other
`key=value` pairs the fields (keys are Latin letters; values end at the next space; `_` stands for a space in both). `unsure=<field>`
marks a field unsure. `with=<message id>` cites another message too. A message whose block says an
image follows becomes a draft from $FAKE_CLAUDE_DIR/image.json ({"table", "fields"}). Anything else
is listed under not_records.

State in $FAKE_CLAUDE_DIR:
  calls.jsonl  one line per call: argv and the whole stdin (so a test can search what the model saw)
  auth.json    {"loggedIn": true}
  route.json   {"source": "...", "runs": n}: the next n runs name that route in init
  key.json     {"refused": true}: the key the apiKeyHelper hands over is refused (401, retried)
  helper.log   one line per apiKeyHelper call (never the key)
  mode.json    {"garbage": n, "cage": n, "login": n}: the next n drafting runs answer garbage, load a
               tool (a cage breach), or fail the login; {"second": {"model": "opus", "field": "Amount",
               "value": "999"}}: a run on that model reads that field differently;
               {"cite": "wrapper"}: cite each message by its <material id> (as live Sonnet did in 2
               of 3 runs) and give digits as JSON numbers; {"replay": "<file>"}: answer that file's
               text verbatim (a real live answer, dev/fixtures/watcher/live/)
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


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def settings_of():
    try:
        return json.load(open(flag("--settings"))) if flag("--settings") else {}
    except (OSError, ValueError):
        return {}


def route_of():
    """What Claude Code 2.1.310 names in system/init `apiKeySource` (probe 2026-11-18): a key in the
    environment beats the settings' apiKeyHelper, which beats the subscription login (`none`).
    Returns (source, refused). route.json in the fake's folder forces another answer for the next
    n runs ({"source": ..., "runs": n}); key.json {"refused": true} is a key Anthropic refuses. The
    helper really runs (it asks the fake Keychain); helper.log counts the calls, never the key."""
    forced = load("route.json", {})
    if forced.get("runs", 0) > 0:
        forced["runs"] -= 1
        with open(os.path.join(D, "route.json"), "w") as fh:
            json.dump(forced, fh)
        return forced.get("source"), False
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY", True
    helper = settings_of().get("apiKeyHelper")
    if helper:
        p = subprocess.run(["/bin/sh", "-c", helper], capture_output=True, text=True, timeout=30)
        with open(os.path.join(D, "helper.log"), "a") as fh:
            fh.write("called exit=%d got_key=%s\n" % (p.returncode, bool(p.stdout.strip())))
        return "apiKeyHelper", bool(p.returncode != 0 or not p.stdout.strip() or load("key.json", {}).get("refused"))
    return "none", False


ROUTE = None


def route():
    global ROUTE
    if ROUTE is None:
        ROUTE = route_of()
    return ROUTE


def refuse_key():
    """A refused key: Claude Code retries a 401 up to ten times over minutes (probe 2026-11-18)."""
    for i in range(1, 11):
        emit({"type": "system", "subtype": "api_retry", "attempt": i, "max_retries": 10, "retry_delay_ms": 300,
              "error_status": 401, "error": "authentication_failed"})
        time.sleep(0.3)
    emit({"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key \u00b7 Fix external API key", "total_cost_usd": 0})
    sys.exit(1)


COST = 0.0123


stdin = ""
if "--input-format" in argv:
    stdin = sys.stdin.read()
with open(os.path.join(D, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": argv, "stdin": stdin, "cwd": os.getcwd(), "at": time.time(), "env": sorted(os.environ)}, ensure_ascii=False) + "\n")

if argv[:2] == ["auth", "status"]:
    emit({"loggedIn": bool(load("auth.json", {"loggedIn": True}).get("loggedIn")), "authMethod": "claude.ai"})
    sys.exit(0)
if "-p" in argv and "--max-turns" in argv:
    if flag("--output-format") == "stream-json":
        emit({"type": "system", "subtype": "init", "session_id": "sess-probe", "tools": ["Read"], "permissionMode": "default",
              "mcp_servers": [], "apiKeySource": route()[0]})
        if route()[1]:
            refuse_key()
    ok = load("auth.json", {"loggedIn": True}).get("loggedIn")
    emit({"type": "result", "is_error": not ok, "result": "OK" if ok else "OAuth token has expired. Please run /login", "total_cost_usd": COST if ok else 0})
    sys.exit(0 if ok else 1)

mode = load("mode.json", {})


def take(key):
    if mode.get(key, 0) > 0:
        mode[key] -= 1
        with open(os.path.join(D, "mode.json"), "w") as fh:
            json.dump(mode, fh)
        return True
    return False


asked = (flag("--tools") or "").split(",") if flag("--tools") else []
tools = asked + (["Bash"] if take("cage") else [])
emit({"type": "system", "subtype": "init", "session_id": "sess-w", "tools": tools,
      "permissionMode": flag("--permission-mode"), "mcp_servers": [], "apiKeySource": route()[0]})
if route()[1]:
    refuse_key()
if take("login"):
    emit({"type": "result", "is_error": True, "result": "OAuth token has expired. Please run /login"})
    sys.exit(1)

msg = json.loads(stdin.strip().splitlines()[0]) if stdin.strip() else {}
blocks = (msg.get("message") or {}).get("content") or []
prompt = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
images = sum(1 for b in blocks if b.get("type") in ("image", "document"))

if mode.get("replay"):
    answer = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "live", mode["replay"])).read()
elif take("garbage"):
    answer = "I am sorry, I cannot help with that."
else:
    head = "The new messages. Draft only from these."
    new = prompt.split(head, 1)[1] if head in prompt else ""
    drafts, nots = [], []
    wrapper = mode.get("cite") == "wrapper"
    for wid, body in re.findall(r'<material id="([^"]+)" kind="message">\n(.*?)\n</material id="[^"]+">', new, re.S):
        lines = body.split("\n")
        hdr = lines[1] if len(lines) > 1 else ""
        m = re.match(r"^(m\d+) · ", hdr)
        if not m:
            continue
        mid = wid if wrapper else m.group(1)
        text = "\n".join(lines[2:])
        if "for this message follows as attachment" in text:
            img = load("image.json", None)
            if img:
                drafts.append({"table": img["table"], "fields": img["fields"], "from": [mid], "unsure": []})
                continue
        pairs = dict((k.replace("_", " "), v.replace("_", " ")) for k, v in re.findall(r"(?<![\w])([A-Za-z][A-Za-z_]*)=(\S+)", text))
        if "table" not in pairs:
            nots.append(mid)
            continue
        table = pairs.pop("table")
        unsure = [{"field": pairs.pop("unsure"), "why": "hard to read"}] if "unsure" in pairs else []
        cite = [mid] + ([pairs.pop("with")] if "with" in pairs else [])
        fields = {k.strip(): (int(v) if wrapper and v.isdigit() else v) for k, v in pairs.items()}
        sec = mode.get("second") or {}
        if sec and flag("--model") == sec.get("model") and sec.get("field") in fields:
            fields[sec["field"]] = sec["value"]
        drafts.append({"table": table, "fields": fields, "from": cite, "unsure": unsure})
    answer = "Here is the draft.\n" + json.dumps({"drafts": drafts, "not_records": nots}, ensure_ascii=False) + "\nDone."

emit({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
emit({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": "sess-w", "num_turns": 1, "total_cost_usd": COST})
sys.exit(0)
