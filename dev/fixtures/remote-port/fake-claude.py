#!/usr/bin/env python3
"""Stand-in for `claude`, for dev/remote-port-accept.py only.

For every Bash call a script makes, it runs the REAL gate hook named in the `--settings` file,
with a real-shaped PreToolUse payload, and honours its answer: a deny becomes the tool result
the model sees, an allow runs the command. So the gate and the stream agree the way the real
harness makes them agree.

State lives in $FAKE_CLAUDE_DIR:
  calls.jsonl    one line per call: argv (the prompt included), cwd, env names
  auth.json      {"loggedIn": true, "probe_ok": true}
  route.json     {"source": "...", "runs": n}: the next n runs name that route in init
  key.json       {"refused": true}: the key the apiKeyHelper hands over is refused (401, retried)
  helper.log     one line per apiKeyHelper call (its exit, whether a key came out; never the key)
  tools.json     {"drop": [...], "add": [...]}: what this Claude Code loads differs from --tools,
                 the way a newer release may drop one (2.1.310 dropped TodoWrite) or add one
  scripts.json   a list of run scripts, the first is used and removed; with none left, a run
                 just answers "ok". A script: {"steps": [...], "init": {...}, "result": "...",
                 "is_error": false, "auth_error": false, "dead_resume": false, "exit": null,
                 "linger": seconds to stay alive after the result, then wake and answer again,
                 "linger_quiet": seconds to stay alive after the result, then exit 0 (Stop hooks)}
"""
import json
import re
import os
import random
import shlex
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


with open(os.path.join(D, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "env": sorted(os.environ), "at": time.time()},
                        ensure_ascii=False) + "\n")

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


auth = load("auth.json", {"loggedIn": True, "probe_ok": True})
change = load("tools.json", {})


def loaded_tools():
    asked = (flag("--tools") or "").split(",") if flag("--tools") else []
    return [x for x in asked if x not in (change.get("drop") or [])] + list(change.get("add") or [])

def knobs_unavailable():
    sb = (json.load(open(flag("--settings"))) if flag("--settings") else {}).get("sandbox") or {}
    return bool(load("sandbox.json", {}).get("unavailable") and sb.get("failIfUnavailable"))


if argv[:2] == ["auth", "status"]:
    emit({"loggedIn": bool(auth.get("loggedIn")), "authMethod": "claude.ai"})
    sys.exit(0)
if "-p" in argv and "--max-turns" in argv and "RP-SANDBOX-PROBE" in (flag("-p") or ""):
    # check's sandbox probe (U41 (2) ⑦). This fake cannot run a real sandbox: it behaves like one
    # when the settings hold the full block, and like no box at all otherwise; sandbox.json in the
    # fake's folder can say the box is unavailable, or that lark-cli fails inside it.
    sb = (json.load(open(flag("--settings"))) if flag("--settings") else {}).get("sandbox") or {}
    knobs = load("sandbox.json", {})
    if knobs.get("unavailable") and sb.get("failIfUnavailable"):
        sys.stderr.write("Error: sandbox is not available on this system (failIfUnavailable is set)\n")
        sys.exit(1)
    boxed = sb.get("enabled") is True and sb.get("allowUnsandboxedCommands") is False
    emit({"type": "system", "subtype": "init", "session_id": "sess-sbx", "tools": loaded_tools(),
          "permissionMode": flag("--permission-mode"), "mcp_servers": [], "apiKeySource": route()[0]})
    if route()[1]:
        refuse_key()
    for line in flag("-p").splitlines():
        if not line.startswith("CMD: "):
            continue
        cmd = line[5:]
        tid = "toolu_sbx_%06x" % random.randrange(16 ** 6)
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}]}})
        if "lark-cli" in cmd:
            bad = knobs.get("lark_fails") or (boxed and not sb.get("enableWeakerNetworkIsolation"))
            text, err = ("tls: failed to verify certificate: x509: OSStatus -26276", True) if bad else ('{"identities": {"user": {"available": true}}}', False)
        elif "urlopen" in cmd:
            text, err = ("urllib.error.HTTPError: HTTP Error 403: Forbidden (sandbox proxy)", True) if boxed else ("REACHED", False)
        else:
            if boxed:
                text, err = ("zsh: operation not permitted", True)
            else:
                subprocess.run(["/bin/sh", "-c", cmd])
                text, err = ("", False)
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}})
    emit({"type": "result", "is_error": False, "result": "DONE", "total_cost_usd": COST})
    sys.exit(0)
if "-p" in argv and "--max-turns" in argv:
    if knobs_unavailable():
        sys.stderr.write("Error: sandbox is not available on this system (failIfUnavailable is set)\n")
        sys.exit(1)
    if flag("--output-format") == "stream-json":
        emit({"type": "system", "subtype": "init", "session_id": "sess-check", "tools": loaded_tools(),
              "permissionMode": flag("--permission-mode"), "mcp_servers": [], "apiKeySource": route()[0]})
        if route()[1]:
            refuse_key()
    if auth.get("probe_ok", True) and os.environ.get("USER") and os.environ.get("SHELL"):
        emit({"type": "result", "is_error": False, "result": "OK", "total_cost_usd": COST})
        sys.exit(0)
    emit({"type": "result", "is_error": True, "result": "OAuth token has expired. Please run /login"})
    sys.exit(1)

scripts = load("scripts.json", [])
script = scripts.pop(0) if scripts else {"steps": [{"text": "ok"}]}
with open(os.path.join(D, "scripts.json.tmp"), "w") as fh:
    json.dump(scripts, fh)
os.replace(os.path.join(D, "scripts.json.tmp"), os.path.join(D, "scripts.json"))

resume = flag("--resume")
if resume and script.get("dead_resume"):
    sys.stderr.write("No conversation found with session ID: %s\n" % resume)
    emit({"type": "result", "is_error": True, "result": "No conversation found with session ID: %s" % resume,
          "session_id": resume, "num_turns": 0})
    sys.exit(1)
sid = resume or "sess-%06d" % random.randrange(10 ** 6)
settings = json.load(open(flag("--settings"))) if flag("--settings") else {}
hook_cmd = None
hook_matcher = None
try:
    hook_cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    hook_matcher = settings["hooks"]["PreToolUse"][0].get("matcher")
except (KeyError, IndexError, TypeError):
    pass
rp_home = None
if hook_cmd:
    parts = shlex.split(hook_cmd)
    if "--home" in parts:
        rp_home = parts[parts.index("--home") + 1]

tools = loaded_tools()
init = {"type": "system", "subtype": "init", "session_id": sid, "tools": tools,
        "permissionMode": flag("--permission-mode"), "mcp_servers": [], "apiKeySource": route()[0]}
init.update(script.get("init") or {})
if not script.get("no_init"):
    emit(init)
    if route()[1]:
        refuse_key()

last_text = ""
turns = 0


def run_hook(tool, tool_input, tid):
    # Claude Code runs a PreToolUse hook only for tools its matcher names (a regex over the name).
    if not hook_cmd or (hook_matcher and not re.fullmatch(hook_matcher, tool)):
        return None
    payload = {"session_id": sid, "transcript_path": "/dev/null", "cwd": os.getcwd(), "permission_mode": flag("--permission-mode"),
               "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "tool_use_id": tid}
    p = subprocess.run(["/bin/sh", "-c", hook_cmd], input=json.dumps(payload), capture_output=True, text=True, timeout=30)
    try:
        o = json.loads(p.stdout) if p.stdout.strip() else {}
    except ValueError:
        o = {"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "hook output unreadable"}}
    h = o.get("hookSpecificOutput") or {}
    return h.get("permissionDecisionReason") if h.get("permissionDecision") == "deny" else None


def tool_use(name, inp):
    tid = "toolu_%08x" % random.randrange(16 ** 8)
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
    return tid


def tool_result(tid, text, err=False):
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}})


for step in script.get("steps", []):
    turns += 1
    if "text" in step:
        last_text = step["text"]
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": step["text"]}]}})
    elif "bash" in step:
        inp = {"command": step["bash"], "description": step.get("description", "")}
        if step.get("background"):
            inp["run_in_background"] = True
        tid = tool_use("Bash", inp)
        denied = run_hook("Bash", inp, tid)
        if denied:
            tool_result(tid, denied, True)
        else:
            p = subprocess.run(["/bin/sh", "-c", step["bash"]], capture_output=True, text=True, timeout=60)
            tool_result(tid, (p.stdout + p.stderr)[-2000:], p.returncode != 0)
    elif "bash_blocked" in step:
        # Claude Code's own pre-execution refusal (live: a standalone sleep): no hook runs.
        tid = tool_use("Bash", {"command": step["bash_blocked"]})
        tool_result(tid, "<tool_use_error>Blocked: standalone %s. Run blocking commands in the background "
                         "with run_in_background: true.</tool_use_error>" % step["bash_blocked"], True)
    elif "bash_nohook" in step:
        tid = tool_use("Bash", {"command": step["bash_nohook"]})
        tool_result(tid, "ran without the hook")
    elif "write" in step:
        inp = {"file_path": step["write"], "content": step.get("content", "")}
        tid = tool_use("Write", inp)
        denied = run_hook("Write", inp, tid)
        if denied:
            tool_result(tid, denied, True)
        else:
            os.makedirs(os.path.dirname(step["write"]), exist_ok=True)
            open(step["write"], "w").write(step.get("content", ""))
            tool_result(tid, "written")
    elif "tool" in step:
        # Any other tool, through the hook when the matcher names it, then its plain effect.
        name, inp = step["tool"], dict(step.get("input") or {})
        tid = tool_use(name, inp)
        denied = None if step.get("nohook") else run_hook(name, inp, tid)
        if denied:
            tool_result(tid, denied, True)
        elif name in ("Write", "Edit", "MultiEdit"):
            fp = inp["file_path"]
            if name == "Write":
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                open(fp, "w").write(inp.get("content", ""))
            else:
                text = open(fp).read()
                for e in ([inp] if name == "Edit" else inp.get("edits", [])):
                    text = text.replace(e["old_string"], e["new_string"])
                open(fp, "w").write(text)
            tool_result(tid, "written")
        elif name == "Read":
            try:
                tool_result(tid, open(inp["file_path"]).read()[:2000])
            except OSError as e:
                tool_result(tid, "<tool_use_error>%s</tool_use_error>" % e, True)
        elif name == "WebFetch":
            tool_result(tid, "fetched %s" % inp.get("url"))
        elif name == "WebSearch":
            tool_result(tid, "search results for %s" % inp.get("query"))
        else:
            tool_result(tid, "ok")
    elif "outbox" in step or "raw_outbox" in step:
        d = os.path.join(os.getcwd(), ".remote-port-outbox")
        os.makedirs(d, exist_ok=True)
        body = step.get("raw_outbox") if "raw_outbox" in step else json.dumps(step["outbox"], ensure_ascii=False)
        open(os.path.join(d, step.get("name", "draft-%d.json" % turns)), "w").write(body)
    elif "forge_held" in step:
        hd = os.path.join(rp_home, "state", "held")
        os.makedirs(hd, exist_ok=True)
        f = dict(step["forge_held"])
        open(os.path.join(hd, "%s.json" % f["id"]), "w").write(json.dumps(f))
    elif "sleep" in step:
        time.sleep(step["sleep"])
    elif "hang" in step:
        if step.get("child"):
            c = subprocess.Popen(["/bin/sleep", "1000"])
            open(os.path.join(D, "child.pid"), "w").write(str(c.pid))
        time.sleep(100000)
    elif "garbage" in step:
        sys.stdout.write(step["garbage"] + "\n")
        sys.stdout.flush()
    elif "exit" in step:
        sys.exit(step["exit"])

if script.get("auth_error"):
    emit({"type": "result", "is_error": True, "result": "OAuth token has expired. Please run /login", "session_id": sid, "num_turns": 0})
    sys.exit(1)
emit({"type": "result", "subtype": "success", "is_error": bool(script.get("is_error")),
      "result": script.get("result", last_text), "session_id": sid, "num_turns": turns, "total_cost_usd": COST})
if script.get("linger_quiet"):
    # Claude Code staying up a moment after its result for his Stop-time hooks, then exiting.
    open(os.path.join(D, "linger.pid"), "w").write(str(os.getpid()))
    time.sleep(script["linger_quiet"])
    open(os.path.join(D, "linger.done"), "a").write("%d\n" % os.getpid())
    sys.exit(0)
if script.get("linger"):
    # Claude Code staying up after its result for a background shell, then waking the model again.
    open(os.path.join(D, "linger.pid"), "w").write(str(os.getpid()))
    time.sleep(script["linger"])
    emit(init)
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "woke again"}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "woke again", "session_id": sid, "num_turns": turns + 1})
sys.exit(0)
