#!/usr/bin/env python3
"""A stand-in for lark-cli, for dev/pipe-accept.py only. No network.

It answers the calls pipe.py makes, as the Pipe's own app (`--as bot`), with
the envelopes lark-cli 1.0.97 returned on the free test org on 2026-11-14:
  +base-get             data.base{name, time_zone}
  +table-list           data.tables[{id, name, records_count}]
  +field-list           data.fields[{id, name, type, options?, style?}]
  +record-list          data.data (matrix), data.fields, data.field_type_list,
                        data.record_id_list, data.has_more, data.timezone;
                        a datetime cell reads back as ISO with the Base's
                        offset ('2026-11-14T09:30:00.000+08:00'), a select as
                        ['Option'], a number as a number
  +record-batch-create  {"create_records": [{...}]} -> data.record_id_list;
                        a select value that is not an option fails the whole
                        call (800030005 not_found), as it did live
  +record-batch-update  {"update_records": {rec: {...}}} -> data.ignored_fields;
                        an unknown record id is ignored, as lark-cli says
State is the JSON file $FAKE_LARK_STATE: {"bases": {token: {name, time_zone,
tables: {tbl: {name, fields: [...], records: {rec: {name: value}}}}}}}.
Every call is appended to $FAKE_LARK_CALLS (one JSON line: args and whether
LARKSUITE_CLI_TENANT_ACCESS_TOKEN was set and no profile was used).
$FAKE_LARK_DENY lists Base tokens the app cannot see (answers 91403).
"""
import datetime
import re
import json
import os
import sys

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

STATE = os.environ.get("FAKE_LARK_STATE", "fake-lark.json")


def load():
    with open(STATE) as fh:
        return json.load(fh)


def save(s):
    with open(STATE, "w") as fh:
        json.dump(s, fh)


def out(data, ok=True, code=0):
    if ok:
        print(json.dumps({"ok": True, "identity": "bot", "data": data}))
        sys.exit(0)
    print(json.dumps({"ok": False, "identity": "bot", "error": dict(data, code=code)}))
    sys.exit(1)


def flag(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def iso(value, tz):
    # Epoch milliseconds are the instant itself, whatever the Base's zone (lark-cli 1.0.97's lark-base skill:
    # a datetime "也支持 Unix 毫秒时间戳"; step 23 round 3, R13). Text with no zone is read in the Base's zone.
    if isinstance(value, (int, float)) and not isinstance(value, bool) or re.fullmatch(r"\d{12,13}", str(value).strip()):
        z = ZoneInfo(tz) if (ZoneInfo and tz) else datetime.timezone.utc
        return datetime.datetime.fromtimestamp(int(value) / 1000, z).isoformat(timespec="milliseconds")
    v = str(value).strip()
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.datetime.strptime(v, f)
            break
        except ValueError:
            continue
    else:
        out({"type": "api", "message": "invalid datetime: %s" % v}, ok=False, code=1254064)
    dt = dt.replace(tzinfo=ZoneInfo(tz)) if (ZoneInfo and tz) else dt.replace(tzinfo=datetime.timezone.utc)
    return dt.isoformat(timespec="milliseconds")


def store(base, table, values):
    fields = {f["name"]: f for f in table["fields"]}
    clean = {}
    for k, v in values.items():
        f = fields.get(k)
        if f is None:
            out({"type": "api", "message": "field not found: %s" % k}, ok=False, code=800010303)
        if v is None:
            clean[k] = None
            continue
        if f["type"] == "select":
            names = [o["name"] for o in f.get("options") or []]
            if not isinstance(v, list) or any(x not in names for x in v):
                out({"type": "api", "subtype": "unknown", "message": "not_found",
                     "hint": "Provide an existing option value."}, ok=False, code=800030005)
            clean[k] = v
        elif f["type"] == "datetime":
            clean[k] = iso(v, base.get("time_zone"))
        elif f["type"] == "number":
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                out({"type": "api", "message": "number expected for %s" % k}, ok=False, code=1254061)
            clean[k] = v
        elif f["type"] == "checkbox":
            clean[k] = bool(v)
        else:
            clean[k] = str(v)
    return clean


def main(argv):
    if list(argv) == ["--version"]:
        print("lark-cli version 0.0.0 (a stand-in)")
        sys.exit(0)
    args = list(argv)
    with open(os.environ.get("FAKE_LARK_CALLS", os.devnull), "a") as fh:
        fh.write(json.dumps({"args": args[:2], "tat": bool(os.environ.get("LARKSUITE_CLI_TENANT_ACCESS_TOKEN")),
                             "profile": "--profile" in args or bool(os.environ.get("LARKSUITE_CLI_PROFILE")),
                             "as": flag(args, "--as")}) + "\n")
    for g in ("--profile", "--as", "--format"):
        while g in args:
            i = args.index(g)
            del args[i:i + 2]
    s = load()
    token = flag(args, "--base-token") or ""
    if token in (os.environ.get("FAKE_LARK_DENY") or "").split(","):
        out({"type": "api", "message": "Forbidden"}, ok=False, code=91403)
    base = s["bases"].get(token)
    if base is None:
        out({"type": "api", "message": "base not found"}, ok=False, code=91402)
    if args[:2] == ["base", "+base-get"]:
        b = {"name": base["name"]}
        if base.get("time_zone"):
            b["time_zone"] = base["time_zone"]
        out({"base": b})
    if args[:2] == ["base", "+table-list"]:
        out({"tables": [{"id": k, "name": v["name"], "records_count": len(v["records"])}
                        for k, v in base["tables"].items()], "total": len(base["tables"])})
    tid = flag(args, "--table-id")
    table = base["tables"].get(tid)
    if table is None:
        out({"type": "api", "message": "table not found"}, ok=False, code=91402)
    if args[:2] == ["base", "+field-list"]:
        out({"fields": table["fields"], "total": len(table["fields"])})
    if args[:2] == ["base", "+record-list"]:
        names = [f["name"] for f in table["fields"]]
        ids = list(table["records"])
        offset, limit = int(flag(args, "--offset", "0")), int(flag(args, "--limit", "100"))
        page = ids[offset:offset + limit]
        out({"data": [[table["records"][r].get(n) for n in names] for r in page], "fields": names,
             "field_type_list": [f["type"] for f in table["fields"]], "record_id_list": page,
             "has_more": offset + limit < len(ids), "timezone": base.get("time_zone")})
    if args[:2] in (["base", "+record-batch-create"], ["base", "+record-batch-update"]) and os.environ.get("FAKE_LARK_BODIES"):
        with open(os.environ["FAKE_LARK_BODIES"], "a") as fh:  # the raw body as sent, before the fake reads it (R13)
            fh.write(flag(args, "--json").replace("\n", " ") + "\n")
    if args[:2] == ["base", "+record-batch-create"]:
        body = json.loads(flag(args, "--json"))
        rows = body.get("create_records") or []
        if len(rows) > 200:
            out({"type": "api", "message": "max 200 records per call"}, ok=False, code=1254104)
        cleaned = [store(base, table, r) for r in rows]
        ids = []
        for c in cleaned:
            s["seq"] = s.get("seq", 0) + 1
            rid = "rec%06d" % s["seq"]
            table["records"][rid] = {k: v for k, v in c.items() if v is not None}
            ids.append(rid)
        save(s)
        out({"record_id_list": ids, "rev": s["seq"]})
    if args[:2] == ["base", "+record-batch-update"]:
        body = json.loads(flag(args, "--json"))
        upd = body.get("update_records") or {}
        if len(upd) > 200:
            out({"type": "api", "message": "max 200 records per call"}, ok=False, code=1254104)
        cleaned = {rid: store(base, table, v) for rid, v in upd.items()}
        for rid, c in cleaned.items():
            if rid not in table["records"]:
                continue
            for k, v in c.items():
                if v is None:
                    table["records"][rid].pop(k, None)
                else:
                    table["records"][rid][k] = v
        save(s)
        out({"ignored_fields": []})
    out({"type": "fake", "message": "fake lark-cli does not know: %s" % " ".join(args[:2])}, ok=False, code=1)


if __name__ == "__main__":
    main(sys.argv[1:])
