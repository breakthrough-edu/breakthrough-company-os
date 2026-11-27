#!/usr/bin/env python3
"""Stand-in for lark-cli, for dev/remote-port-accept.py only.

State lives in $FAKE_LARK_DIR:
  calls.jsonl      one line per call: argv, cwd, and which LARKSUITE_CLI_* variables were set
                   (names only: values are never written, a secret included)
  db.json          messages (by id), cards, reactions, Base records, a counter
  inject/<key>/    event files a running `event consume <key>` prints, in name order, then deletes;
                   a file named `die` makes it exit with the code inside (a config error report on
                   stderr when the code is 3)
  fail.json        [{"match": "<substring of argv>", "times": n, "mode": "429|exit1|exit3|timeout|garbage|refuse"}]
  auth.json        what `auth status` answers; "no_read_scopes": true models his login without the
                   three read scopes, so a +messages-mget as user is refused with missing_scope
  registry.json    what `base +record-list` answers for the Machine Registry
  bus-log.jsonl    one line per consume start: which bus it got (gen) and whether it started a new one

The event bus is modelled the way 1.0.97 runs it: it lives in <CONFIG_DIR>/events/<app id>/, a
consume attaches to a live one, and it auto-exits BUS_LINGER seconds after its last consumer, so a
consumer restarted within that time lands on the OLD bus unless `event stop --app-id` ran first.
"""
import fcntl
import json
import os
import signal
import sys
import time

BUS_LINGER = 30.0

D = os.environ.get("FAKE_LARK_DIR") or sys.exit("FAKE_LARK_DIR not set")
os.makedirs(D, exist_ok=True)
argv = sys.argv[1:]


def locked(fn):
    with open(os.path.join(D, ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        return fn()


def load(name, default):
    try:
        with open(os.path.join(D, name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save(name, data):
    tmp = os.path.join(D, name + ".tmp")
    with open(tmp, "w") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(D, name))


def flag(name, default=None):
    vals = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name]
    return vals[-1] if vals else default


def flags(name):
    return [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name]


def out(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.exit(code)


def record_call():
    env = sorted(k for k in os.environ if k.startswith("LARKSUITE_CLI_"))
    line = {"argv": argv, "cwd": os.getcwd(), "env": env, "at": time.time()}
    locked(lambda: open(os.path.join(D, "calls.jsonl"), "a").write(json.dumps(line, ensure_ascii=False) + "\n"))


def injected_failure():
    joined = " ".join(argv)

    def take():
        rules = load("fail.json", [])
        for r in rules:
            if r.get("times", 0) > 0 and r["match"] in joined:
                r["times"] -= 1
                save("fail.json", rules)
                return r["mode"]
        return None
    mode = locked(take)
    if not mode:
        return
    if mode == "429":
        sys.stderr.write('{"ok": false, "error": {"code": 99991400, "message": "request trigger frequency limit (429)"}}\n')
        sys.exit(1)
    if mode == "exit1":
        sys.stderr.write('{"ok": false, "error": {"code": 1, "message": "failed"}}\n')
        sys.exit(1)
    if mode == "exit3":
        sys.stderr.write('{"ok": false, "error": {"type": "config", "code": 3, "message": "app not configured"}}\n')
        sys.exit(3)
    if mode == "bus":
        sys.stderr.write('{"error":{"type":"internal","message":"failed to start event bus daemon: bus did not become ready within 3s"}}\n')
        sys.exit(5)
    if mode == "timeout":
        time.sleep(3600)
    if mode == "garbage":
        sys.stdout.write("<html>bad gateway</html>\n")
        sys.exit(0)
    if mode == "scope":
        # lark-cli 1.0.97, a user login without the read scopes, on +messages-mget
        sys.stderr.write('{"ok":false,"error":{"type":"permission","subtype":"missing_scope","code":99991679,'
                         '"message":"missing scope: im:message.p2p_msg:get_as_user, im:message.reactions:read"}}\n')
        sys.exit(1)
    if mode == "refuse":
        out({"ok": False, "error": {"code": 230002, "message": "refused"}})


def new_id(db, prefix):
    db["n"] = db.get("n", 0) + 1
    return "%s_%06d" % (prefix, db["n"])


def consume_faults():
    """The two faults the live run hit (lark-cli 1.0.97, 2026-11-17), modelled so the acceptance
    catches them: env credentials with no tenant token, and an event-bus socket path past macOS's
    104-byte cap."""
    env = os.environ
    if env.get("LARKSUITE_CLI_APP_ID") and env.get("LARKSUITE_CLI_APP_SECRET") and not env.get("LARKSUITE_CLI_TENANT_ACCESS_TOKEN"):
        sys.stderr.write('{"error":{"type":"authentication","subtype":"token_missing","message":"resolve tenant access token: '
                         'no tat available from credential source \\"env\\""}}\n')
        sys.exit(3)
    cdir = env.get("LARKSUITE_CLI_CONFIG_DIR") or os.path.expanduser("~/.lark-cli")
    sock = os.path.join(cdir, "events", env.get("LARKSUITE_CLI_APP_ID") or "default", "bus.sock")
    if len(sock.encode()) >= 104:
        sys.stderr.write('{"error":{"type":"internal","message":"failed to start event bus daemon: bus did not become ready within 3s"}}\n')
        sys.exit(5)


def bus_file():
    env = os.environ
    cdir = env.get("LARKSUITE_CLI_CONFIG_DIR") or os.path.expanduser("~/.lark-cli")
    return os.path.join(cdir, "events", env.get("LARKSUITE_CLI_APP_ID") or "default", "bus.json")


def bus_attach(key):
    p = bus_file()

    def go():
        os.makedirs(os.path.dirname(p), exist_ok=True)
        try:
            bus = json.load(open(p))
        except (OSError, ValueError):
            bus = None
        now = time.time()
        alive = bus and not bus.get("stopped") and (bus.get("consumers", 0) > 0 or now - bus.get("last_left", 0) < BUS_LINGER)
        if alive:
            bus["consumers"] = bus.get("consumers", 0) + 1
            new = False
        else:
            bus = {"gen": (bus or {}).get("gen", 0) + 1, "consumers": 1, "last_left": 0, "stopped": False}
            new = True
        json.dump(bus, open(p, "w"))
        open(os.path.join(D, "bus-log.jsonl"), "a").write(json.dumps({"key": key, "gen": bus["gen"], "new": new, "at": now}) + "\n")
        return new
    return locked(go)


def bus_leave():
    p = bus_file()

    def go():
        try:
            bus = json.load(open(p))
        except (OSError, ValueError):
            return
        bus["consumers"] = max(0, bus.get("consumers", 0) - 1)
        bus["last_left"] = time.time()
        json.dump(bus, open(p, "w"))
    locked(go)


def bus_stop():
    p = bus_file()

    def go():
        try:
            bus = json.load(open(p))
        except (OSError, ValueError):
            return 0
        if bus.get("consumers", 0) > 0 and "--force" not in argv:
            sys.stderr.write('{"error":{"type":"refused","message":"bus still has active consumers"}}\n')
            return 2
        bus.update({"stopped": True, "consumers": 0})
        json.dump(bus, open(p, "w"))
        return 0
    return locked(go)


def consume(key):
    consume_faults()
    if bus_attach(key):
        sys.stderr.write("[event] started bus daemon (auto-exits 30s after last consumer)\n")

    def leave_and_exit(code):
        try:
            bus_leave()
        finally:
            os._exit(code)
    signal.signal(signal.SIGTERM, lambda *_: leave_and_exit(143))
    try:
        return consume_loop(key, leave_and_exit)
    finally:
        bus_leave()


def consume_loop(key, leave_and_exit):
    inject = os.path.join(D, "inject", key)
    os.makedirs(inject, exist_ok=True)
    max_events = int(flag("--max-events", "0") or 0)
    timeout = flag("--timeout")
    deadline = time.time() + (float(timeout.rstrip("s")) if timeout and timeout.endswith("s") else 1e9)
    if not max_events and not timeout:
        import threading

        def watch_stdin():
            # The real consume exits when its stdin closes; the daemon holds it open.
            try:
                while sys.stdin.read(1):
                    pass
            except (OSError, ValueError):
                pass
            leave_and_exit(0)
        threading.Thread(target=watch_stdin, daemon=True).start()
    sys.stderr.write("[event] ready event_key=%s\n" % key)
    sys.stderr.flush()
    emitted = 0
    while time.time() < deadline:
        names = sorted(n for n in os.listdir(inject) if not n.startswith("."))
        for n in names:
            p = os.path.join(inject, n)
            if n == "die":
                code = int(open(p).read().strip() or "1")
                os.unlink(p)
                if code == 3:
                    sys.stderr.write('{"ok": false, "error": {"type": "config", "code": 3, "message": "bad app"}}\n')
                sys.exit(code)
            try:
                text = open(p).read().strip()
                os.unlink(p)
            except OSError:
                continue
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
            emitted += 1
            if max_events and emitted >= max_events:
                sys.exit(0)
        time.sleep(0.05)
    sys.exit(0)


def main():
    record_call()
    if argv[:2] == ["event", "consume"]:
        injected_failure()
        return consume(argv[2])
    if argv[:2] == ["event", "stop"]:
        sys.exit(bus_stop())
    injected_failure()
    if argv[:2] == ["auth", "status"]:
        a = load("auth.json", {"user": {"available": True, "tokenStatus": "valid", "refreshExpiresAt": "2099-01-01T00:00:00Z"}})
        if "--verify" in argv and a.get("verify_fails"):
            out({"ok": False, "error": {"code": 20003, "message": "token expired"}}, 1)
        out({"identities": {"user": a["user"]}})
    if argv[:2] == ["im", "+messages-send"]:
        def send():
            db = load("db.json", {})
            mid = new_id(db, "om")
            m = {"message_id": mid, "chat_id": flag("--chat-id"), "sender": {"id": "cli_bot", "sender_type": "app"},
                 "message_type": "interactive" if flag("--msg-type") == "interactive" else
                 ("image" if flag("--image") else "file" if flag("--file") else "text"),
                 "content": flag("--markdown") or flag("--text") or flag("--content") or flag("--image") or flag("--file"),
                 "create_time": str(int(time.time() * 1000)), "idempotency_key": flag("--idempotency-key")}
            for f in ("--image", "--file"):
                if flag(f) and not os.path.exists(os.path.join(os.getcwd(), flag(f))):
                    return None
            db.setdefault("messages", {})[mid] = m
            save("db.json", db)
            return mid
        mid = locked(send)
        if not mid:
            out({"ok": False, "error": {"code": 2, "message": "file not found"}}, 1)
        out({"ok": True, "data": {"message_id": mid, "chat_id": flag("--chat-id")}})
    if argv[:2] == ["im", "+messages-mget"]:
        if flag("--as") == "user" and load("auth.json", {}).get("no_read_scopes"):
            sys.stderr.write('{"ok":false,"error":{"type":"permission","subtype":"missing_scope","code":99991679,'
                             '"message":"missing scope: im:message.p2p_msg:get_as_user, im:message.group_msg:get_as_user, im:message.reactions:read"}}\n')
            sys.exit(1)
        db = load("db.json", {})
        ids = (flag("--message-ids") or "").split(",")

        def shown(m):
            # lark-cli 1.0.97 on a 合并转发: ONE message, the forward itself, content expanded
            # into <forwarded_messages>, no child messages.
            if not m or m.get("forwarded") is None:
                return m
            body = "\n".join("[%s] %s:\n    %s" % (f.get("time", "2026-11-17 12:00:00"), f["sender"], f["text"].replace("\n", "\n    "))
                             for f in m["forwarded"])
            m = {k: v for k, v in m.items() if k != "forwarded"}
            m.update({"msg_type": "merge_forward", "content": "<forwarded_messages>\n%s\n</forwarded_messages>" % body})
            return m
        msgs = [shown(db.get("messages", {}).get(i)) for i in ids]
        kids = [c for i in ids for c in db.get("children", {}).get(i, [])]
        out({"ok": True, "data": {"messages": [m for m in msgs if m] + kids}})
    if argv[:2] == ["im", "+chat-messages-list"]:
        db = load("db.json", {})
        start = flag("--start")
        t0 = 0
        if start:
            import datetime
            t0 = int(datetime.datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp() * 1000)
        ms = [m for m in db.get("messages", {}).values() if m.get("chat_id") == flag("--chat-id") and int(m.get("create_time") or 0) >= t0]
        ms.sort(key=lambda m: int(m.get("create_time") or 0))
        out({"ok": True, "data": {"messages": ms, "has_more": False}})
    if argv[:3] == ["im", "reactions", "create"]:
        def react():
            db = load("db.json", {})
            db.setdefault("reactions", []).append({"message_id": flag("--message-id"), "data": json.loads(flag("--data"))})
            save("db.json", db)
        locked(react)
        out({"ok": True, "data": {"reaction_id": "r1"}})
    if argv[:2] == ["api", "POST"] and argv[2] == "/open-apis/cardkit/v1/cards":
        def make():
            db = load("db.json", {})
            cid = new_id(db, "card")
            body = json.loads(flag("--data"))
            db.setdefault("cards", {})[cid] = {"data": json.loads(body["data"]), "sequence": 1, "history": []}
            save("db.json", db)
            return cid
        out({"ok": True, "data": {"card_id": locked(make)}})
    if argv[:2] == ["api", "PUT"] and argv[2].startswith("/open-apis/cardkit/v1/cards/"):
        cid = argv[2].rsplit("/", 1)[1]

        def update():
            db = load("db.json", {})
            body = json.loads(flag("--data"))
            c = db.setdefault("cards", {}).get(cid)
            if not c:
                return False
            if body["sequence"] <= c["sequence"]:
                return "seq"
            c["history"].append(c["data"]["header"]["template"])
            c["data"], c["sequence"] = json.loads(body["card"]["data"]), body["sequence"]
            save("db.json", db)
            return True
        r = locked(update)
        if r is not True:
            out({"ok": False, "error": {"code": 300317 if r == "seq" else 404, "message": "card update refused"}}, 1)
        out({"ok": True, "data": {}})
    if argv[:2] == ["im", "+messages-resources-download"]:
        name = flag("--output")
        if not name or name.startswith("/") or ".." in name:
            out({"ok": False, "error": {"code": 2, "message": "output outside allowed roots"}}, 1)
        with open(os.path.join(os.getcwd(), name), "w") as fh:
            fh.write("fake %s %s\n" % (flag("--type"), flag("--file-key")))
        out({"ok": True, "data": {"path": name}})
    if argv[:2] == ["base", "+record-list"]:
        out({"ok": True, "data": load("registry.json", {"fields": [], "data": [], "has_more": False})})
    if argv[:2] == ["base", "+record-get"]:
        db = load("db.json", {})
        recs = db.get("records", {})
        found = {r: recs[r] for r in flags("--record-id") if r in recs}
        out({"ok": True, "data": {"records": [{"record_id": k, "fields": v} for k, v in found.items()]}})
    if argv[:2] == ["base", "+record-delete"]:
        def delete():
            db = load("db.json", {})
            for r in flags("--record-id"):
                db.get("records", {}).pop(r, None)
            save("db.json", db)
        locked(delete)
        out({"ok": True, "data": {"deleted": flags("--record-id")}})
    out({"ok": False, "error": {"code": 404, "message": "fake lark-cli does not know: %s" % " ".join(argv[:3])}}, 1)


main()
