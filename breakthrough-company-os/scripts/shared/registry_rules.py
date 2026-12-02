"""registry_rules.py: the company registry, read by a machine's install verbs.

The same reader as shared/registry.mjs (the daemons' side), in Python for the install verbs
(`check`, `configure`, `status`) of the Gate bot, the Support bot and the Auditor. The rules come
from registry-schema.json (line_grammar, registries, registry_info), never from this file, and
both readers are run over one set of cases (dev/fixtures/shared/registry-cases.json), so the two
cannot drift. Nothing here writes, and nothing here reads a key.

Pure (no Lark):
    text_of(v), first(v)                      a cell as text; the first of a multi-value cell
    role_name(v)                              a Role cell as its name today: an old Founder reads as Chief, HOD as Lead
    registry_from_state(state)                the Chief's registry state file -> the ids
    check_info(info_rows, schema, data_hub)   Registry Info against this code: None or a problem
    own_row(machine_rows, name, kind)         (row, None) or (None, problem)
    parse_actions(text, kind, schema, tables) {"grants": [...], "bad": [...]}; tables: registered names
    menu_of(grants)                           a Gate bot's menu: which of the seven items are on
    staff_member(staff_rows, union_id)        the Active Staff Roster row of that Union ID, or None
    super_admins(staff_rows)                  the Active rows with Super Admin ticked
    plan_of(info_rows, schema)                the company's Lark plan from Registry Info: starter, pro, enterprise or unknown
    free_plan(schema), waits_for_pro(plan, schema)  which Gate lines wait for Pro, and whether this plan makes them wait
With Lark (run(args) -> lark-cli's data dict, as the caller's own app):
    read_table(run, base, table_id)           [{"id", "fields"}]
    read_registry(run, reg, schema, name, kind, data_hub=None, staff=False)

A row is {"id": ..., "fields": {...}}; a problem is {"code", "exit", "why", "next"} with exit 2
for configuration and 4 for schema versions apart.
"""
import re


def text_of(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "".join(text_of(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def first(v):
    return v[0] if isinstance(v, list) and v else v


# The Role options were renamed (Founder to Chief, HOD to Lead). A Base made before still holds the
# old values, so every reader goes through role_name; every writer writes the new name only.
ROLE_RENAMED = {"Founder": "Chief", "HOD": "Lead"}


def role_name(v):
    """A Role cell (or a plain value) as the name it has now: Founder reads as Chief, HOD as Lead."""
    r = text_of(first(v)).strip()
    return ROLE_RENAMED.get(r, r)


def _norm(s):
    return " ".join(str(s or "").split()).casefold()


def _fields(r):
    return r.get("fields", r) if isinstance(r, dict) else {}


def _user_ids(v):
    vals = v if isinstance(v, list) else [v]
    return [x.get("id") or x.get("open_id") for x in vals if isinstance(x, dict) and (x.get("id") or x.get("open_id"))]


def _ticked(v):
    return v is True or str(text_of(first(v))).lower() in ("true", "1", "yes")


def registry_from_state(st):
    st = st or {}
    return {
        "base": (st.get("registry_base") or {}).get("token"),
        "tables": dict(st.get("tables") or {}),
        "data_hub": (st.get("data_hub_base") or {}).get("token"),
        "operations": {"base": (st.get("operations_base") or {}).get("token"),
                       "requests": (st.get("operations_tables") or {}).get("requests"),
                       "health": (st.get("operations_tables") or {}).get("health")},
    }


def check_info(info_rows, schema, data_hub=None, who="this machine"):
    if len(info_rows) != 1:
        return {"code": "info-rows", "exit": 2,
                "why": "Registry Info should hold exactly one row and holds %d" % len(info_rows),
                "next": "the Chief runs registry.py check from their Session"}
    row = _fields(info_rows[0])
    raw = text_of(row.get("Schema version")).strip()
    try:
        theirs = int(float(raw)) if raw else None
    except ValueError:
        theirs = None
    mine = schema["schema_version"]
    if theirs != mine:
        older = theirs is None or theirs < mine
        return {"code": "schema-older" if older else "schema-newer", "exit": 4, "theirs": theirs, "mine": mine,
                "why": "the registry is at schema %s, %s's code expects %s" % (theirs if theirs is not None else "none", who, mine),
                "next": ("update the registry: the Chief runs the newer my-second-brain's registry script from their Session"
                         if older else "update this side: update breakthrough-company-os on this computer (npx skills update -g), "
                                       "then say \"apply the new version to my machines\" (把新版套到我的机器上) to a "
                                       "Session; on the company computer, ./maint apply-update")}
    if data_hub and text_of(row.get("Data Hub base")).strip() != data_hub:
        return {"code": "hub", "exit": 2,
                "why": "the registry describes Data Hub %s, %s is set up for %s" % (text_of(row.get("Data Hub base")), who, data_hub),
                "next": "configure again with this company's registry state file"}
    return None


# The company's Lark plan, as shared/registry.mjs reads it (one case list).
PLANS = ("starter", "pro", "enterprise")


def plan_field(schema):
    for f in (schema.get("registry_info") or {}).get("fields") or []:
        if isinstance(f, dict) and (f.get("key") == "lark_plan" or re.search(r"\bplan\b", str(f.get("name") or ""), re.I)):
            return f["name"]
    return "Lark plan"


def plan_of(info_rows, schema):
    if not info_rows:
        return "unknown"
    v = text_of(first(_fields(info_rows[0]).get(plan_field(schema)))).strip().lower()
    if v == "free":
        return "starter"
    return v if v in PLANS else "unknown"


def free_plan(schema):
    g = (schema.get("line_grammar") or {}).get("gate_free_plan") or {}
    return {"plans": g.get("plans") or ["starter", "unknown"], "waits": g.get("waits") or ["creates", "reads", "changes", "shows"],
            "offers": g.get("offers") or ["answers", "suggests", "reports"], "why": g.get("why") or ""}


def waits_for_pro(plan, schema):
    return (plan or "unknown") in free_plan(schema)["plans"]


def own_row(machine_rows, name, kind):
    rows = [r for r in machine_rows if _norm(text_of(_fields(r).get("Name"))) == _norm(name)]
    if len(rows) != 1:
        return None, {"code": "count", "exit": 2, "why": "the Machine Registry has %d rows named '%s'" % (len(rows), name),
                      "next": "the Chief registers it once: registry.py register-machine --kind \"%s\"" % kind}
    row = rows[0]
    f = _fields(row)
    removed = text_of(f.get("Removed on")).strip()
    if removed:
        return None, {"code": "removed", "exit": 2, "why": "'%s' was removed on %s; a removed machine does not run" % (name, removed[:10]),
                      "next": "take it off this computer; it stays removed"}
    got = text_of(first(f.get("Kind"))).strip()
    if got != kind:
        return None, {"code": "kind", "exit": 2,
                      "why": "'%s' is registered as a %s, not a %s" % (name, got or "row with no Kind", kind),
                      "next": "the Chief corrects the Machine Registry row"}
    return row, None


def _takes(schema):
    out = {m["verb"]: m["takes"] for m in schema["line_grammar"].get("gate_menu", [])}
    out.setdefault("creates", "table")
    out.setdefault("changes", "table_field")
    return out


def _squash(s):
    return " ".join(s.split())


def _paired(s):
    depth = 0
    for ch in s:
        depth += 1 if ch == "(" else -1 if ch == ")" else 0
        if depth < 0:
            return False
    return depth == 0


def split_table_field(rest, tables=()):
    """The bracket rule: '<Table> (<Field>)' -> (table, field or None), or None when it
    does not read. The table is the longest registered table name the text starts with (spaces
    squashed, case folded, the name ending at the end, a space or a '('); the field is everything
    between the next '(' and the final ')', its own brackets paired. Text no registered name starts:
    the field is the bracket group that closes it, matched from the end (my-second-brain's
    _split_field). registry-schema.json line_grammar.bracket_rule.cases is the case list both repos run."""
    s = _squash(rest or "")
    if not s:
        return None
    low = s.casefold()
    best = None
    for name in tables or ():
        n = _squash(name)
        if n and low.startswith(n.casefold()) and (len(s) == len(n) or s[len(n)] in " (") and (best is None or len(n) > len(best)):
            best = n
    if best is not None:
        table, after = s[:len(best)], s[len(best):].strip()
        if not after:
            return table, None
        if not (after.startswith("(") and after.endswith(")")):
            return None
        field = after[1:-1].strip()
        return (table, field) if field and _paired(field) else None
    if not s.endswith(")"):
        return (s, None) if "(" not in s else None
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        depth += 1 if s[i] == ")" else -1 if s[i] == "(" else 0
        if depth == 0:
            table, field = s[:i].strip(), s[i + 1:-1].strip()
            return (table, field) if table and field else None
    return None


def parse_actions(text, kind, schema, tables=()):
    """tables: the registered table names (the Table Registry's Table column), for the bracket rule."""
    allowed = schema["line_grammar"].get("verbs_by_kind", {}).get(kind)
    takes = _takes(schema)
    grants, bad = [], []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(\S+)(?:\s+(.*))?$", line)
        verb, rest = m.group(1), (m.group(2) or "").strip()
        if allowed is None:
            bad.append({"line": line, "why": "'%s' is not a machine kind of the registry" % kind})
            continue
        if not allowed:
            bad.append({"line": line, "why": "a %s has no Actions" % kind})
            continue
        if verb not in allowed:
            bad.append({"line": line, "why": "'%s' is not a verb a %s may use (%s)" % (verb, kind, ", ".join(allowed))})
            continue
        t = takes.get(verb)
        if t == "nothing":
            if rest:
                bad.append({"line": line, "why": "'%s' takes nothing after it" % verb})
                continue
            grants.append({"verb": verb, "line": line})
        elif t == "table":
            if not rest or re.search(r"[()]", rest):
                bad.append({"line": line, "why": "'%s' takes one table name and nothing in brackets" % verb})
                continue
            grants.append({"verb": verb, "table": _squash(rest), "line": line})
        elif t == "table_field":
            tf = split_table_field(rest, tables)
            if not tf:
                bad.append({"line": line, "why": "'%s' takes a table and at most one field in brackets" % verb})
                continue
            g = {"verb": verb, "table": tf[0], "line": line}
            if tf[1] is not None:
                g["field"] = tf[1]
            grants.append(g)
        elif t == "table_view":
            b = re.match(r"^(.+?)\s*\(([^()]+)\)$", rest)
            if not b or re.search(r"[()]", b.group(1)) or not b.group(2).strip():
                bad.append({"line": line, "why": "'%s' takes a table and the name of one of its views in brackets" % verb})
                continue
            grants.append({"verb": verb, "table": _squash(b.group(1)), "view": b.group(2).strip(), "line": line})
        else:
            bad.append({"line": line, "why": "the schema does not say what '%s' takes" % verb})
    return {"grants": grants, "bad": bad}


def menu_of(grants):
    on = lambda v: any(g["verb"] == v for g in grants)  # noqa: E731
    return {
        "answers": on("answers"),
        "creates": [g["table"] for g in grants if g["verb"] == "creates"],
        "reads": [g["table"] for g in grants if g["verb"] == "reads"],
        "changes": [{"table": g["table"], "field": g.get("field")} for g in grants if g["verb"] == "changes"],
        "suggests": on("suggests"),
        "reports": on("reports"),
        "shows": [{"table": g["table"], "view": g["view"]} for g in grants if g["verb"] == "shows"],
    }


def staff_member(staff_rows, union_id):
    if not union_id:
        return None
    hit = [r for r in staff_rows if text_of(_fields(r).get("Union ID")).strip() == union_id
           and text_of(first(_fields(r).get("Status"))).strip() == "Active"]
    return hit[0] if len(hit) == 1 else None


def super_admins(staff_rows):
    return [r for r in staff_rows if _ticked(_fields(r).get("Super Admin"))
            and text_of(first(_fields(r).get("Status"))).strip() == "Active"]


def person_of(row):
    ids = _user_ids(_fields(row or {}).get("Person"))
    return ids[0] if ids else None


def read_table(run, base, table_id):
    out, offset = [], 0
    while True:
        d = run(["base", "+record-list", "--base-token", base, "--table-id", table_id,
                 "--limit", "200", "--offset", str(offset), "--format", "json"])
        d = d.get("data", d) if isinstance(d, dict) and isinstance(d.get("data"), dict) else d
        names, matrix, ids = d.get("fields") or [], d.get("data") or [], d.get("record_id_list") or []
        page = [{"id": rid, "fields": dict(zip(names, raw))} for rid, raw in zip(ids, matrix)]
        out.extend(page)
        if not d.get("has_more") or not page:
            return out
        offset += len(page)


def table_names(rows):
    return [n for n in (text_of(_fields(r).get("Table")).strip() for r in rows or []) if n]


def read_registry(run, reg, schema, name, kind, data_hub=None, staff=False):
    info = read_table(run, reg["base"], reg["tables"]["info"])
    p = check_info(info, schema, data_hub, who="'%s'" % name)
    if p:
        return dict(ok=False, **p)
    machines = read_table(run, reg["base"], reg["tables"]["machine"])
    me, p = own_row(machines, name, kind)
    if p:
        return dict(ok=False, **p)
    tables = read_table(run, reg["base"], reg["tables"]["table"]) if reg["tables"].get("table") else []
    actions = parse_actions(text_of(_fields(me).get("Actions")), kind, schema, table_names(tables))
    roster = None
    if staff:
        if not reg["tables"].get("staff"):
            return {"ok": False, "code": "no-staff", "exit": 2, "why": "the registry has no Staff Roster yet",
                    "next": "the Chief runs registry.py add-registry staff from their Session"}
        roster = read_table(run, reg["base"], reg["tables"]["staff"])
    return {"ok": True, "me": me, "actions": actions, "menu": menu_of(actions["grants"]) if kind == "Gate bot" else None,
            "tables": tables, "staff": roster, "plan": plan_of(info, schema)}
