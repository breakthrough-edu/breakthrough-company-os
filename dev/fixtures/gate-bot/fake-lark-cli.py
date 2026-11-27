#!/usr/bin/env python3
"""Stand-in for lark-cli, for dev/gate-bot-accept.py only. The Watcher's fake (the event bus, messages,
cards, profiles in a folder, the device flow and its logins) with what a Gate bot adds on top. Calls
it does not answer itself are handed to dev/fixtures/watcher/fake-lark-cli.py unchanged, so the two
cannot drift on the shapes they share.

Added here (state in $FAKE_LARK_DIR, beside the Watcher fake's files):
  users.json   profile -> {"open_id", "create": [tables], "read": [tables: every row], "read_own":
               [tables: rows they created or own], "update": [tables: any row they see], "update_own":
               [tables], "fields": {table: [columns they may change]}, "refuse_code": 800020812, ...}
               (a table in no list is closed to them: a Mirror, say)
  fields.json  table id -> columns; views.json table id -> {view id: {"name", "where": [[col, op, v]]}}
  tables.json  every Base's tables by table id (registry, Data Hub, Operations)
  wiki.json    {"spaces": [the app's wiki spaces], "nodes": {token: node}, "shared": [tokens shared to
               the app], "docs": {obj_token: text}}
  chats.json   chat id -> {"chat_mode", "external", "bot_in": bool, "members": [{"member_id", "name"}]}
  perms.json   token -> [{"member_id", "perm"}]   (drive +member-list, for check --chief)
  fail.json    the Watcher fake's modes, and for a Base call "refuse" (91403), "refuse-record" (the
               person's own refusal code), "not-found" (ok:true with record_not_found), "exit1"
  app_open.json  [bases the app itself may read]: a misconfigured share, for the self-check
$FAKE_FOUNDER_ALL lets a person's login reach every Base (the Chief's own, for check --chief).

lark-cli 1.0.97's api conventions (step 23 round 2, R1 and R2, from the live run's out/):
  an api path with '?' or '#' is refused exit 2, {"ok": false, "error": {"type": "validation",
  "subtype": "invalid_argument", "message": "path must not contain a query string or fragment", ...}};
  query parameters come only from --params '<json>'; a success is {"ok": true, "identity", "data"}
  with the body's data; base +field-list answers data.fields ([{id, name, type}]).
  $FAKE_BOT_INFO_SHAPE picks where GET /open-apis/bot/v3/info keeps `bot` (not settled live yet):
  top (default: beside an empty data), data (inside data), raw (Lark's bare body), none (no bot).
  bots.json  chat id -> [{"bot_id", "bot_name"}]  (im chat.members bots; default: the bot alone)
  fail.json  mode "scope" on an api GET: 99991672 naming the scope in "scope" (default wiki:space:retrieve)

Step 23 round 3:
  app_scopes.json  {"tenant": [...], "user": [...], "pending": [...]}: the app's own scope list, answered to
               `api GET /open-apis/application/v6/scopes --as bot` in the live shape (tenant granted, user,
               tenant requested and not granted); {"raw": <json>} prints that as is; {"refuse": <code>}
               refuses. Absent, the call is refused. `auth scopes` is always refused (pre-release S4).
  fail.json  mode "scope" on im +chat-messages-list: lark-cli's pre-flight missing_scope for the bot's
               im:message.group_msg (R11), exit 3 as the live catch-up failed.

The app (no --as user) may read the registry Base and write the Operations Base ($FAKE_OPS_BASE); it is
refused the Data Hub ($FAKE_DATA_HUB) and the Intake Base ($FAKE_INTAKE_BASE), even to list tables. A
person reaches only the Data Hub. `+messages-send --user-id X` is kept as chat `p2p_X`, a private chat.
"""
import fcntl
import json
import os
import re
import runpy
import sys
import time
import urllib.parse

D = os.environ.get("FAKE_LARK_DIR") or sys.exit("FAKE_LARK_DIR not set")
HERE = os.path.dirname(os.path.realpath(__file__))
WATCHER_FAKE = os.path.join(HERE, "..", "watcher", "fake-lark-cli.py")
argv = sys.argv[1:]
HUB = os.environ.get("FAKE_DATA_HUB", "hub")
INTAKE = os.environ.get("FAKE_INTAKE_BASE", "intake")
OPS = os.environ.get("FAKE_OPS_BASE", "ops")


def handoff(args):
    sys.argv = [WATCHER_FAKE] + list(args)
    runpy.run_path(WATCHER_FAKE, run_name="__main__")
    sys.exit(0)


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


def err(code, typ, msg, subtype=None, exit_code=1):
    e = {"type": typ, "code": code, "message": msg}
    if subtype:
        e["subtype"] = subtype
    sys.stderr.write(json.dumps({"ok": False, "error": e}) + "\n")
    sys.exit(exit_code)


def record_call():
    env = sorted(k for k in os.environ if k.startswith("LARKSUITE_CLI_"))
    line = {"argv": argv, "cwd": os.getcwd(), "env": env, "at": time.time()}
    locked(lambda: open(os.path.join(D, "calls.jsonl"), "a").write(json.dumps(line, ensure_ascii=False) + "\n"))


def log_write(entry):
    entry["at"] = time.time()
    locked(lambda: open(os.path.join(D, "writes.jsonl"), "a").write(json.dumps(entry, ensure_ascii=False) + "\n"))


def take_fail():
    joined = " ".join(argv)

    def take():
        rules = load("fail.json", [])
        for r in rules:
            if r.get("times", 0) > 0 and r["match"] in joined and r["mode"] in ("refuse", "exit1", "refuse-record", "not-found", "scope", "scope-group", "filter"):
                r["times"] -= 1
                save("fail.json", rules)
                return r["mode"]
        return None
    return locked(take)


def cfg_dir():
    return os.environ.get("LARKSUITE_CLI_CONFIG_DIR") or os.path.expanduser("~/.lark-cli")


def folder_load(name, default):
    try:
        with open(os.path.join(cfg_dir(), name)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def person():
    """(profile, rights) for --as user; (None, None) for the app."""
    if flag("--as") != "user":
        return None, None
    prof = flag("--profile")
    if not prof or prof not in folder_load("fake-profiles.json", {}):
        err(None, "config", "profile %s not found in this folder" % prof, exit_code=3)
    login = folder_load("fake-login.json", {}).get(prof)
    if not login:
        err(99991668, "authentication", "need user login", subtype="token_missing")
    u = load("users.json", {}).get(prof, {})
    if u.get("dead"):
        err(99991677, "authentication", "refresh token expired", subtype="token_expired")
    return prof, dict(u, open_id=login["open_id"])


def text(v):
    if isinstance(v, list):
        return ",".join(text(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return "" if v is None else str(v)


def ids_of(v):
    return [x.get("id") for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict) and x.get("id")]


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


LARK_OPS = ("==", "!=", ">", ">=", "<", "<=", "intersects", "disjoint", "empty", "non_empty")


def refuse_filter(why):
    """Lark's answer to a filter it will not run (the Pro run's typed lookup: 800010513; its message was not kept
    live, so these words stand in)."""
    err(800010513, "api_error", "invalid filter: %s" % why)


def holds(f, cond):
    """lark-cli 1.0.97's --filter-json grammar (its +record-list help and the lark-base filter reference): the ten
    operators of LARK_OPS; a text "contains" is intersects; a select is a list of option names; a day is ExactDate(...).
    Step 23 round 5 (P6): the old words (contains, isEmpty, ...) are refused as Lark refused them live."""
    col, op, val = cond[0], cond[1], cond[2] if len(cond) > 2 else None
    if op not in LARK_OPS:
        refuse_filter("operator %s" % op)
    have = text(f.get(col))
    if isinstance(val, str):
        m = re.match(r"^ExactDate\((\d{4}-\d{2}-\d{2})[^)]*\)$", val)
        if m:
            val = m.group(1)
            have = have[:10]
    if op == "==":
        return have == text(val)
    if op == "!=":
        return have != text(val)
    if op in (">", ">=", "<", "<="):
        a, b = num(have), num(val)
        if a is None or b is None:
            a, b = have, text(val)
        return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]
    vals = [text(v) for v in val] if isinstance(val, list) else [text(val)]
    if op == "intersects":
        return any(v in have for v in vals)
    if op == "disjoint":
        return not any(v in have for v in vals)
    if op == "empty":
        return have == ""
    return have != ""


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


def own(f, oid):
    return oid in ids_of(f.get("Created by")) or oid in ids_of(f.get("Owner"))


def visible(u, table, recs):
    if table in (u.get("read") or []) or table in (u.get("update") or []):
        return dict(recs)
    if table in (u.get("read_own") or []) or table in (u.get("update_own") or []) or table in (u.get("create") or []):
        return {r: f for r, f in recs.items() if own(f, u["open_id"])}
    err(91403, "permission", "no permission to read this table")


# [api GET: the app's own reads]

def ok(data, **extra):
    """lark-cli 1.0.97's success envelope: the body's data, and nothing of Lark's code or msg."""
    obj = {"ok": True, "identity": "user" if flag("--as") == "user" else "bot", "data": data}
    obj.update(extra)
    out(obj)


def api_get(path):
    if "?" in path or "#" in path:
        sys.stdout.write(json.dumps({"ok": False, "identity": "user" if flag("--as") == "user" else "bot", "error": {
            "type": "validation", "subtype": "invalid_argument", "message": "path must not contain a query string or fragment",
            "hint": "pass query parameters with --params and omit URL fragments", "param": "path"}}) + "\n")
        sys.exit(2)
    p = urllib.parse.urlparse(path)
    try:
        q = {k: str(v) for k, v in json.loads(flag("--params") or "{}").items()}
    except ValueError:
        err(None, "validation", "--params is not JSON", subtype="invalid_argument", exit_code=2)
    if p.path == "/open-apis/im/v1/messages":
        # The raw list (Plan Q14 catch-up): Lark's own item shape, start_time in seconds, newest first when
        # asked, and every message of the chat, @ the bot or not (im:message.group_msg).
        db = load("db.json", {})
        t0 = int(q.get("start_time") or 0) * 1000
        ms = [m for m in db.get("messages", {}).values() if m.get("chat_id") == q.get("container_id") and int(m.get("create_time") or 0) >= t0]
        ms.sort(key=lambda m: int(m.get("create_time") or 0), reverse=q.get("sort_type") == "ByCreateTimeDesc")
        cap = int(flag("--page-limit") or 10) * int(q.get("page_size") or 20) if "--page-all" in argv else int(q.get("page_size") or 20)
        items = [{"message_id": m["message_id"], "chat_id": m["chat_id"], "msg_type": m.get("message_type", "text"),
                  "create_time": str(m.get("create_time") or ""), "parent_id": m.get("parent_id") or "", "root_id": m.get("parent_id") or "",
                  "sender": {"id": (m.get("sender") or {}).get("id"), "id_type": "open_id" if (m.get("sender") or {}).get("sender_type") == "user" else "app_id",
                             "sender_type": (m.get("sender") or {}).get("sender_type")},
                  "body": {"content": json.dumps({"text": m.get("content", "")}) if m.get("message_type", "text") == "text" else m.get("content", "")},
                  "mentions": [{"key": x.get("key"), "id": x.get("id"), "id_type": "open_id", "name": "Gate"} for x in (m.get("mentions") or [])]}
                 for m in ms[:cap]]
        ok({"items": items, "has_more": False})
    wiki = load("wiki.json", {})
    if p.path == "/open-apis/bot/v3/info":
        bot = {"open_id": os.environ.get("FAKE_BOT_OPEN_ID", "ou_gatebot"), "app_name": "Gate", "activate_status": 2}
        shape = os.environ.get("FAKE_BOT_INFO_SHAPE", "top")
        if shape == "raw":
            out({"code": 0, "msg": "ok", "bot": bot})
        if shape == "data":
            ok({"bot": bot})
        if shape == "none":
            ok({})
        ok({}, bot=bot)
    if p.path == "/open-apis/wiki/v2/spaces":
        ok({"items": wiki.get("spaces", []), "has_more": False})
    nodes = wiki.get("nodes", {})

    def reachable(tok):
        seen = 0
        while tok and seen < 20:
            if tok in wiki.get("shared", []):
                return True
            tok = (nodes.get(tok) or {}).get("parent_node_token")
            seen += 1
        return False
    if p.path == "/open-apis/wiki/v2/spaces/get_node":
        tok = q.get("token")
        if tok not in nodes or not reachable(tok):
            err(131006, "permission", "no permission to this node")
        ok({"node": nodes[tok]})
    m = re.match(r"^/open-apis/wiki/v2/spaces/([^/]+)/nodes$", p.path)
    if m:
        parent = q.get("parent_node_token")
        if not reachable(parent):
            err(131006, "permission", "no permission to this node")
        kids = [n for n in nodes.values() if n.get("parent_node_token") == parent and n.get("space_id") == m.group(1)]
        ok({"items": kids, "has_more": False})
    m = re.match(r"^/open-apis/docx/v1/documents/([^/]+)/raw_content$", p.path)
    if m:
        node = next((n for n in nodes.values() if n.get("obj_token") == m.group(1)), None)
        if not node or not reachable(node["node_token"]):
            err(1770032, "permission", "forbidden")
        ok({"content": wiki.get("docs", {}).get(m.group(1), "")})
    chats = load("chats.json", {})
    m = re.match(r"^/open-apis/im/v1/chats/([^/]+)(/members(/is_in_chat)?)?$", p.path)
    if m:
        c = chats.get(m.group(1))
        if not c or not c.get("bot_in", True):
            if m.group(3):
                ok({"is_in_chat": False})
            err(232011, "permission", "the bot is not in the chat")
        if m.group(3):
            ok({"is_in_chat": True})
        if m.group(2):
            if q.get("member_id_type") != "open_id":
                err(99992402, "validation", "member_id_type must be open_id here (the fake reads --params)", subtype="invalid_argument")
            ok({"items": c.get("members", []), "has_more": False})
        ok({"chat_mode": c.get("chat_mode", "group"), "external": c.get("external", False), "name": c.get("name", "group")})
    m = re.match(r"^/open-apis/drive/v1/permissions/([^/]+)/members$", p.path)
    if m:
        ok({"items": load("perms.json", {}).get(m.group(1), [])})
    out({"ok": False, "error": {"code": 404, "message": "fake lark-cli does not know GET %s" % p.path}}, 1)


# [base]

def base_branch():
    prof, u = person()
    base, table = flag("--base-token"), flag("--table-id")
    mode = take_fail()
    if mode == "refuse":
        err(91403, "permission", "no permission")
    if mode == "exit1":
        err(1, "internal", "failed")
    if mode == "filter" and flag("--filter-json"):
        refuse_filter("the filter cannot be run")
    if prof is None and base in (HUB, INTAKE) and base not in load("app_open.json", []):
        err(91403, "permission", "the app has no permission on this base")
    if prof is not None and base != HUB and not os.environ.get("FAKE_FOUNDER_ALL"):
        err(91403, "permission", "this person has no permission on this base")
    tables = load("tables.json", {})
    cmd = argv[1]
    if cmd == "+base-get":
        # P17 (step 23 round 5): a Base's own time zone, as msb's registry.py base_time_zone reads it.
        if prof is None and base == HUB:
            err(91403, "permission", "the app has no permission on this base")
        # Step 23 round 6 (T4): base_tz.json {"time_zone": ""} answers with no zone, as a Base whose zone Lark does not name.
        tz = load("base_tz.json", {}).get("time_zone", os.environ.get("FAKE_BASE_TZ", "Asia/Kuala_Lumpur"))
        ok({"base": {"base_token": base, **({"time_zone": tz} if tz else {})}})
    if cmd == "+table-list":
        out({"ok": True, "data": {"items": [{"table_id": t} for t in tables]}})
    if cmd == "+field-list":
        if prof is not None:
            visible(u, table, {})
        fl = load("fields.json", {}).get(table, [])
        ok({"fields": [{"id": "fld%s" % re.sub(r"\W", "", f.get("field_name") or f.get("name") or ""), "name": f.get("field_name") or f.get("name"),
                        "type": f.get("type", "text")} for f in fl], "total": len(fl)})
    if cmd == "+view-list":
        if prof is not None:
            visible(u, table, {})
        vs = load("views.json", {}).get(table, {})
        out({"ok": True, "data": {"items": [{"view_id": k, "view_name": v["name"]} for k, v in vs.items()]}})
    recs = tables.get(table, {})
    if cmd == "+record-list":
        seen = recs if prof is None else visible(u, table, recs)
        conds = []
        if flag("--view-id"):
            v = load("views.json", {}).get(table, {}).get(flag("--view-id"))
            if not v:
                err(1254040, "validation", "view not found")
            conds += v.get("where", [])
        if flag("--filter-json"):
            conds += json.loads(flag("--filter-json")).get("conditions", [])
        seen = {r: f for r, f in seen.items() if all(holds(f, c) for c in conds)}
        off, lim = int(flag("--offset", "0") or 0), int(flag("--limit", "200") or 200)
        keys = list(seen)[off:off + lim]
        d = matrix({k: seen[k] for k in keys}, flags("--field-id") or None)
        d["has_more"] = off + lim < len(seen)
        out({"ok": True, "data": d})
    if cmd == "+record-get":
        seen = recs if prof is None else visible(u, table, recs)
        got = {r: seen[r] for r in flags("--record-id") if r in seen}
        out({"ok": True, "data": matrix(got)})
    if cmd == "+record-batch-create":
        if prof is None and base != OPS:
            err(91403, "permission", "the app may not add rows here")
        if prof is not None and (table not in (u.get("create") or []) or mode == "refuse-record"):
            err(u.get("refuse_code", 91403), "permission", "no permission to add records")
        body = json.loads(flag("--json"))

        def create():
            t = load("tables.json", {})
            db = load("db.json", {})
            made = []
            for f in body["create_records"]:
                db["n"] = db.get("n", 0) + 1
                rid = "rec_%06d" % db["n"]
                row = dict(f)
                who = [{"id": u["open_id"], "name": prof}] if prof else [{"id": "ou_gate_app", "name": "app"}]
                row["Created by"] = who
                row["Last modified by"] = who
                t.setdefault(table, {})[rid] = row
                made.append(rid)
            save("tables.json", t)
            save("db.json", db)
            return made
        made = locked(create)
        log_write({"cmd": cmd, "base": base, "table": table, "as": "user" if prof else "bot", "profile": prof, "records": made})
        out({"ok": True, "data": {"record_id_list": made}})
    if cmd == "+record-batch-update":
        body = json.loads(flag("--json"))
        if prof is not None:
            seen = visible(u, table, recs)
            if mode == "not-found" or any(r not in seen for r in body["update_records"]):
                out({"ok": True, "data": {"error": "record_not_found"}})
            anyrow = table in (u.get("update") or [])
            ownrow = table in (u.get("update_own") or [])
            allowed = (u.get("fields") or {}).get(table)
            for rid, f in body["update_records"].items():
                if not (anyrow or (ownrow and own(seen[rid], u["open_id"]))) or mode == "refuse-record" or \
                        (allowed is not None and any(k not in allowed for k in f)):
                    err(u.get("refuse_code", 800020812), "permission", "no permission to edit this record")
        elif base != OPS:
            err(91403, "permission", "the app may not change rows here")

        def update():
            t = load("tables.json", {})
            for rid, f in body["update_records"].items():
                row = t.setdefault(table, {}).setdefault(rid, {})
                row.update(f)
                row["Last modified by"] = [{"id": u["open_id"], "name": prof}] if prof else [{"id": "ou_gate_app", "name": "app"}]
            save("tables.json", t)
        locked(update)
        log_write({"cmd": cmd, "base": base, "table": table, "as": "user" if prof else "bot", "profile": prof,
                   "records": list(body["update_records"]), "cells": body["update_records"]})
        out({"ok": True, "data": {}})
    if cmd in ("+record-upsert", "+record-delete", "+record-batch-delete"):
        log_write({"cmd": cmd, "base": base, "table": table, "as": flag("--as"), "profile": prof})
        out({"ok": True, "data": {}})
    out({"ok": False, "error": {"code": 404, "message": "fake lark-cli does not know: %s" % " ".join(argv[:2])}}, 1)


def reply():
    """im +messages-reply: in the chat of the message replied to; the parent is kept."""
    def go():
        db = load("db.json", {})
        parent = db.get("messages", {}).get(flag("--message-id")) or {}
        chat = parent.get("chat_id") or load("inbound.json", {}).get(flag("--message-id")) or "?"
        db["n"] = db.get("n", 0) + 1
        mid = "om_%06d" % db["n"]
        interactive = flag("--msg-type") == "interactive"
        db.setdefault("messages", {})[mid] = {"message_id": mid, "chat_id": chat, "parent_id": flag("--message-id"),
                                              "sender": {"id": "cli_bot", "sender_type": "app"},
                                              "message_type": "interactive" if interactive else "text",
                                              "content": flag("--content") if interactive else flag("--markdown") or flag("--text"),
                                              "create_time": str(int(time.time() * 1000))}
        save("db.json", db)
        return mid, chat
    mid, chat = locked(go)
    out({"ok": True, "data": {"message_id": mid, "chat_id": chat}})


def main():
    if argv[:2] == ["auth", "scopes"]:
        # Pre-release S4: refused, as the real lark-cli refuses it with credentials passed in from outside.
        record_call()
        err(None, "auth", "auth scopes is not available with credentials passed in from outside", exit_code=2)
    if argv[:3] == ["api", "GET", "/open-apis/application/v6/scopes"]:
        # Pre-release S4: the app's own scope list in the live shape, only as the app (--as bot); see the header.
        record_call()
        a = load("app_scopes.json", None)
        if flag("--as") != "bot":
            err(99991663, "auth", "the app's scope list is asked as the app (--as bot)")
        if a is None or "refuse" in a:
            err((a or {}).get("refuse", 99991672), "permission", "the fake answers the app's scope list only from app_scopes.json")
        if "raw" in a:
            out(a["raw"])
        out({"ok": True, "identity": "bot", "data": {"scopes":
             [{"scope_name": x, "scope_type": "tenant", "grant_status": 1} for x in a.get("tenant", [])]
             + [{"scope_name": x, "scope_type": "tenant", "grant_status": 0} for x in a.get("pending", [])]
             + [{"scope_name": x, "scope_type": "user", "grant_status": 1} for x in a.get("user", [])]}})
    if argv[:2] == ["im", "+chat-messages-list"] and flag("--as") == "bot":
        if take_fail() == "scope":
            record_call()
            err(99991672, "permission", "missing required scope(s): im:message.group_msg", subtype="missing_scope", exit_code=3)
    if argv[:3] == ["im", "chat.members", "bots"]:
        record_call()
        chat = flag("--chat-id")
        c = load("chats.json", {}).get(chat)
        if not c or not c.get("bot_in", True):
            err(232011, "permission", "the bot is not in the chat")
        ok({"items": load("bots.json", {}).get(chat, [{"bot_id": os.environ.get("FAKE_BOT_OPEN_ID", "ou_gatebot"), "bot_name": "Gate"}])})
    if argv[:2] == ["drive", "+member-list"]:
        record_call()
        out({"ok": True, "data": {"items": load("perms.json", {}).get(flag("--token"), [])}})
    if argv[:2] == ["api", "GET"] or argv[:1] == ["base"] or argv[:2] == ["im", "+messages-reply"]:
        record_call()
        if argv[:2] == ["api", "GET"]:
            mode = take_fail()
            if mode in ("refuse", "exit1"):
                err(91403 if mode == "refuse" else 1, "permission" if mode == "refuse" else "internal", "failed")
            if mode == "scope-group":   # the raw message list on an app whose live list lacks im:message.group_msg
                err(99991672, "permission", "Access denied. One of the following scopes is required: [im:message.group_msg]",
                    subtype="missing_scope", exit_code=3)
            if mode == "scope":
                sc = os.environ.get("FAKE_SCOPE_MISSING", "wiki:space:retrieve")
                err(99991672, "permission", "Access denied. One of the following scopes is required: [wiki:wiki, wiki:wiki:readonly, %s]" % sc,
                    subtype="missing_scope")
            return api_get(argv[2])
        if argv[:1] == ["base"]:
            return base_branch()
        return reply()
    if argv[:2] == ["im", "+messages-send"] and flag("--user-id"):
        i = argv.index("--user-id")
        return handoff(argv[:i] + ["--chat-id", "p2p_%s" % argv[i + 1]] + argv[i + 2:])
    return handoff(argv)


main()
