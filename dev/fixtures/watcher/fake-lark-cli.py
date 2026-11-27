#!/usr/bin/env python3
"""Stand-in for lark-cli, for dev/watcher-accept.py only. The Remote Port's fake (event bus,
messages, cards) grown with what the Watcher adds: profiles in a folder, the device flow, user
logins with scopes, per-person Base rights, Base tables, and the write log.

State lives in $FAKE_LARK_DIR (the Remote Port fake's files, plus):
  users.json     profile name -> {"open_id", "scopes": [...], "create": [table ids it may add rows to],
                 "dead": false, "approve": true, "status_id": none|snake|<another id>}
  fields.json    table id -> [{"field_name", "type", "property": {"options": [{"name"}]}}]
  tables.json    table id -> {record id -> {field: value}} (Data Hub, Intake and registry tables)
  writes.jsonl   one line per Base write: the command, the table, --as, the profile, the record
  secrets.jsonl  one line per `profile add`: whether stdin held the value whose sha256 is $FAKE_KEY_SHA256 (never the value)
fail.json takes two more modes for Base writes: "mutate" (the row lands with a number changed, so the
read-back differs), "land-then-fail" (the row lands, then the call fails) and "no-id" (the row lands
and the answer names no record id, so the writer must find it by its Source Ref).
Per lark-cli 1.0.97: one profile per app in a folder; a profile's login lives in its own folder.
$FAKE_APP_CREATE_BASES (comma list, empty by default) names the Bases where the app itself may add
rows: dev/shared-accept.py sets the Operations Base; the Watcher's runs never set it.
"""
import fcntl
import hashlib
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
    if argv[0:1] in (["base"], ["profile"]) or argv[:2] in (["auth", "login"], ["auth", "qrcode"]) or \
            (argv[:2] == ["auth", "status"] and flag("--profile")):
        injected_failure_base()
        return watcher_branch()
    if argv[:2] == ["event", "consume"]:
        injected_failure()
        return consume(argv[2])
    if argv[:2] == ["event", "stop"]:
        sys.exit(bus_stop())
    injected_failure()
    if argv[:2] == ["auth", "scopes"]:
        # Pre-release S4: refused, as the real lark-cli refuses it with credentials passed in from outside.
        out({"ok": False, "error": {"type": "auth", "message": "auth scopes is not available with credentials passed in from outside"}}, 2)
    if argv[:3] == ["api", "GET", "/open-apis/application/v6/scopes"]:
        # Pre-release S4: the app's own scope list in the live shape, only as the app (--as bot), from app_scopes.json:
        # {"tenant", "user", "pending"} (tenant granted, user, tenant requested); {"raw": <json>}; {"refuse": <code>}.
        a = load("app_scopes.json", None)
        if flag("--as") != "bot":
            out({"ok": False, "error": {"type": "auth", "code": 99991663, "message": "the app's scope list is asked as the app"}}, 1)
        if a is None or "refuse" in a:
            out({"ok": False, "error": {"type": "permission", "code": (a or {}).get("refuse", 99991672),
                                        "message": "the fake answers the app's scope list only from app_scopes.json"}}, 1)
        if "raw" in a:
            out(a["raw"])
        out({"ok": True, "identity": "bot", "data": {"scopes":
             [{"scope_name": x, "scope_type": "tenant", "grant_status": 1} for x in a.get("tenant", [])]
             + [{"scope_name": x, "scope_type": "tenant", "grant_status": 0} for x in a.get("pending", [])]
             + [{"scope_name": x, "scope_type": "user", "grant_status": 1} for x in a.get("user", [])]}})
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


# [the Watcher's additions]

def cfg_dir():
    return os.environ.get("LARKSUITE_CLI_CONFIG_DIR") or os.path.expanduser("~/.lark-cli")


def folder_load(name, default):
    try:
        with open(os.path.join(cfg_dir(), name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def folder_save(name, data):
    os.makedirs(cfg_dir(), exist_ok=True)
    with open(os.path.join(cfg_dir(), name), "w") as fh:
        json.dump(data, fh)


def err(code, typ, msg, subtype=None, exit_code=1):
    e = {"type": typ, "code": code, "message": msg}
    if subtype:
        e["subtype"] = subtype
    sys.stderr.write(json.dumps({"ok": False, "error": e}) + "\n")
    sys.exit(exit_code)


def log_write(entry):
    entry["at"] = time.time()
    locked(lambda: open(os.path.join(D, "writes.jsonl"), "a").write(json.dumps(entry, ensure_ascii=False) + "\n"))


def injected_failure_base():
    joined = " ".join(argv)

    def take():
        rules = load("fail.json", [])
        for r in rules:
            if r.get("times", 0) > 0 and r["match"] in joined and r["mode"] in ("mutate", "land-then-fail", "no-id"):
                r["times"] -= 1
                save("fail.json", rules)
                return r["mode"]
        return None
    global BASE_MODE
    BASE_MODE = locked(take)
    if not BASE_MODE:
        injected_failure()


BASE_MODE = None


def user_of():
    """The profile this call runs as, and its login in this folder; None for the app (bot)."""
    if flag("--as") != "user":
        return None, None
    prof = flag("--profile")
    profiles = folder_load("fake-profiles.json", {})
    if not prof or prof not in profiles:
        err(None, "config", "profile %s not found in this folder" % prof, exit_code=3)
    login = folder_load("fake-login.json", {}).get(prof)
    if not login:
        err(99991668, "authentication", "need user login", subtype="token_missing")
    u = load("users.json", {}).get(prof, {})
    if u.get("dead"):
        err(99991677, "authentication", "refresh token expired", subtype="token_expired")
    return prof, dict(login, **{k: v for k, v in u.items() if k in ("create",)})


def tables():
    return load("tables.json", {})


def matrix(recs, only=None):
    names = []
    for f in recs.values():
        for k in f:
            if k not in names:
                names.append(k)
    if only:
        names = [n for n in names if n in only] or list(only)
    ids = list(recs.keys())
    return {"fields": names, "data": [[recs[r].get(n) for n in names] for r in ids], "record_id_list": ids, "has_more": False}


def text(v):
    if isinstance(v, list):
        return ",".join(text(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return "" if v is None else str(v)


def watcher_branch():
    if argv[:2] == ["profile", "add"]:
        secret = sys.stdin.read().strip()
        locked(lambda: open(os.path.join(D, "secrets.jsonl"), "a").write(json.dumps(
            {"profile": flag("--name"), "matched": bool(secret) and hashlib.sha256(secret.encode()).hexdigest() == os.environ.get("FAKE_KEY_SHA256"), "folder": cfg_dir()}) + "\n"))
        if not secret:
            err(None, "validation", "empty app secret on stdin")
        profiles = folder_load("fake-profiles.json", {})
        other = [n for n, p in profiles.items() if p["app_id"] == flag("--app-id") and n != flag("--name")]
        if other:
            err(None, "validation", "app %s already has profile %s in this folder" % (flag("--app-id"), other[0]))
        profiles[flag("--name")] = {"app_id": flag("--app-id"), "brand": flag("--brand")}
        folder_save("fake-profiles.json", profiles)
        out({"ok": True, "data": {"name": flag("--name")}})
    if argv[:2] == ["auth", "qrcode"]:
        sys.stdout.write("##  ##\n #### \n##  ##\n")
        sys.exit(0)
    prof = flag("--profile")
    if argv[:2] == ["auth", "login"] and "--no-wait" in argv:
        if prof not in folder_load("fake-profiles.json", {}):
            err(None, "config", "no such profile", exit_code=3)
        pend = folder_load("fake-pending.json", {})
        pend[prof] = {"scope": flag("--scope") or "", "domain": flag("--domain")}
        folder_save("fake-pending.json", pend)
        out({"verification_url": "https://open.larksuite.com/device?code=%s" % prof, "device_code": "dc-%s" % prof, "expires_in": 600})
    if argv[:2] == ["auth", "login"] and flag("--device-code"):
        u = load("users.json", {}).get(prof, {})
        if not u.get("approve", True):
            err(None, "authentication", "authorization_pending timed out", subtype="expired_token")
        logins = folder_load("fake-login.json", {})
        # Lark remembers every scope this person ever granted this app (U40 (8) ③): users.json's own
        # list is what the login ends up holding, whatever was asked.
        asked = (folder_load("fake-pending.json", {}).get(prof) or {}).get("scope", "").split()
        # Lark adds its own two housekeeping scopes to every user login, unasked (R1 live, finding 6).
        lark_own = {"auth:user.id:read", "offline_access"}
        logins[prof] = {"open_id": u.get("open_id", "ou_%s" % prof), "scopes": sorted(set(asked) | lark_own | set(u.get("extra_scopes", [])))}
        folder_save("fake-login.json", logins)
        if u.get("dead"):  # a fresh sign-in replaces an expired one
            def revive():
                users = load("users.json", {})
                users.setdefault(prof, {})["dead"] = False
                save("users.json", users)
            locked(revive)
        out({"ok": True, "data": {"user_open_id": logins[prof]["open_id"]}})
    if argv[:2] == ["auth", "status"]:
        login = folder_load("fake-login.json", {}).get(prof)
        u = load("users.json", {}).get(prof, {})
        if not login:
            out({"identities": {}})
        dead = bool(u.get("dead"))
        if "--verify" in argv and dead:
            out({"ok": False, "error": {"code": 20003, "message": "token expired"}}, 1)
        # lark-cli 1.0.97's shape (live run): camelCase, the login's own id at identities.user.openId.
        # An app identity listed before it carries an openId too, so a reader that searches the whole
        # answer takes the wrong one. users.json "status_id": "none" leaves the id out, "snake" gives
        # open_id the old way, and any other value is given as the id (someone else's login).
        user = {"userName": prof, "tokenStatus": "expired" if dead else "valid", "expiresAt": "2099-01-01T00:00:00Z",
                "refreshExpiresAt": "2099-01-01T00:00:00Z", "grantedAt": "2026-11-18T00:00:00Z", "scope": " ".join(login["scopes"])}
        how = u.get("status_id")
        if how == "snake":
            user["open_id"] = login["open_id"]
        elif how not in ("none",):
            user["openId"] = how or login["open_id"]
        out({"identities": {"bot": {"appId": "cli_fake", "openId": "ou_app_bot"}, "user": user}})
    # Base: as a person (their login, their rights) or as the app (never the Data Hub).
    prof, login = user_of()
    base, table = flag("--base-token"), flag("--table-id")
    if prof is None and base == os.environ.get("FAKE_DATA_HUB", "hub"):
        err(91403, "permission", "the app has no permission on this base")
    if argv[:2] == ["base", "+field-list"]:
        out({"ok": True, "data": {"items": load("fields.json", {}).get(table, [])}})
    if argv[:2] == ["base", "+record-list"]:
        recs = dict(tables().get(table, {}))
        fj = flag("--filter-json")
        if fj:
            conds = json.loads(fj).get("conditions", [])
            recs = {r: f for r, f in recs.items() if all(op == "==" and text(f.get(fld)) == text(v) for fld, op, v in conds)}
        only = flags("--field-id") or None
        out({"ok": True, "data": matrix(recs, only)})
    if argv[:2] == ["base", "+record-get"]:
        recs = tables().get(table, {})
        got = {r: recs[r] for r in flags("--record-id") if r in recs}
        out({"ok": True, "data": matrix(got)})
    if argv[:2] == ["base", "+record-batch-create"]:
        # The app adds rows only to a Base named in $FAKE_APP_CREATE_BASES (the Operations Base, for
        # dev/shared-accept.py); the Watcher's own runs leave it empty, so the app may add rows nowhere.
        app_ok = prof is None and base in (os.environ.get("FAKE_APP_CREATE_BASES") or "").split(",")
        if prof is None and not app_ok:
            err(91403, "permission", "the app may not add rows to the Data Hub")
        if not app_ok and table not in (login.get("create") or []):
            err(91403, "permission", "no permission to add records")
        body = json.loads(flag("--json"))

        def create():
            t = load("tables.json", {})
            db = load("db.json", {})
            ids = []
            for f in body["create_records"]:
                rid = new_id(db, "rec")
                row = dict(f)
                if BASE_MODE == "mutate":
                    for k, v in row.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            row[k] = v + 1
                            break
                row["Created by"] = [{"id": login["open_id"], "name": prof}] if prof else [{"id": "ou_app_bot", "name": "app"}]
                t.setdefault(table, {})[rid] = row
                ids.append(rid)
            save("tables.json", t)
            save("db.json", db)
            return ids
        ids = locked(create)
        log_write({"cmd": "+record-batch-create", "base": base, "table": table, "as": "user" if prof else "bot", "profile": prof, "records": ids})
        if BASE_MODE == "land-then-fail":
            err(1, "internal", "connection reset")
        if BASE_MODE == "no-id":
            out({"ok": True, "data": {"records_created": len(ids)}})
        out({"ok": True, "data": {"record_id_list": ids}})
    if argv[:2] == ["base", "+record-batch-update"]:
        body = json.loads(flag("--json"))

        def update():
            t = load("tables.json", {})
            for rid, f in body["update_records"].items():
                t.setdefault(table, {}).setdefault(rid, {}).update(f)
            save("tables.json", t)
        locked(update)
        log_write({"cmd": "+record-batch-update", "base": base, "table": table, "as": "user" if prof else "bot", "profile": prof,
                   "records": list(body["update_records"])})
        out({"ok": True, "data": {}})
    if argv[:2] in (["base", "+record-upsert"], ["base", "+record-delete"], ["base", "+record-batch-delete"]):
        log_write({"cmd": argv[1], "base": base, "table": table, "as": flag("--as"), "profile": prof})
        out({"ok": True, "data": {}})
    out({"ok": False, "error": {"code": 404, "message": "fake lark-cli does not know: %s" % " ".join(argv[:3])}}, 1)


main()
