"""An app's own scopes, as Lark itself lists them, held against the app's list.

The app asks Lark with its usual call (its own tenant token, `--as bot`):
`api GET /open-apis/application/v6/scopes`. Lark's docs say this call needs no scope of its own, and
it changes nothing. my-second-brain's backup reads the same answer the same way.

`lark-cli auth scopes` is not used: it is refused when the app's credentials are passed in from
outside (the way every machine here runs), and it only ever answered user scopes, so it never
compared the app's own tenant scopes.

The answer is read whether lark-cli hands back Lark's data alone ({ok, identity, data: {scopes}}) or
Lark's whole body ({code, msg, data: {scopes}}). Each entry is {scope_name, scope_type, grant_status}:
only `tenant` entries are judged; grant_status 1 is granted, any other is requested and not yet
granted, and the two are counted apart. Entries of any other type are kept and never judged. A
refused, empty or unreadable answer is "not checked: <why>", never a pass.

One reader for every machine that holds its app to its list: the Auditor, the Gate bot and the
Support bot. Pure: no Lark call is made here; the caller passes its run's answer in.
"""

import importlib.util
import os


def _load_lark_api():
    """shared/lark_api.py, the file beside this one (the scope lists and the publish sentence)."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lark_api.py")
    spec = importlib.util.spec_from_file_location("lark_api_for_app_scopes", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lark_api = _load_lark_api()

PATH = "/open-apis/application/v6/scopes"
ARGS = lark_api.api_args("GET", PATH)
HOW = "read from Lark's own list of this app's scopes"


def _code(ans):
    """Lark's refusal code in an answer, or None when it carries none (or 0)."""
    if not isinstance(ans, dict):
        return None
    err = ans.get("error") if isinstance(ans.get("error"), dict) else {}
    data = ans.get("data") if isinstance(ans.get("data"), dict) else {}
    for c in (err.get("code"), ans.get("code"), data.get("code")):
        if c not in (None, "", 0, "0"):
            return c
    return None


def read(answer):
    """(held, None) or (None, why it could not be read). held: {"granted", "pending", "other"}, each sorted."""
    if not isinstance(answer, dict):
        return None, "Lark's answer was not a JSON object"
    if answer.get("ok") is False or _code(answer) is not None:
        code = _code(answer)
        return None, "Lark refused the app's scope list%s" % ((" (Lark code %s)" % code) if code is not None else "")
    body = answer.get("data") if isinstance(answer.get("data"), dict) else None
    if body is None or "scopes" not in body:
        return None, "Lark's answer held no scope list"
    scopes = body["scopes"]
    if not isinstance(scopes, list):
        return None, "Lark's scope list was not a list"
    if not scopes:
        return None, "Lark's scope list came back empty"
    if not all(isinstance(x, dict) and isinstance(x.get("scope_name"), str) and x["scope_name"].strip() for x in scopes):
        return None, "Lark's scope list held an entry without a scope_name"
    held = {"granted": [], "pending": [], "other": []}
    for x in scopes:
        name = x["scope_name"].strip()
        if x.get("scope_type") != "tenant":
            held["other"].append("%s (%s, grant_status %s)" % (name, x.get("scope_type"), x.get("grant_status")))
        elif x.get("grant_status") == 1:
            held["granted"].append(name)
        else:
            held["pending"].append(name)
    if not held["granted"] and not held["pending"]:
        return None, "Lark's scope list held no tenant scope, so it is not this app's own"
    return {k: sorted(set(v)) for k, v in held.items()}, None


def compare(kind, schema, held):
    """{"extra": [...], "extra_pending": [...], "missing": [...], "missing_pending": [...]} on the tenant side.
    Lark's own scopes are tolerated; a minimum_only kind names no extra."""
    want = lark_api.kind_scopes(schema, kind)["tenant"]
    _, tolerated, minimum_only = lark_api._rule(schema)
    granted, pending = held["granted"], held["pending"]

    def beyond(names):
        return [] if kind in minimum_only else [x for x in names if x not in want and x not in tolerated]
    missing = [x for x in want if x not in granted]
    return {"extra": beyond(granted), "extra_pending": beyond(pending),
            "missing": [x for x in missing if x not in pending], "missing_pending": [x for x in missing if x in pending]}


def verdict(kind, schema, held=None, why=None):
    """("ok" | "fail" | "unread", lines) for a machine's own check. held: read()'s answer; why: why there
    is none. "unread" prints and is never a pass; on "fail" the last line is the Next."""
    if held is None:
        return "unread", ["App permissions: not checked: %s. Nothing was judged. The owner holds the app to its list with the "
                          "console's Export: python3 lark_api.py scopes --check <export.json> --for %s"
                          % (why or "Lark's list of this app's scopes was not read", kind)]
    r = compare(kind, schema, held)
    lines = []
    for x in r["extra"]:
        lines.append("EXTRA: %s (tenant side, granted, not on the %s list: remove it)" % (x, kind))
    for x in r["extra_pending"]:
        lines.append("EXTRA: %s (tenant side, requested and not granted yet, not on the %s list: remove it)" % (x, kind))
    for x in r["missing"]:
        lines.append("MISSING: %s (tenant side, on the %s list: add it)" % (x, kind))
    for x in r["missing_pending"]:
        lines.append("MISSING: %s (tenant side, on the %s list: requested, not granted yet)" % (x, kind))
    if not lines:
        return "ok", ["App permissions: exactly the %s list on the tenant side, nothing else (%s; %d granted; user scopes "
                      "are not compared here)" % (kind, HOW, len(held["granted"]))]
    n_extra = len(r["extra"]) + len(r["extra_pending"])
    n_missing = len(r["missing"]) + len(r["missing_pending"])
    lines.append("FAILED: the app's tenant scopes are not the %s list (%d extra, %d missing; %s)." % (kind, n_extra, n_missing, HOW))
    lines.append("Next: in the developer console, the app > Permissions & Scopes: remove every EXTRA scope and add every MISSING one. "
                 "%s Then run check again." % lark_api.publish_rule(schema))
    return "fail", lines


def check(kind, schema, ask, refused):
    """(verdict, lines, granted tenant scopes or None). ask() -> the run's answer to ARGS; refused: the
    exception type(s) the run raises on a refusal, whose words (str) become the reason."""
    try:
        answer = ask()
    except refused as exc:
        why = "Lark did not answer the app's scope list: %s" % str(exc).replace("FAILED: ", "", 1).rstrip(".")
        v, lines = verdict(kind, schema, None, why)
        return v, lines, None
    held, why = read(answer)
    v, lines = verdict(kind, schema, held, why)
    return v, lines, (held or {}).get("granted")
