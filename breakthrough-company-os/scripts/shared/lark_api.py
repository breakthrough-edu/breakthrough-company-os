"""lark-cli's api calls and replies, one place for every Python script.

    api_args(method, path, params=None, data=None)  ["api", METHOD, path, "--params", json, ...]
    reply_data(obj)                                  the body's data, from {ok, data} or a bare body
    list_of(obj, *keys)                              the first list under those keys of the data
    refusal(obj_or_err, exit_code, what, ...)        (kind, FAILED line, Next line) for a failed call

lark-cli 1.0.97 refuses an api path that carries a query string ("path must not contain a query
string or fragment", exit 2) and takes query parameters only as `--params '<json>'`. api_args builds
every call and raises ValueError on a path with '?' or '#', so a call that would be refused never
leaves this computer. dev/shared-accept.py fails if any api path in scripts/ carries '?'.

lark-cli 1.0.97 answers `{ok, identity, data}`; older answers, and the fakes, may be the bare body.
reply_data accepts both. A reader that needs a field the reply does not carry says so plainly.

Whole login lines: a re-login that grants anything new REPLACES the login's grants
(seen live: 224 scopes, then 220 after a --scope of the missing ones). So a login remedy never asks for the
missing scopes alone: login_line prints the login's whole line, --recommend when that login rides on it,
plus its full list from registry-schema.json, plus anything else found missing.

A refusal is classified before its Next line is chosen. A missing scope is named, with where it is
turned on; an invalid parameter is a configuration fault with its fix; only a timeout, a 5xx or a rate
limit is "run again once Lark answers". Lark's own message is kept in every FAILED line.
"""
import json
import re

SCOPE_RE = re.compile(r"\b(?:im|base|bitable|wiki|drive|docs|docx|sheets|contact|cardkit|auth|space|offline_access)"
                      r"(?::[A-Za-z0-9_.]+)+\b")
SCOPE_CODES = {99991672, 99991679}
DENIED_CODES = {131006, 1063002, 91403, 230027, 232011, 1770032, 1254302, 1254304}
INVALID_CODES = {1063001, 99992402, 1254001, 9499}
ENVELOPE_KEYS = {"ok", "identity", "code", "msg", "data", "_notice"}
LAG_CODES = {99991400, 1254290, 1255040, 800004135, 429}


def api_args(method, path, params=None, data=None):
    if "?" in path or "#" in path:
        raise ValueError("an api path carries no query string or fragment (lark-cli 1.0.97): %s" % path)
    out = ["api", method.upper(), path]
    if params:
        out += ["--params", json.dumps(params, ensure_ascii=False, separators=(",", ":"))]
    if data is not None:
        out += ["--data", data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"))]
    return out


def reply_data(obj):
    if isinstance(obj, dict) and ("ok" in obj or "identity" in obj) and "data" in obj:
        return obj["data"] if obj["data"] is not None else {}
    if isinstance(obj, dict) and isinstance(obj.get("data"), (dict, list)) and "code" in obj:
        return obj["data"]
    # {data: {...}} with nothing but envelope keys beside it is a wrapper too. A bare Base body also
    # carries "data" (its row matrix, a list), beside fields and record_id_list, so it stays whole.
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict) and set(obj) <= ENVELOPE_KEYS:
        return obj["data"]
    return obj if obj is not None else {}


def list_of(obj, *keys):
    d = reply_data(obj)
    if isinstance(d, list):
        return d
    for k in keys or ("items",):
        if isinstance(d, dict) and isinstance(d.get(k), list):
            return d[k]
    return []


def error_of(obj):
    """lark-cli's error envelope, as {code, type, subtype, message, hint}, or {}."""
    e = (obj or {}).get("error") if isinstance(obj, dict) else None
    if not isinstance(e, dict):
        return {}
    return {k: e.get(k) for k in ("code", "type", "subtype", "message", "hint") if e.get(k) not in (None, "")}


def said(e, exit_code=None):
    """Lark's own words for the FAILED line: its message (and hint), its code."""
    bits = []
    if e.get("message"):
        bits.append(str(e["message"]).strip().rstrip("."))
    if e.get("hint"):
        bits.append("hint: %s" % str(e["hint"]).strip().rstrip("."))
    code = e.get("code") or e.get("subtype") or e.get("type")
    if code:
        bits.append(str(code))
    elif exit_code is not None:
        bits.append("exit %s" % exit_code)
    return "; ".join(bits) or "no answer"


def kind_of(e, timed_out=False):
    text = " ".join(str(e.get(k) or "") for k in ("message", "hint", "subtype", "type")).lower()
    code = e.get("code")
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    if timed_out:
        return "lag"
    if code in SCOPE_CODES or "missing_scope" in text or "missing scope" in text or "scope" in text and "lack" in text \
            or re.search(r"\bmissing\b.*\b[a-z]+:[a-z_.]+", text):
        return "scope"
    if code in LAG_CODES or (code is not None and 500 <= code < 600) or re.search(r"rate.?limit|too many requests|timeout|timed out|"
                                                                                r"internal server error|service unavailable|bad gateway", text):
        return "lag"
    if code in INVALID_CODES or e.get("type") == "validation" or "invalid parameter" in text or "invalid_argument" in text:
        return "invalid"
    if code in DENIED_CODES or str(e.get("type") or "").startswith("permission") or re.search(r"permission denied|no permission|forbidden", text):
        return "denied"
    if e.get("type") in ("config", "authentication") or "token" in text and ("invalid" in text or "expired" in text):
        return "login"
    return "other"


def scopes_in(e):
    return sorted(set(SCOPE_RE.findall(" ".join(str(e.get(k) or "") for k in ("message", "hint")))))


# [whole login lines] The lists are data in registry-schema.json `logins` (my-second-brain owns
# it; dev/sync-registry-schema.py copies it here): logins[login] = {"recommend": bool, "scope_from": "<dotted key>" or "scope": [...],
# "also": [...]}, and logins.line is the line's shape. The whole list is the login's list, then also, then
# any other scope found missing, each once and in that order. Both repos run logins.cases. Until a synced
# schema carries `logins`, the lists it already has stand in (founder_login; the Gate bot's person list;
# the Remote Port's read-back on top of the Chief's line; the Watcher's five).
LOGINS_KEY = "logins"
LOGINS = ("founder", "joiner", "gate_person", "remote_port", "watcher_confirmer")
LOGIN_LINE = 'lark-cli auth login --profile <p>[ --recommend] --scope "<scopes>" --no-wait --json'
_STAND_IN = {
    "founder": {"recommend": True, "scope_from": "founder_login.scope",  # the Chief's one login carries the Remote Port's reads
                "also": ["im:message.p2p_msg:get_as_user", "im:message.group_msg:get_as_user", "im:message.reactions:read",
                         "im:message:readonly"]},
    "joiner": {"recommend": True, "scope_from": "founder_login.scope"},
    "remote_port": {"recommend": True, "scope_from": "founder_login.scope",
                    "also": ["im:message.p2p_msg:get_as_user", "im:message.group_msg:get_as_user", "im:message.reactions:read",
                             "im:message:readonly"]},
    "gate_person": {"recommend": False, "scope_from": "gate_bot_scopes.person"},
    "watcher_confirmer": {"recommend": False, "scope": ["base:app:read", "base:table:read", "base:field:read", "base:record:read",
                                                        "base:record:create"]},
}


def _dotted(schema, key):
    val = schema
    for k in str(key).split("."):
        if not isinstance(val, dict) or k not in val:
            return None
        val = val[k]
    return val


def login_scopes(schema, login, missing=()):
    """(the login's whole scope list, whether it rides on --recommend), or (None, None) when the schema names
    no list for it."""
    schema = schema or {}
    e = (schema.get(LOGINS_KEY) or {}).get(login)
    if not isinstance(e, dict):
        e = _STAND_IN.get(login)
    if not e:
        return None, None
    base = e["scope"] if isinstance(e.get("scope"), list) else _dotted(schema, e.get("scope_from") or "")
    if not isinstance(base, list) or not base:
        return None, None
    out = []
    borrowed = []
    for key in e.get("also_from") or []:  # another login's list joins this one (the Chief's carries the Remote Port's reads)
        got = _dotted(schema, key)
        if isinstance(got, list):
            borrowed += got
    for name in list(base) + list(e.get("also") or []) + borrowed + list(missing or []):
        name = str(name or "").strip()
        if name and name not in out:
            out.append(name)
    return out, bool(e.get("recommend"))


def login_line(schema, login, profile, missing=()):
    """The whole line that logs `profile` in as `login` (logins.line): --recommend when that login rides on
    it, its whole list, then every other scope in `missing`. Never the missing ones alone."""
    sc, rec = login_scopes(schema, login, missing)
    if sc is None:
        raise LookupError("registry-schema.json names no scope list for the %s login" % login)
    shape = ((schema or {}).get(LOGINS_KEY) or {}).get("line") or LOGIN_LINE
    return (shape.replace("<p>", profile or "<profile>").replace("[ --recommend]", " --recommend" if rec else "")
            .replace("<scopes>", " ".join(sc)))


def relogin_next(schema, login, profile, missing=()):
    """A login remedy's Next: the whole line, why it is whole, how the sign-in completes, and the read-back."""
    p = profile or "<profile>"
    try:
        line = login_line(schema, login, profile, missing)
    except LookupError:
        line = "lark-cli auth login --profile %s --recommend --scope \"<that login's whole list, from its file>%s\" --no-wait --json" % (
            p, (" " + " ".join(missing)) if missing else "")
    return ("log that login in again with its whole line (a login that is granted anything new keeps only what that line asks "
            "for, so it never asks for the missing ones alone): %s; open the link it prints and agree, finish with lark-cli auth "
            "login --profile %s --device-code <the device_code it printed>, then read it back with lark-cli auth status --profile %s."
            % (line, p, p))


# [the app's own list] Lark's refusal names every scope that would do, the
# broadest ones too (wiki:wiki reads and writes every wiki the app sees). When one of them is on the app's
# shipped list, the Next names that one alone.
def app_list(schema, kind):
    rule = (schema or {}).get(SCOPE_KEYS.get(kind, "")) or {}
    return [str(x) for x in rule.get("app") or []]


def scope_to_turn_on(named, shipped):
    on = [x for x in named if x in (shipped or [])]
    return on if on else named


def refusal(obj, exit_code, what, identity="app", timed_out=False, on_invalid=None, on_denied=None, on_login=None,
            schema=None, login=None, app_kind=None):
    """(kind, line, next) for a refused lark-cli call. obj: lark-cli's parsed answer (or None).
    what: the call in words ("api GET /open-apis/wiki/v2/spaces"). identity: "app" or a profile name.
    schema with login (a profile's refusal): the whole re-login line; with app_kind (the app's): the scope
    on that app's shipped list."""
    e = error_of(obj)
    kind = kind_of(e, timed_out)
    words = said(e, exit_code)
    if kind == "scope":
        sc = scopes_in(e)
        line = "FAILED: lark-cli refused %s: a permission is missing (%s)." % (what, words)
        if identity == "app":
            on = scope_to_turn_on(sc, app_list(schema, app_kind)) if app_kind else sc
            nxt = ("the Chief turns on %s for the app in the developer console (Permissions & Scopes). %s "
                   "Then run this again." % (" or ".join(on) if on else "the permission Lark names above", publish_rule(schema)))
        else:
            nxt = relogin_next(schema, login or "founder", identity, sc)
        return kind, line, nxt
    if kind == "lag":
        return kind, "FAILED: lark-cli did not get an answer for %s (%s)." % (what, words), \
            "run this again once Lark answers: it is safe to repeat."
    if kind == "invalid":
        return kind, "FAILED: Lark refused %s as an invalid request (%s)." % (what, words), \
            on_invalid or "this is a configuration fault, not Lark being slow: fix what Lark's message names, then run again."
    if kind == "denied":
        return kind, "FAILED: Lark refused %s: no access to that object (%s)." % (what, words), \
            on_denied or "the Chief shares the object with the %s, then run again." % ("app" if identity == "app" else "person")
    if kind == "login":
        return kind, "FAILED: lark-cli could not act as the %s for %s (%s)." % ("app" if identity == "app" else "login", what, words), \
            on_login or ("check the App ID, that the app's latest version is published, and the App Secret in the key store."
                         if identity == "app" else "lark-cli auth status --profile %s, then log in again if it says so." % identity)
    return kind, "FAILED: lark-cli refused %s (%s)." % (what, words), \
        "read Lark's message above; it names what to change. Run this again once that is fixed."


# [the console's batch import] Every app the files ask for has an exact list, kept as data in
# registry-schema.json (my-second-brain owns it; scripts/pipe/registry-schema.json here is its copy).
#   python3 lark_api.py scopes gate|support|auditor|heartbeat|backup   prints what the developer console's
#   Permissions & Scopes > Batch import takes: {"scopes": {"tenant": [...], "user": [...]}}
SCOPE_KEYS = {"gate": "gate_bot_scopes", "support": "support_bot_scopes", "auditor": "auditor_scopes"}


def batch_import(kind, schema):
    # The kinds are the schema's own scope_check.lists (my-second-brain adds a kind
    # there, such as heartbeat and backup), with SCOPE_KEYS only for an unsynced schema.
    lists, _, _ = _rule(schema)
    key = lists.get(kind) if kind not in ("hod", "founder") else None
    if not key:
        raise ValueError("no app kind '%s' (%s)" % (kind, ", ".join(sorted(k for k in lists if k not in ("hod", "founder")))))
    rule = schema.get(key)
    if not isinstance(rule, dict) or not rule.get("app"):
        raise LookupError("registry-schema.json has no %s list yet" % key)
    return {"scopes": {"tenant": list(rule["app"]), "user": list(rule.get("person") or [])}}


# [the app held to its list] The console's Batch import only adds, so an app
# that already held other scopes keeps them. After the import the owner opens the app's Export, removes
# every scope not on the list, publishes a version if the console shows one, and pastes the Export back here:
#   python3 lark_api.py scopes --check <export.json> --for gate|support|auditor
# It names each extra and each missing scope. The person list (the Gate bot's user scopes) is held the same
# way; Lark's own two (auth:user.id:read, offline_access) are tolerated there. The export is the console's
# {"scopes": {"tenant": [...], "user": [...]}} (a bare {tenant, user} is read the same way). The case list
# both repos run is registry-schema.json scope_check.cases. A machine's own check reads the app's scopes
# from Lark itself instead (app_scopes.py: GET /open-apis/application/v6/scopes as the app).
LARK_OWN = ("auth:user.id:read", "offline_access")
# The publish sentence, the Export step and the filtered share are
# my-second-brain's words, read from registry-schema.json scope_check (publish_rule, export_rule,
# filtered_below). What follows stands in only while the synced schema lacks them; it says the same things.
_PUBLISH_FALLBACK = ("If the console then shows a version to publish, publish it (an admin approves it where the tenant asks); "
                     "if the change already shows as on, there is nothing to publish or wait for.")
_EXPORT_FALLBACK = "Before Export, clear the scope search box: the console's Export copies only the scopes the search box shows."
_FILTERED_FALLBACK = 0.5


def _sc(schema):
    return (schema or {}).get("scope_check") or {}


def publish_rule(schema=None):
    """The one publish sentence true on both kinds of tenant (scope_check.publish_rule)."""
    return str(_sc(schema).get("publish_rule") or _PUBLISH_FALLBACK).strip()


def export_rule(schema=None):
    """The Export step with the search box cleared first (scope_check.export_rule)."""
    return str(_sc(schema).get("export_rule") or _EXPORT_FALLBACK).strip()


def filtered_below(schema=None):
    """The share of a list below which an Export with nothing extra looks filtered (scope_check.filtered_below)."""
    try:
        v = float(_sc(schema).get("filtered_below"))
        return v if 0 < v < 1 else _FILTERED_FALLBACK
    except (TypeError, ValueError):
        return _FILTERED_FALLBACK


def mid(sentence):
    """A rule sentence placed mid-sentence: first letter lower, no closing period."""
    t = sentence.strip().rstrip(".")
    return t[:1].lower() + t[1:]


SIDES = ("tenant", "user")


def _rule(schema):
    """registry-schema.json scope_check (my-second-brain owns it), or what the unsynced schema stands in with."""
    r = (schema or {}).get("scope_check") or {}
    lists = dict(SCOPE_KEYS, **(r.get("lists") or {}))
    return lists, list(r.get("tolerated") or LARK_OWN), list(r.get("minimum_only") or [])


def kind_scopes(schema, kind):
    """{"tenant": [...], "user": [...]}: what the console's Batch import gives `kind`'s app."""
    lists, _, _ = _rule(schema)
    block = (schema or {}).get(lists.get(kind, "")) if kind in lists else None
    if not isinstance(block, dict):
        raise LookupError("registry-schema.json has no list for %s" % kind)
    if kind == "founder":
        return {"tenant": [], "user": [str(x) for x in block.get("scope") or []]}
    return {"tenant": [str(x) for x in block.get("app", block.get("tenant")) or []],
            "user": [str(x) for x in block.get("person", block.get("user")) or []]}


def held_scopes(export):
    """{"tenant": [...] or None, "user": [...] or None} from a console Export ({"scopes": {"tenant", "user"}}),
    a bare {tenant, user}, or a {tenantScopes, userScopes} / {scopes, tokenType} list. A side it does not carry is None
    (not judged)."""
    d = export if isinstance(export, dict) else {}
    inner = d.get("scopes") if isinstance(d.get("scopes"), dict) else (d if any(k in d for k in SIDES) else None)
    if inner is not None:
        out = {}
        for side in SIDES:
            val = inner.get(side) or []
            if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                raise ValueError("\"%s\" is not a list of scope names" % side)
            out[side] = [x.strip() for x in val if x.strip()]
        return out
    d = reply_data(d) if isinstance(reply_data(d), dict) else d
    tenant = d.get("tenantScopes") or d.get("tenant_scopes")
    user = d.get("userScopes") or d.get("user_scopes")
    if tenant is None and user is None and isinstance(d.get("scopes"), list):
        kind = str(d.get("tokenType") or d.get("token_type") or "tenant").lower()
        tenant, user = (d["scopes"], None) if kind.startswith("tenant") else (None, d["scopes"])
    return {"tenant": None if tenant is None else [str(x) for x in tenant], "user": None if user is None else [str(x) for x in user]}


def supersets(schema):
    """{narrow: [broader, ...]} from scope_supersets.pairs. Used only to explain a MISSING line: at the app
    level a broader scope never stands in for the one on the list (scope_check never counts it)."""
    out = {}
    for pair in ((schema or {}).get("scope_supersets") or {}).get("pairs") or []:
        if isinstance(pair, dict) and pair.get("covers") and pair.get("broader"):
            out.setdefault(str(pair["covers"]), []).append(str(pair["broader"]))
    return out


def scope_check(kind, export, schema, have=None):
    """{"extra": {tenant, user}, "missing": {tenant, user}}: an app against its list, by exact name, each side
    on its own (registry-schema.json scope_check). Lark's own are tolerated; for a minimum_only kind no extra
    is named. have: held_scopes' answer when the caller read it already; a None side is not judged."""
    want = kind_scopes(schema, kind)
    _, tolerated, minimum_only = _rule(schema)
    have = have if have is not None else held_scopes(export)
    extra, missing = {}, {}
    for side in SIDES:
        h = have.get(side)
        if h is None:
            extra[side], missing[side] = [], []
            continue
        extra[side] = [] if kind in minimum_only else [x for x in h if x not in want[side] and x not in tolerated]
        missing[side] = [x for x in want[side] if x not in h]
    return {"extra": extra, "missing": missing}


def case_export(schema, case):
    """A scope_check case's Export: the kind's list with its add and drop applied, per side."""
    want = kind_scopes(schema, case["for"])
    out = {}
    for side in SIDES:
        drop = set((case.get("drop") or {}).get(side, []))
        out[side] = [x for x in want[side] if x not in drop] + list((case.get("add") or {}).get(side, []))
    return {"scopes": out}


def looks_filtered(kind, result, schema):
    """(held, wanted) when the Export holds nothing extra and fewer than filtered_below of the list's scopes,
    both sides counted (the rule my-second-brain's registry.py applies); else None."""
    if schema is None:
        return None
    try:
        want = kind_scopes(schema, kind)
    except (LookupError, ValueError):
        return None
    if any(result["extra"][side] for side in SIDES):
        return None
    total = sum(len(want[side]) for side in SIDES)
    held = total - sum(len(result["missing"][side]) for side in SIDES)
    if total and held < filtered_below(schema) * total:
        return held, total
    return None


# --for takes the names a person says (chief, lead); the schema's scope_check.lists keeps its keys
# (founder, hod), so a person's name is looked up under its key when the lists have no such name.
FOR_NAMES = {"chief": "founder", "lead": "hod"}
SAID_AS = {v: k.capitalize() for k, v in FOR_NAMES.items()}


def for_key(name, schema):
    """The scope_check.lists key for a --for name; an old name (founder, hod) is not a --for name."""
    lists, _, _ = _rule(schema)
    if name in FOR_NAMES.values():
        return None
    return name if name in lists else FOR_NAMES.get(name, name)


def check_words(kind, result, schema=None):
    """(exit, lines) for scopes --check: one EXTRA or MISSING line per scope, naming its side."""
    kind_key, kind = kind, SAID_AS.get(kind, kind)
    # An Export far shorter than the list with nothing extra is what a search left in
    # the console's scope search box gives (a live test: 2 of the Lead app's list). Said in place of the MISSING list.
    short = looks_filtered(kind_key, result, schema)
    if short:
        return 1, ["This Export looks filtered: it holds %d of the %s list's %d scopes and nothing else is wrong. The console's "
                   "Export copies only what the scope search box shows." % (short[0], kind, short[1]),
                   "FAILED: the Export looks filtered, so it was not compared with the %s list scope by scope." % kind,
                   "Next: in the developer console, the app > Permissions & Scopes. %s Then Export again, save all of it to the "
                   "file, and run this again before changing anything on the app." % export_rule(schema)]
    out = []
    sup = supersets(schema)
    for side in SIDES:
        for x in result["extra"][side]:
            out.append("EXTRA: %s (%s side, not on the %s list: remove it)" % (x, side, kind))
        for x in result["missing"][side]:
            held = [b for b in sup.get(x, []) if b in result["extra"][side]]
            out.append("MISSING: %s (%s side, on the %s list: add it%s)" % (
                x, side, kind, "; the broader %s does not stand in for it on an app" % held[0] if held else ""))
    n_extra = sum(len(v) for v in result["extra"].values())
    n_missing = sum(len(v) for v in result["missing"].values())
    if not out:
        return 0, ["PASS: the app holds exactly the %s list, nothing else." % kind]
    out.append("FAILED: the app's permissions are not the %s list (%d extra, %d missing)." % (kind, n_extra, n_missing))
    out.append("Next: in the developer console, the app > Permissions & Scopes: remove every EXTRA scope and add every MISSING one. "
               "%s %s Then Export again and run this again with the new file." % (publish_rule(schema), export_rule(schema)))
    return 1, out


def _schema_path():
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    return next((p for p in (os.path.join(here, "..", "pipe", "registry-schema.json"), os.path.join(here, "..", "registry-schema.json"))
                 if os.path.exists(p)), None)


def _main(argv):
    import sys
    usage = "usage: python3 lark_api.py scopes gate|support|auditor|heartbeat|backup\n       python3 lark_api.py scopes --check <export.json> --for gate|support|auditor|heartbeat|backup|lead|chief\n"
    if len(argv) == 5 and argv[0] == "scopes" and argv[1] == "--check" and argv[3] == "--for":
        try:
            with open(_schema_path() or "") as fh:
                schema = json.load(fh)
        except (OSError, ValueError) as exc:
            sys.stdout.write("FAILED: registry-schema.json could not be read (%s).\nNext: install breakthrough-company-os again.\n" % exc)
            return 2
        try:
            with open(argv[2]) as fh:
                export = json.load(fh)
        except (OSError, ValueError) as exc:
            sys.stdout.write("FAILED: %s is not the app's Export (%s).\nNext: in the developer console, the app > Permissions & Scopes > "
                             "Export, save it as a file, and pass that file.\n" % (argv[2], exc.__class__.__name__))
            return 2
        try:
            key = for_key(argv[4], schema)
            if key is None:
                raise LookupError("no list for %s" % argv[4])
            code, lines = check_words(key, scope_check(key, export, schema), schema)
        except ValueError as exc:
            sys.stdout.write("FAILED: %s is not the app's Export (%s).\nNext: in the developer console, the app > Permissions & Scopes > "
                             "Export, save it as a file, and pass that file.\n" % (argv[2], exc))
            return 2
        except LookupError as exc:
            sys.stdout.write("FAILED: %s.\nNext: pass --for gate, support or auditor.\n" % exc)
            return 2
        sys.stdout.write("\n".join(lines) + "\n")
        return code
    if len(argv) != 2 or argv[0] != "scopes":
        sys.stdout.write(usage)
        return 2
    try:
        with open(_schema_path() or "") as fh:
            schema = json.load(fh)
        out = batch_import(argv[1], schema)
    except (OSError, ValueError, LookupError) as exc:
        sys.stdout.write("FAILED: %s.\nNext: install breakthrough-company-os again (its registry-schema.json carries the lists).\n" % exc)
        return 2
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
