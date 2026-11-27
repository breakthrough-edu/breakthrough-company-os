#!/usr/bin/env python3
"""Stand-in for `lark-cli`, for dev/auditor-accept.py only: the Auditor app's view of a company.

State in $FAKE_LARK_DIR:
  world.json   {"bases": {base: {table_id: {"name": str, "records": {rec: {field: value}}}}},
                "readable_bases": [base ...]     the bases the app may read (view)
                "writable_bases": [base ...]     the bases the app may add and change rows in (Operations)
                "nodes": {token: {"space", "parent", "title", "owner", "obj_type", "sharing", "content",
                                  "deny_node", "deny_sharing", "deny_fetch", "shared": bool}}
                "spaces": {space: {"members": [{member_id, member_type, member_role}], "deny": bool}}}
               A node is readable when it or an ancestor has "shared": true (a container share on the
               subtree root, as wiki-sync's share-app gives the Auditor).
  calls.jsonl  one line per call: argv and the LARKSUITE_CLI_* names in the env (never a value)
  writes.jsonl one line per call that would change anything, allowed or not
  fail.json    [{"match": "<substring of argv>", "times": n, "mode": "429" | "exit1"}]

Errors are printed as lark-cli prints them: {"ok": false, "error": {"code", "type", "message"}} on
stderr, exit 1. Codes: 131006 / 1063002 / 91403 refusals, 131005 not found.
"""
import fcntl
import json
import os
import sys
import time

D = os.environ.get("FAKE_LARK_DIR") or sys.exit("FAKE_LARK_DIR not set")
argv = sys.argv[1:]
WRITE_VERBS = ("+record-batch-create", "+record-batch-update", "+record-upsert", "+record-delete", "+record-batch-delete",
               "+field-create", "+field-update", "+table-create", "+node-create", "+node-delete", "+move", "+update",
               "+update-title", "+member-add", "+member-remove", "permission.public", "permission.members", "+node-copy")


def locked(fn):
    with open(os.path.join(D, ".lock"), "a+") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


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


def append(name, obj):
    locked(lambda: open(os.path.join(D, name), "a").write(json.dumps(obj, ensure_ascii=False) + "\n"))


def flag(name, default=None):
    vals = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name]
    return vals[-1] if vals else default


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.exit(0)


def err(code, typ, message):
    sys.stderr.write(json.dumps({"ok": False, "error": {"code": code, "type": typ, "message": message}}) + "\n")
    sys.exit(1)


append("calls.jsonl", {"argv": argv, "env": sorted(k for k in os.environ if k.startswith("LARKSUITE_CLI_")), "at": time.time()})

if any(v in argv[:3] for v in WRITE_VERBS):
    append("writes.jsonl", {"argv": argv[:2], "base": flag("--base-token"), "table": flag("--table-id"), "token": flag("--token") or flag("--node-token")})

for r in load("fail.json", []):
    if r.get("times", 0) > 0 and r["match"] in " ".join(argv):
        rules = load("fail.json", [])
        for x in rules:
            if x["match"] == r["match"] and x.get("times", 0) > 0:
                x["times"] -= 1
                break
        save("fail.json", rules)
        if r["mode"] == "429":
            err(99991400, "rate_limit", "request trigger frequency limit (429)")
        err(1, "internal", "failed")

# Pre-release S4: `auth scopes` is refused, as the real lark-cli refuses it when the app's credentials come
# from outside (round 8b); the old check that called it can therefore never pass a scope test here.
if argv[:2] == ["auth", "scopes"]:
    err(None, "auth", "auth scopes is not available with credentials passed in from outside")

if flag("--as") != "bot" or not os.environ.get("LARKSUITE_CLI_TENANT_ACCESS_TOKEN"):
    err(99991663, "auth", "the fake answers only the app, with its tenant token")

# Pre-release S4: the app's own scope list, `api GET /open-apis/application/v6/scopes --as bot`, in the live
# shape ({ok, identity, data: {scopes: [{scope_name, scope_type, grant_status}]}}), built from app_scopes.json:
#   {"tenant": [...], "user": [...], "pending": [...]}  tenant granted (1), user scopes, tenant requested (0)
#   {"raw": <any JSON>}                                 printed as is, exit 0 (an odd or empty answer)
#   {"refuse": <code>}                                  refused with that Lark code
# Absent: refused with 99991672, as an app Lark will not answer.
if argv[:3] == ["api", "GET", "/open-apis/application/v6/scopes"]:
    a = load("app_scopes.json", None)
    if a is None or "refuse" in a:
        err((a or {}).get("refuse", 99991672), "permission", "the fake answers the app's scope list only from app_scopes.json")
    if "raw" in a:
        out(a["raw"])
    sc = ([{"scope_name": x, "scope_type": "tenant", "grant_status": 1} for x in a.get("tenant", [])]
          + [{"scope_name": x, "scope_type": "tenant", "grant_status": 0} for x in a.get("pending", [])]
          + [{"scope_name": x, "scope_type": "user", "grant_status": 1} for x in a.get("user", [])])
    out({"ok": True, "identity": "bot", "data": {"scopes": sc}})

W = load("world.json", {})
NODES = W.get("nodes", {})


def matrix(recs, limit=None, offset=0):
    ids = list(recs)
    names = []
    for f in recs.values():
        for k in f:
            if k not in names:
                names.append(k)
    page = ids[offset:offset + limit] if limit else ids[offset:]
    return {"fields": names, "data": [[recs[r].get(n) for n in names] for r in page], "record_id_list": page,
            "has_more": bool(limit) and offset + len(page) < len(ids)}


def text(v):
    if isinstance(v, list):
        return "".join(text(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return "" if v is None else str(v)


def readable(token):
    seen = set()
    while token and token in NODES and token not in seen:
        seen.add(token)
        if NODES[token].get("shared"):
            return True
        token = NODES[token].get("parent")
    return False


def node_out(t):
    n = NODES[t]
    has_child = any(m.get("parent") == t for m in NODES.values())
    return {"node_token": t, "space_id": n.get("space", "sp1"), "parent_node_token": n.get("parent", ""), "title": n.get("title", ""),
            "owner": n.get("owner", ""), "obj_type": n.get("obj_type", "docx"), "has_child": has_child, "node_type": "origin"}


def main():
    a2 = argv[:2]
    base, table = flag("--base-token"), flag("--table-id")
    if a2[0] == "base":
        bases = W.get("bases", {})
        if base not in bases:
            err(91402, "not_found", "base not found")
        if base not in W.get("readable_bases", []):
            err(91403, "permission", "the app has no permission on this base")
        if a2 == ["base", "+table-list"]:
            out({"ok": True, "data": {"tables": [{"table_id": t, "table_name": v.get("name")} for t, v in bases[base].items()]}})
        if table not in bases[base]:
            err(91402, "not_found", "table not found")
        recs = bases[base][table].setdefault("records", {})
        if a2 == ["base", "+record-list"]:
            fj = flag("--filter-json")
            got = dict(recs)
            if fj:
                conds = json.loads(fj).get("conditions", [])
                got = {r: f for r, f in got.items() if all(op == "==" and text(f.get(fld)) == text(v) for fld, op, v in conds)}
            out({"ok": True, "data": matrix(got, int(flag("--limit") or 0) or None, int(flag("--offset") or 0))})
        if a2 == ["base", "+record-get"]:
            rid = flag("--record-id")
            out({"ok": True, "data": matrix({rid: recs[rid]} if rid in recs else {})})
        if a2 in (["base", "+record-batch-create"], ["base", "+record-batch-update"]):
            if base not in W.get("writable_bases", []):
                err(91403, "permission", "the app may only read this base")
            body = json.loads(flag("--json"))

            def write():
                w = load("world.json", {})
                rs = w["bases"][base][table].setdefault("records", {})
                ids = []
                if "create_records" in body:
                    for f in body["create_records"]:
                        rid = "rec%04d" % (len(rs) + 1)
                        row = {}
                        for k, v in f.items():
                            row[k] = v[0] if isinstance(v, list) and v and isinstance(v[0], str) else v
                        rs[rid] = row
                        ids.append(rid)
                else:
                    for rid, f in body["update_records"].items():
                        for k, v in f.items():
                            rs.setdefault(rid, {})[k] = v[0] if isinstance(v, list) and v and isinstance(v[0], str) else v
                save("world.json", w)
                return ids
            ids = locked(write)
            out({"ok": True, "data": {"record_id_list": ids} if ids else {}})
        err(404, "unknown", "fake lark-cli does not know: %s" % " ".join(argv[:3]))
    if a2 == ["wiki", "+node-get"]:
        t = flag("--node-token")
        if t not in NODES:
            err(131005, "not_found", "node not found")
        if not readable(t) or NODES[t].get("deny_node"):
            err(131006, "permission", "permission denied")
        out({"ok": True, "data": {"node": node_out(t)}})
    if a2 == ["wiki", "+node-list"]:
        p = flag("--parent-node-token")
        if p not in NODES or not readable(p):
            err(131006, "permission", "permission denied")
        # lark-cli 1.0.97's +node-list items carry no owner (step 23 round 1, transcript:355); +node-get does.
        out({"ok": True, "data": {"items": [{k: v for k, v in node_out(t).items() if k != "owner"} for t, n in NODES.items() if n.get("parent") == p],
                                  "has_more": False}})
    if a2 == ["wiki", "+member-list"]:
        sp = W.get("spaces", {}).get(flag("--space-id"))
        if sp is None or sp.get("deny"):
            err(131006, "permission", "permission denied")
        out({"ok": True, "data": {"members": sp.get("members", []), "has_more": False}})
    if a2 == ["drive", "+permission-get-setting"]:
        t = flag("--token")
        if t not in NODES or not readable(t):
            err(131006, "permission", "permission denied")
        if NODES[t].get("deny_sharing"):
            err(1063002, "permission", "no permission to read this document's permission settings")
        if os.environ.get("FAKE_SHARING_SCOPE") or os.path.exists(os.path.join(D, "sharing-scope")):
            sys.stdout.write(json.dumps({"ok": False, "identity": "bot", "error": {"type": "permission", "subtype": "missing_scope", "code": 99991672,
                "message": "Access denied. One of the following scopes is required: [drive:drive, drive:drive:readonly, drive:file, docs:doc, "
                           "sheets:spreadsheet, wiki:wiki, bitable:bitable]"}}) + "\n")
            sys.exit(1)
        out({"ok": True, "data": {"permission_public": {"link_share_entity": NODES[t].get("sharing", "tenant_readable"),
                                                        "external_access_entity": "closed"}}})
    if a2 == ["docs", "+fetch"]:
        t = (flag("--doc") or "").rstrip("/").split("/")[-1]
        if t not in NODES or not readable(t) or NODES[t].get("deny_fetch"):
            err(131006, "permission", "permission denied")
        out({"ok": True, "data": {"document": {"content": NODES[t].get("content", "")}}})
    err(404, "unknown", "fake lark-cli does not know: %s" % " ".join(argv[:3]))


main()
