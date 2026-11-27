#!/usr/bin/env python3
"""Stand-in for lark-cli, for dev/maintenance-accept.py only: the Super Admin's own user login
reading Requests and Machine Health and closing a Requests row.

State, $FAKE_LARK_STATE:
  {"profiles": {"<profile or default>": {"open_id": "ou_...", "logged_in": true}},
   "deny": ["<table id>", ...],          a table this login may not read (Lark's 91403)
   "deny_write": ["<table id>", ...],    a table this login may read but not change
   "bases": {"<base>": {"tables": {"<tbl>": {"records": {"<rec>": {<field>: <value>}}}}}}}
Every call is appended to $FAKE_LARK_CALLS: {"argv", "as", "profile"}. A call without `--as user`
is refused: the maintenance folder never acts as an app.
"""
import json
import os
import sys

argv = sys.argv[1:]


def flag(name, default=None):
    vals = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == name]
    return vals[-1] if vals else default


def out(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.exit(code)


def main():
    path = os.environ["FAKE_LARK_STATE"]
    with open(path) as fh:
        st = json.load(fh)
    who, prof = flag("--as"), flag("--profile") or "default"
    if os.environ.get("FAKE_LARK_CALLS"):
        with open(os.environ["FAKE_LARK_CALLS"], "a") as fh:
            fh.write(json.dumps({"argv": argv, "as": who, "profile": prof}, ensure_ascii=False) + "\n")
    if who != "user":
        out({"ok": False, "error": {"message": "this stand-in answers user logins only"}}, 1)
    p = st.get("profiles", {}).get(prof)
    if not p or not p.get("logged_in"):
        sys.stderr.write("need_user_authorization: not logged in, run lark-cli auth login\n")
        sys.exit(1)
    if argv[:2] == ["auth", "status"]:
        out({"identities": {"user": {"openId": p["open_id"], "name": "Super Admin"}}})
    if argv[0] != "base":
        out({"ok": False, "error": {"message": "unknown command"}}, 1)
    base, tbl = flag("--base-token"), flag("--table-id")
    t = st.get("bases", {}).get(base, {}).get("tables", {}).get(tbl)
    if t is None:
        out({"ok": False, "code": 1254004, "msg": "table not found"}, 1)
    if tbl in st.get("deny", []):
        out({"ok": False, "code": 91403, "msg": "Forbidden: no permission"}, 1)
    recs = t.setdefault("records", {})
    verb = argv[1]
    if verb == "+record-list":
        rows = list(recs.items())
        fj = flag("--filter-json")
        if fj:
            for f, op, v in json.loads(fj)["conditions"]:
                rows = [(k, r) for k, r in rows if str(r.get(f, "")) == v]
        off, lim = int(flag("--offset", "0")), int(flag("--limit", "200"))
        page = rows[off:off + lim]
        out({"ok": True, "data": {"items": [{"record_id": k, "fields": r} for k, r in page], "has_more": off + lim < len(rows)}})
    if verb == "+record-get":
        rid = flag("--record-id")
        if rid not in recs:
            out({"ok": True, "data": {"records": []}})
        out({"ok": True, "data": {"records": [{"record_id": rid, "fields": recs[rid]}]}})
    if verb == "+record-batch-update":
        if tbl in st.get("deny_write", []):
            out({"ok": False, "code": 91403, "msg": "Forbidden: no permission to edit"}, 1)
        for rid, cells in json.loads(flag("--json"))["update_records"].items():
            if rid not in recs:
                out({"ok": False, "code": 1254043, "msg": "record not found"}, 1)
            for k, v in cells.items():
                # Lark gives a select back as its option name, a user cell as a list of users.
                recs[rid][k] = v[0] if isinstance(v, list) and v and isinstance(v[0], str) else v
        with open(path, "w") as fh:
            json.dump(st, fh, ensure_ascii=False)
        out({"ok": True, "data": {"records": [{"record_id": rid} for rid in json.loads(flag("--json"))["update_records"]]}})
    out({"ok": False, "error": {"message": "unknown base verb %s" % verb}}, 1)


if __name__ == "__main__":
    main()
