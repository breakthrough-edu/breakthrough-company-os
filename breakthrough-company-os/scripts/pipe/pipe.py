#!/usr/bin/env python3
"""pipe.py: one Pipe. It copies records from other software into one Mirror
table of the owner's Lark Data Hub, one way, under its own Lark app identity.

WHAT A PIPE IS
    A resident program that copies, and nothing else: it never talks to a
    person, never sends a card, never writes a Source table, never makes or
    changes a column, never deletes a row, and never touches the registry
    beyond reading it. The registry contract (registry-schema.json, printed
    from my-second-brain) is the only thing it shares with the brain.

VERBS
    configure          Write this Pipe's config.json and mapping.json into its
                       home folder (no Lark call). Creates the drop folder for
                       a file route.
    check              Everything a run does before it reads the source, with
                       no write: its key, the registry, its own row, the Mirror.
    run                One copy. --scheduled is what the schedule passes.
    status             The last run, the last good run, and the last failure.
    prepare-schedule   Copy this code into the home folder and write the plist.
                       Loads nothing: it prints the lines that do.

    python3 pipe.py configure --home <home> --name "<Name>" --registry-state <state> \\
        --table-id <tbl> --route manual-export --app-id cli_... --schedule-minutes 60 \\
        --source-ref "<column>" --column "<source column>=<Mirror column>" ...
    python3 pipe.py check  --home <home>
    python3 pipe.py run    --home <home>
    python3 pipe.py status --home <home>
    python3 pipe.py prepare-schedule --home <home>

EVERY RUN, IN ORDER (it stops at the first thing that is not right)
    1. Scheduled: refuse any path inside ~/Documents, ~/Desktop, ~/Downloads.
    2. One run at a time (a lock in the home folder): a second prints SKIPPED.
    3. Its own tenant token, from the App Secret in the login Keychain;
       lark-cli gets it through the environment and an empty config folder,
       so no lark-cli profile on this computer can stand in for it.
    4. Registry Info: Schema version equals this code's registry-schema.json
       (exit 4), Data Hub base equals the config.
    5. Machine Registry: exactly one row with its Name, Kind Pipe, its Route,
       and no 'Removed on'. A removed or missing row stops it (exit 2).
    6. Actions grant 'creates' / 'changes' on its table; the Table Registry row
       of that table says Mirror with the same Table ID.
    7. The Mirror carries the four receipt columns exactly as the schema says,
       every mapped column exists, and the Data Hub has a time zone.
    8. The source is read (one batch per settled file, or the whole table).
    9. The Mirror is read whole and matched on Source Ref. New rows are
       created, changed rows updated, unchanged rows left alone, rows missing
       from a whole copy get one Sync Note, rows that cannot be written get
       Sync Status Error and a Sync Note in plain words.
   10. Every written row is read back. Only then is the batch done.

EXIT
    0 done and read back, up to date, or skipped · 1 a read-back did not match ·
    2 usage, config or registration problem · 3 lark-cli refused or did not
    answer · 4 schema version mismatch · 5 the source could not be read ·
    6 copied, but some rows could not be (they say why in their Sync Note).
    Every FAILED line is followed by a Next: line.
"""
import argparse
import datetime
import errno
import fcntl
import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import adapters  # noqa: E402

try:
    from zoneinfo import ZoneInfo
except ImportError:  # python < 3.9
    ZoneInfo = None

SCHEMA_PATH = os.path.join(HERE, "registry-schema.json")
CODE_FILES = ("pipe.py", "adapters.py", "xlsx_reader.py", "registry-schema.json")
PROTECTED = ("Documents", "Desktop", "Downloads")
TOKEN_URL = "https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal"
BATCH = 100          # lark-cli allows 200 per batch call; half leaves room
NOT_IN_SOURCE = "Not in %s's latest copy since %s"
RATE_LIMITED = ("429", "rate limit", "ratelimit", "800004135", "too many requests", "frequency limit")


class Stop(Exception):
    """A run that ends: exit code, the line to print, and its Next line."""

    def __init__(self, code, line, nxt=None):
        super().__init__(line)
        self.code, self.line, self.nxt = code, line, nxt


# [paths]

def keychain_rule(schema_path=None):
    """The schema's pipe_keychain block: the one rule for where a Pipe's key
    lives. registry.py register-machine writes the Machine Registry's Key
    location from the same block, so the row and this Pipe name one item."""
    with open(schema_path or SCHEMA_PATH) as fh:
        return json.load(fh)["pipe_keychain"]


def slug_of(name, rule=None):
    """ASCII slug of a name, by the schema's rule; a name with a character the
    slug drops (Chinese, say) gets a short hash of the whole name appended."""
    s = (rule or keychain_rule())["slug"]
    norm = unicodedata.normalize("NFC", " ".join(name.split()).lower())
    slug = re.sub(s["replace"], s["with"], norm).strip(s["strip"]) or s["empty"]
    if s.get("hash_when") and re.search(s["hash_when"], norm):
        h = s["hash"]
        slug += h["join"] + hashlib.new(h["algorithm"], norm.encode("utf-8")).hexdigest()[:h["hex_chars"]]
    return slug


def keychain_item(name, rule=None, source=False):
    """(service, account) of a Pipe's App Secret, or of its source app's."""
    rule = rule or keychain_rule()
    return rule["service"], (rule["source_account"] if source else rule["account"]).format(slug=slug_of(name, rule))


def mc():
    """The skill's machine_code.py (shared/), or None in an installed copy, which never judges itself."""
    path = os.path.normpath(os.path.join(HERE, "..", "shared", "machine_code.py"))
    if not os.path.isfile(path):
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("machine_code", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_plan():
    """What install writes into <home>/code today: install_code and code-status read this one list."""
    return [(f, os.path.join(HERE, f)) for f in CODE_FILES]


def default_home(name):
    return os.path.expanduser("~/Library/Application Support/breakthrough-company-os/pipes/%s" % slug_of(name))


def protected_part(path):
    """The first part of path (links followed part by part) inside a folder
    macOS guards from a background job, or None."""
    home = os.path.realpath(os.path.expanduser("~"))
    guarded = [os.path.join(home, p) for p in PROTECTED]
    cur = ""
    for part in os.path.abspath(os.path.expanduser(path)).split(os.sep):
        cur = os.path.join(cur or os.sep, part) if part else (cur or os.sep)
        real = os.path.realpath(cur)
        for g in guarded:
            if real == g or real.startswith(g + os.sep):
                return cur
    return None


# [config]

def config_path(home):
    return os.path.join(home, "config.json")


def load_config(home):
    path = config_path(home)
    if not os.path.exists(path):
        raise Stop(2, "FAILED: no Pipe is configured in %s." % home,
                   "configure it first: python3 pipe.py configure --home %s ..." % shlex.quote(home))
    with open(path) as fh:
        cfg = json.load(fh)
    with open(os.path.join(home, "mapping.json")) as fh:
        cfg["mapping"] = json.load(fh)
    cfg["home"] = home
    return cfg


def write_json(path, data, mode=None):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    if mode:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


# [log and status: counts, ids and error codes only, never a copied value]

class Log:
    def __init__(self, cfg):
        self.dir = os.path.expanduser(cfg.get("log_dir") or "~/Library/Logs/breakthrough-company-os")
        self.path = os.path.join(self.dir, "%s.log" % cfg["slug"])
        self.name = cfg["name"]

    def __call__(self, event, **kv):
        os.makedirs(self.dir, exist_ok=True)
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        parts = " ".join("%s=%s" % (k, json.dumps(v, ensure_ascii=False) if not isinstance(v, (int, float)) else v)
                         for k, v in kv.items())
        with open(self.path, "a") as fh:
            fh.write("%s %s %s %s\n" % (stamp, json.dumps(self.name, ensure_ascii=False), event, parts))


def quarantine(cfg, label, text):
    """An answer this Pipe cannot read, kept whole for the owner's account only
    (the log rule's one exception). The log names the file, never its content."""
    q = os.path.join(cfg["home"], "quarantine")
    os.makedirs(q, exist_ok=True)
    os.chmod(q, 0o700)
    path = os.path.join(q, "%s %s.txt" % (datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S"), slug_of(label)))
    with open(path, "w") as fh:
        fh.write(text)
    os.chmod(path, 0o600)
    return path


def read_status(home):
    p = os.path.join(home, "status.json")
    if os.path.exists(p):
        with open(p) as fh:
            return json.load(fh)
    return {}


def save_status(cfg, code, line, nxt):
    st = read_status(cfg["home"])
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    st["last_run"] = {"at": now, "exit": code, "line": line}
    if code in (0, 6):
        st["last_good"] = now
        if code == 0:
            st.pop("last_failed", None)
    if code not in (0,):
        st["last_failed"] = {"at": now, "exit": code, "line": line, "next": nxt}
    write_json(os.path.join(cfg["home"], "status.json"), st)


# [the Pipe's own key and token (one token fetched and kept, so Lark is not asked for one on every call and
#  does not answer 429)]

def key_store(cfg):
    """Where this program's key lives, in words: the login Keychain, or on the company computer its
    key files (security_bin is the kit's keyfile-security)."""
    sec = cfg.get("security_bin") or "/usr/bin/security"
    return "this computer's key files" if os.path.basename(sec) == "keyfile-security" else "the login Keychain"


def key_line(cfg, service, account):
    """How the owner types a key here: on the company computer through the fixed
    script beside keyfile-security, never a Keychain line; elsewhere the Keychain line."""
    sec = cfg.get("security_bin") or "/usr/bin/security"
    if os.path.basename(sec) == "keyfile-security":
        return ("the owner types it on the company computer: sudo %s install-key --service %s --account %s   "
                "(it asks for the Secret; paste it there, never into the chat)."
                % (shlex.quote(os.path.join(os.path.dirname(sec), "bcos-fixed")), service, account))
    return ("the owner types the Secret into the Keychain in Terminal: security add-generic-password "
            "-U -s %s -a %s -w   (it asks for the Secret; paste it there, never into the chat)." % (service, account))


class Token:
    def __init__(self, cfg, which="pipe"):
        a = cfg["auth"] if which == "pipe" else cfg["source"]["auth"]
        self.app_id, self.account = a["app_id"], a["keychain_account"]
        self.service = a["keychain_service"]
        self.security = cfg.get("security_bin", "/usr/bin/security")
        self.url = cfg.get("token_url", TOKEN_URL)
        self.cache = os.path.join(cfg["home"], "%s-token.json" % which)
        self.sleep = cfg.get("retry_sleep", 2)
        self.cfg = cfg
        # whose Secret, in words: a Pipe's by default; the heartbeat names its own app
        self.whose = cfg.get("key_of") or ("this Pipe's App Secret" if which == "pipe" else "this Pipe's source app Secret")

    def secret(self):
        try:
            p = subprocess.run([self.security, "find-generic-password", "-s", self.service, "-a", self.account, "-w"],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Stop(3, "FAILED: %s did not answer (%s)." % (key_store(self.cfg), exc.__class__.__name__),
                       "log in to this computer's desktop once (the Keychain opens with the login), then run again."
                       if key_store(self.cfg) == "the login Keychain" else "sudo bcos-fixed self-check, then run again.")
        if p.returncode != 0 or not p.stdout.strip():
            raise Stop(2, "FAILED: %s has no item '%s / %s' for %s."
                       % (key_store(self.cfg), self.service, self.account, self.whose),
                       key_line(self.cfg, self.service, self.account))
        return p.stdout.strip()

    def get(self):
        if os.path.exists(self.cache):
            try:
                with open(self.cache) as fh:
                    c = json.load(fh)
                if c.get("app_id") == self.app_id and c.get("expires", 0) > time.time() + 600:
                    return c["token"]
            except (ValueError, OSError):
                pass
        body = json.dumps({"app_id": self.app_id, "app_secret": self.secret()}).encode()
        answer = None
        for attempt in range(4):
            req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    answer = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    time.sleep(self.sleep * (2 ** attempt))
                    continue
                raise Stop(3, "FAILED: Lark refused the token request (HTTP %s)." % exc.code,
                           "run again in a few minutes; if it repeats, check the App ID and that the app is published.")
            except (urllib.error.URLError, OSError, ValueError) as exc:
                raise Stop(3, "FAILED: Lark did not answer the token request (%s)." % exc.__class__.__name__,
                           "check this computer's internet connection, then run again.")
        if not answer or answer.get("code") != 0 or not answer.get("tenant_access_token"):
            msg = (answer or {}).get("msg") or "no token"
            raise Stop(3, "FAILED: Lark gave no token for app %s (%s)." % (self.app_id, msg),
                       "the App Secret in %s may be old (reset in the developer console?): %s"
                       % (key_store(self.cfg), key_line(self.cfg, self.service, self.account)))
        tok, ttl = answer["tenant_access_token"], int(answer.get("expire") or 7200)
        write_json(self.cache, {"app_id": self.app_id, "token": tok, "expires": time.time() + ttl}, mode=0o600)
        return tok


# [lark-cli, as this Pipe's own app]

class Lark:
    def __init__(self, cfg, token, quarantine_label="lark"):
        self.cmd = list(cfg["lark_cmd"])
        self.token, self.app_id = token, token.app_id
        self.cfg_dir = os.path.join(cfg["home"], "lark-cli-empty-config")
        os.makedirs(self.cfg_dir, exist_ok=True)
        self.sleep = cfg.get("retry_sleep", 2)
        self.cfg, self.calls = cfg, 0
        self.qlabel = quarantine_label

    def run(self, args, retry_writes=True):
        env = dict(os.environ, LARKSUITE_CLI_APP_ID=self.app_id, LARKSUITE_CLI_BRAND="lark",
                   LARKSUITE_CLI_TENANT_ACCESS_TOKEN=self.token.get(),
                   LARKSUITE_CLI_CONFIG_DIR=self.cfg_dir,
                   LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1")
        env.pop("LARKSUITE_CLI_PROFILE", None)
        last = ""
        for attempt in range(4):
            self.calls += 1
            try:
                p = subprocess.run(self.cmd + list(args) + ["--as", "bot"], capture_output=True, text=True,
                                   env=env, timeout=120)
            except subprocess.TimeoutExpired:
                # Never retried blind: a write that timed out may have landed.
                raise Stop(3, "FAILED: lark-cli did not answer within two minutes (%s)." % " ".join(args[:2]),
                           "run again: the Pipe reads the Mirror before it writes, so nothing is copied twice.")
            except OSError as exc:
                raise Stop(2, "FAILED: lark-cli could not be started (%s)." % exc,
                           "configure again with --lark-bin set to the path `command -v lark-cli` prints.")
            text = p.stdout.strip() or p.stderr.strip()
            env_obj = _parse(p.stdout) or _parse(p.stderr)
            if p.returncode == 0 and env_obj and env_obj.get("ok") is True:
                return env_obj.get("data") or {}
            err = (env_obj or {}).get("error") or {}
            last = "%s %s" % (err.get("code", ""), err.get("message") or text[:200])
            if env_obj is None and p.returncode == 0:
                qp = quarantine(self.cfg, self.qlabel, text)
                raise Stop(3, "FAILED: lark-cli answered in a shape this Pipe cannot read (kept in %s)."
                           % os.path.basename(qp), "run again; if it repeats, send the quarantine file name "
                                                   "to whoever looks after this computer.")
            if any(k in last.lower() for k in RATE_LIMITED) and attempt < 3:
                time.sleep(self.sleep * (2 ** attempt))
                continue
            break
        raise Stop(3, "FAILED: lark-cli refused %s: %s" % (" ".join(args[:2]), last.strip()[:240]),
                   "run again once Lark answers; if it says the app has no permission, the Chief runs "
                   "%s and the run is tried again." % (self.cfg.get("share_words") or "registry.py share-to-app for this Pipe's app"))


def _parse(text):
    text = (text or "").strip()
    i = text.find("{")
    if i < 0:
        return None
    try:
        obj = json.loads(text[i:])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def table_rows(lark, base, table):
    """All rows: (field names, field types, [(record_id, {name: value})], time zone)."""
    rows, offset, names, types, tz = [], 0, [], [], None
    while True:
        d = lark.run(["base", "+record-list", "--base-token", base, "--table-id", table,
                      "--limit", "200", "--offset", str(offset), "--format", "json"])
        names = d.get("fields") or names
        types = d.get("field_type_list") or types
        tz = d.get("timezone") or tz
        ids, matrix = d.get("record_id_list") or [], d.get("data") or []
        for rid, raw in zip(ids, matrix):
            rows.append((rid, dict(zip(names, raw))))
        if not d.get("has_more") or not matrix:
            return names, types, rows, tz
        offset += len(matrix)


def text_of(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "".join(text_of(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return str(v)


# [values: the source and the Mirror brought to one comparable shape]

class Bad(Exception):
    """One value that cannot go into its column; the words name the column only."""


def zone(name):
    if not name or ZoneInfo is None:
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        return None


def to_cell(value, field, fmt, tz):
    """A source value -> (the value lark-cli writes, the canonical form read back
    compares against). None means an empty cell."""
    kind = field["type"]
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if kind == "text":
        if isinstance(value, datetime.datetime):
            value = value.strftime("%Y-%m-%d %H:%M:%S") if value.time() != datetime.time() else value.strftime("%Y-%m-%d")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        s = str(value).strip()
        return s, s
    if kind == "number":
        if isinstance(value, bool):
            raise Bad("is not a number")
        if isinstance(value, (int, float)):
            n = float(value)
        else:
            s = str(value).strip().replace(",", "").replace(" ", "")
            if re.fullmatch(r"\(\d+(\.\d+)?\)", s):
                s = "-" + s[1:-1]
            try:
                n = float(s)
            except ValueError:
                raise Bad("is not a number")
        return (int(n) if n.is_integer() else n), round(n, 6)
    if kind == "datetime":
        if isinstance(value, datetime.datetime):
            dt = value
        else:
            dt = None
            for f in (fmt or []) + ["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                                    "%Y-%m-%d %H:%M", "%Y-%m-%d"]:
                try:
                    dt = datetime.datetime.strptime(str(value).strip().replace(".000", ""), f)
                    break
                except ValueError:
                    continue
            if dt is None:
                raise Bad("is not a date this Pipe was told how to read")
        if dt.tzinfo is not None and tz is not None:
            dt = dt.astimezone(tz).replace(tzinfo=None)
        s = dt.strftime("%Y-%m-%d %H:%M:%S")
        return s, s
    if kind == "select":
        s = str(value).strip()
        if s not in [o.get("name") for o in field.get("options") or []]:
            raise Bad("has a value that is not one of its options")
        return [s], s
    if kind == "checkbox":
        if isinstance(value, bool):
            b = value
        else:
            s = str(value).strip().lower()
            if s in ("true", "yes", "y", "1", "x", "checked"):
                b = True
            elif s in ("false", "no", "n", "0", ""):
                b = False
            else:
                raise Bad("is not yes or no")
        return b, b
    raise Bad("is a kind of column a Pipe does not write (%s)" % kind)


def canon_mirror(value, kind, tz):
    """A Mirror cell as read back -> the canonical form to_cell produces."""
    if value is None or value == [] or value == "":
        return None
    if kind == "text":
        s = text_of(value).strip()
        return s or None
    if kind == "number":
        try:
            return round(float(text_of(value) if not isinstance(value, (int, float)) else value), 6)
        except ValueError:
            return text_of(value)
    if kind == "datetime":
        if isinstance(value, (int, float)) or re.fullmatch(r"\d{10,13}", str(value)):
            ms = int(value)
            dt = datetime.datetime.fromtimestamp(ms / 1000 if ms > 1e11 else ms, tz)
            return dt.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        s = str(value).strip()
        m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(:\d{2})?)", s)
        if m:
            return "%s %s" % (m.group(1), m.group(2) if m.group(3) else m.group(2) + ":00")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return s + " 00:00:00"
        return s
    if kind == "select":
        if isinstance(value, list):
            return text_of(value[0]) if len(value) == 1 else ", ".join(text_of(v) for v in value)
        return text_of(value)
    if kind == "checkbox":
        return bool(value)
    return text_of(value)


# [the registry, read with this Pipe's own identity: view only]

def load_schema(cfg):
    path = cfg.get("schema_path") or SCHEMA_PATH
    with open(path) as fh:
        return json.load(fh)


def first(v):
    return v[0] if isinstance(v, list) and v else v


def read_registry(lark, cfg, schema):
    reg = cfg["registry"]
    _n, _t, info, _z = table_rows(lark, reg["base"], reg["info_table"])
    if len(info) != 1:
        raise Stop(2, "FAILED: Registry Info should hold exactly one row and holds %d." % len(info),
                   "the Chief runs registry.py check from their Session.")
    row = info[0][1]
    try:
        theirs = int(float(text_of(row.get("Schema version"))))
    except ValueError:
        theirs = None
    mine = schema["schema_version"]
    if theirs != mine:
        if theirs is None or theirs < mine:
            nxt = ("update the registry: the Chief runs the newer my-second-brain's registry script from "
                   "their Session. This Pipe does not run until then.")
        else:
            nxt = ("update this side: update breakthrough-company-os on this computer (npx skills update -g), then "
                   "say \"apply the new version to my machines\" (把新版套到我的机器上) to a Session; on the company "
                   "computer, ./maint apply-update.")
        raise Stop(4, "FAILED: the registry is at schema %s, this Pipe's code expects %s." % (theirs, mine), nxt)
    if text_of(row.get("Data Hub base")).strip() != cfg["data_hub"]:
        raise Stop(2, "FAILED: the registry describes Data Hub %s, this Pipe is set up for %s."
                   % (text_of(row.get("Data Hub base")), cfg["data_hub"]),
                   "configure this Pipe again with the registry state file of this company.")
    _n, _t, machines, _z = table_rows(lark, reg["base"], reg["machine_table"])
    mine_rows = [r for _id, r in machines if " ".join(text_of(r.get("Name")).split()).casefold()
                 == " ".join(cfg["name"].split()).casefold()]
    if len(mine_rows) != 1:
        raise Stop(2, "FAILED: the Machine Registry has %d rows named '%s'; a Pipe runs only on exactly one."
                   % (len(mine_rows), cfg["name"]),
                   "the Chief registers it with registry.py register-machine (or fixes the duplicate in Lark).")
    me = mine_rows[0]
    if text_of(me.get("Removed on")).strip():
        raise Stop(2, "FAILED: '%s' was removed on %s; a removed Pipe does not run."
                   % (cfg["name"], text_of(me.get("Removed on"))[:10]),
                   "take its schedule off this computer (remove-a-pipe.md). It stays removed.")
    if text_of(first(me.get("Kind"))) != "Pipe" or text_of(first(me.get("Route"))) != cfg["route"]:
        raise Stop(2, "FAILED: '%s' is registered as %s / %s, this Pipe is set up as Pipe / %s."
                   % (cfg["name"], text_of(first(me.get("Kind"))), text_of(first(me.get("Route"))), cfg["route"]),
                   "the Chief corrects the Machine Registry row, or this Pipe is configured again.")
    grants = read_actions(text_of(me.get("Actions")))
    _n, _t, tables, _z = table_rows(lark, reg["base"], reg["table_table"])
    row = [r for _id, r in tables if text_of(r.get("Table ID")).strip() == cfg["table_id"]]
    if len(row) != 1 or text_of(first(row[0].get("Role"))) != "Mirror":
        raise Stop(2, "FAILED: %s is not a Mirror in the Table Registry; a Pipe writes Mirror tables only."
                   % cfg["table_id"], "the Chief registers the table: registry.py register-table --role Mirror.")
    table_name = text_of(row[0].get("Table")).strip()
    norm = " ".join(table_name.split()).casefold()
    can = {g["action"] for g in grants if " ".join(g["table"].split()).casefold() == norm and "field" not in g}
    return table_name, can


def read_actions(text):
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        m = re.match(r"^(creates|changes)\s+(.+?)(?:\s*\(([^()]*)\))?$", line)
        if not m:
            continue  # a line that does not read grants nothing
        g = {"action": m.group(1), "table": m.group(2).strip()}
        if m.group(3) is not None:
            g["field"] = m.group(3).strip()
        out.append(g)
    return out


def read_mirror_shape(lark, cfg, schema, table_name):
    hub = cfg["data_hub"]
    base = lark.run(["base", "+base-get", "--base-token", hub])
    tzname = ((base.get("base") or base) or {}).get("time_zone") or ""
    if not tzname or zone(tzname) is None:
        raise Stop(2, "FAILED: the Data Hub has no time zone, so a copied date cannot be placed in a day.",
                   "the Chief runs registry.py time-zone --state <state> --set <zone, e.g. Asia/Kuala_Lumpur>.")
    tables = lark.run(["base", "+table-list", "--base-token", hub])
    live = next((t for t in tables.get("tables") or [] if t.get("id") == cfg["table_id"]), None)
    if live is None:
        raise Stop(2, "FAILED: table %s is not in the Data Hub (or this Pipe's app cannot see it)." % cfg["table_id"],
                   "the Chief checks the table and runs registry.py share-to-app for this Pipe's app.")
    if " ".join((live.get("name") or "").split()).casefold() != " ".join(table_name.split()).casefold():
        raise Stop(2, "FAILED: the Data Hub calls %s '%s' but the Table Registry says '%s'."
                   % (cfg["table_id"], live.get("name"), table_name), "the Chief runs registry.py check.")
    fields = lark.run(["base", "+field-list", "--base-token", hub, "--table-id", cfg["table_id"]]).get("fields") or []
    by = {f.get("name"): f for f in fields}
    problems = []
    for spec in schema["mirror_table_stamp"]["fields"]:
        want, got = spec["lark"], by.get(spec["lark"]["name"])
        if got is None:
            problems.append("'%s' is missing" % want["name"])
        elif got.get("type") != want["type"]:
            problems.append("'%s' is %s, should be %s" % (want["name"], got.get("type"), want["type"]))
        elif want.get("options"):
            have = sorted(o.get("name") for o in got.get("options") or [])
            if have != sorted(o["name"] for o in want["options"]):
                problems.append("'%s' offers %s" % (want["name"], have))
    if problems:
        raise Stop(2, "FAILED: the Mirror's receipt columns are not as the registry schema says: %s." % "; ".join(problems),
                   "the Chief runs registry.py stamp-mirror-table --state <state> --table-id %s. "
                   "This Pipe never makes a column." % cfg["table_id"])
    receipts = {f["lark"]["name"] for f in schema["mirror_table_stamp"]["fields"]}
    for col in cfg["mapping"]["columns"].values():
        if col not in by:
            problems.append("'%s' is not a column of the Mirror" % col)
        elif col in receipts:
            problems.append("'%s' is a receipt column; only the Pipe's own bookkeeping writes it" % col)
        elif by[col].get("type") not in ("text", "number", "datetime", "select", "checkbox"):
            problems.append("'%s' is a %s column, which a Pipe does not write" % (col, by[col].get("type")))
    if problems:
        raise Stop(2, "FAILED: the mapping does not fit the Mirror: %s." % "; ".join(problems),
                   "configure this Pipe again with --column pairs that name real Mirror columns.")
    return by, tzname


# [one run]

def make_adapter(cfg, log):
    route = cfg["route"]
    if route in ("manual-export", "auto-export"):
        f = cfg["files"]
        return adapters.FileAdapter(f["drop"], f["copied"], f["needs_look"],
                                    os.path.join(cfg["home"], "ledger.json"),
                                    settle_seconds=f.get("settle_seconds", 120), log=log)
    src = cfg.get("source") or {}
    if src.get("adapter") == "lark-base":
        lark = Lark(cfg, Token(cfg, "source"), "source")
        return adapters.LarkBaseAdapter(lark, src["base"], src["table"], cfg["software"])
    raise Stop(2, "FAILED: route %s has no adapter in this version (v1 ships lark-base for api)." % route,
               "an adapter is added when a student needs one: ask for it.")


def plan_batch(batch, cfg, fields, tzname, mirror, now_text, today):
    """Decide every write of one batch. Returns (creates, updates, problems, counts)."""
    tz = zone(tzname)
    mp = cfg["mapping"]
    ref_col = mp["source_ref"]
    fmts = mp.get("formats") or {}
    software = cfg["software"]
    index = {}
    for rid, row in mirror:
        ref = text_of(row.get("Source Ref")).strip()
        if ref:
            index.setdefault(ref, []).append((rid, row))
    creates, updates, problems = [], {}, []
    counts = {"rows": len(batch.rows), "created": 0, "updated": 0, "unchanged": 0, "marked_gone": 0,
              "errors": 0, "skipped": 0}
    if not batch.rows:
        # A whole copy with no record would mark every Mirror row as gone:
        # an empty export is far more often a mistake than an empty business.
        raise Stop(5, "FAILED: %s holds no records, so nothing was copied or marked." % batch.label,
                   "export again from %s; a copy with no records is never taken as 'everything is gone'." % software)
    header = set(batch.rows[0])
    missing = [c for c in [ref_col] + list(mp["columns"]) if c not in header]
    if missing:
        raise Stop(5, "FAILED: %s has no column %s, which this Pipe copies (or matches rows on)."
                   % (batch.label, ", ".join("'%s'" % c for c in missing)),
                   "export again with those columns, or configure the Pipe again with the columns the export has.")
    seen, dupes_src = set(), set()
    for raw in batch.rows:
        ref = text_of(raw.get(ref_col)).strip()
        if ref and ref in seen:
            dupes_src.add(ref)
        seen.add(ref)
    no_ref = sum(1 for raw in batch.rows if not text_of(raw.get(ref_col)).strip())
    if no_ref:
        counts["skipped"] += no_ref
        problems.append("%d row(s) in %s have no %s, so they cannot be matched and were not copied"
                        % (no_ref, batch.label, ref_col))
    for ref in sorted(dupes_src):
        problems.append("%s holds %s twice: that record was not copied" % (batch.label, ref_col))
    dup_mirror = {r for r, rows in index.items() if len(rows) > 1}
    if dup_mirror:
        problems.append("%d Source Ref value(s) appear on more than one Mirror row; those were left alone"
                        % len(dup_mirror))
    done_refs = set()
    for raw in batch.rows:
        ref = text_of(raw.get(ref_col)).strip()
        if not ref or ref in done_refs:
            continue
        done_refs.add(ref)
        if ref in dupes_src or ref in dup_mirror:
            counts["skipped"] += 1
            continue
        want, canon, bad = {}, {}, []
        for src_col, col in mp["columns"].items():
            try:
                cell, c = to_cell(raw.get(src_col), fields[col], fmts.get(col), tz)
            except Bad as why:
                bad.append("'%s' %s" % (col, why))
                continue
            want[col], canon[col] = cell, c
        existing = index.get(ref, [None])[0]
        if bad:
            counts["errors"] += 1
            note = "Not copied: %s." % "; ".join(bad)
            if existing:
                rid, row = existing
                if canon_mirror(row.get("Sync Status"), "select", tz) != "Error" or text_of(row.get("Sync Note")) != note:
                    updates[rid] = ({"Sync Status": ["Error"], "Sync Note": note},
                                    {"Sync Status": "Error", "Sync Note": note}, ref)
            else:
                creates.append(({"Source Ref": ref, "Sync Status": ["Error"], "Sync Note": note},
                                {"Source Ref": ref, "Sync Status": "Error", "Sync Note": note}, ref))
            continue
        receipt = {"Sync Status": ["Synced"], "Last Synced": now_text, "Sync Note": None}
        receipt_canon = {"Sync Status": "Synced", "Last Synced": now_text[:16], "Sync Note": None}
        if existing is None:
            vals = {"Source Ref": ref}
            vals.update({k: v for k, v in want.items() if v is not None})
            vals.update({k: v for k, v in receipt.items() if v is not None})
            c = dict(canon, **{"Source Ref": ref}, **receipt_canon)
            creates.append((vals, c, ref))
            counts["created"] += 1
            continue
        rid, row = existing
        differs = [col for col in want if canon_mirror(row.get(col), fields[col]["type"], tz) != canon[col]]
        status = canon_mirror(row.get("Sync Status"), "select", tz)
        note = text_of(row.get("Sync Note")).strip()
        if not differs and status == "Synced" and not note:
            counts["unchanged"] += 1
            continue
        vals = {col: want[col] for col in want}
        vals.update(receipt)
        c = dict(canon, **receipt_canon)
        updates[rid] = (vals, c, ref)
        counts["updated"] += 1
    if batch.complete:
        gone = NOT_IN_SOURCE % (software, today)
        for ref, rows in index.items():
            if ref in seen or ref in dup_mirror:
                continue
            rid, row = rows[0]
            if text_of(row.get("Sync Note")).startswith("Not in "):
                continue
            updates[rid] = ({"Sync Note": gone}, {"Sync Note": gone}, ref)
            counts["marked_gone"] += 1
    return creates, updates, problems, counts


def write_batch(lark, cfg, creates, updates, can, table_name, log):
    hub, tbl = cfg["data_hub"], cfg["table_id"]
    if creates and "creates" not in can:
        raise Stop(2, "FAILED: %d new record(s) to copy, but the Machine Registry's Actions do not let this Pipe "
                   "add rows to '%s'." % (len(creates), table_name),
                   "the Chief adds 'creates %s' to this Pipe's Actions (registry.py register-machine)." % table_name)
    if updates and "changes" not in can:
        raise Stop(2, "FAILED: %d copied record(s) changed, but the Machine Registry's Actions do not let this Pipe "
                   "change rows of '%s'." % (len(updates), table_name),
                   "the Chief adds 'changes %s' to this Pipe's Actions (registry.py register-machine)." % table_name)
    created = []
    for i in range(0, len(creates), BATCH):
        chunk = creates[i:i + BATCH]
        d = lark.run(["base", "+record-batch-create", "--base-token", hub, "--table-id", tbl,
                      "--json", json.dumps({"create_records": [v for v, _c, _r in chunk]}, ensure_ascii=False)])
        ids = d.get("record_id_list") or (d.get("record") or {}).get("record_id_list") or []
        created += ids
        log("created", n=len(chunk), record_ids=ids[:50])
    items = list(updates.items())
    for i in range(0, len(items), BATCH):
        chunk = items[i:i + BATCH]
        lark.run(["base", "+record-batch-update", "--base-token", hub, "--table-id", tbl,
                  "--json", json.dumps({"update_records": {rid: v for rid, (v, _c, _r) in chunk}}, ensure_ascii=False)])
        log("updated", n=len(chunk), record_ids=[rid for rid, _ in chunk][:50])
    return created


def read_back(lark, cfg, fields, tzname, creates, updates):
    tz = zone(tzname)
    _n, _t, rows, _z = table_rows(lark, cfg["data_hub"], cfg["table_id"])
    by_ref, by_id = {}, {}
    for rid, row in rows:
        by_id[rid] = row
        ref = text_of(row.get("Source Ref")).strip()
        if ref:
            by_ref.setdefault(ref, []).append(row)
    problems = []
    kinds = dict((k, v["type"]) for k, v in fields.items())

    def same(row, canon):
        for col, want in canon.items():
            got = canon_mirror(row.get(col), kinds.get(col, "text"), tz)
            if col == "Last Synced" and got:
                got = got[:16]
            if got != want:
                return col
        return None

    for _v, canon, ref in creates:
        found = by_ref.get(ref, [])
        if len(found) != 1:
            problems.append("Source Ref row %d time(s) after the create" % len(found))
            continue
        col = same(found[0], canon)
        if col:
            problems.append("a created row's '%s' did not read back as written" % col)
    for rid, (_v, canon, ref) in updates.items():
        if rid not in by_id:
            problems.append("an updated row is no longer there")
            continue
        col = same(by_id[rid], canon)
        if col:
            problems.append("an updated row's '%s' did not read back as written" % col)
    return problems


def do_run(cfg, args, log):
    schema = load_schema(cfg)
    want = keychain_item(cfg["name"], schema["pipe_keychain"])
    have = (cfg["auth"].get("keychain_service"), cfg["auth"].get("keychain_account"))
    if have != want:
        raise Stop(2, "FAILED: this Pipe's config names the Keychain item '%s / %s', but the registry schema's rule "
                      "gives '%s / %s' for '%s'." % (have + want + (cfg["name"],)),
                   "run configure again, so the Pipe and its Machine Registry row name the same item.")
    token = Token(cfg)
    lark = Lark(cfg, token)
    table_name, can = read_registry(lark, cfg, schema)
    fields, tzname = read_mirror_shape(lark, cfg, schema, table_name)
    if args.verb == "check":
        words = [w for k, w in (("creates", "add rows to"), ("changes", "change rows in")) if k in can]
        return 0, "CHECKED: '%s' may %s '%s'; the registry, its row, the Mirror and the mapping all read right." % (
            cfg["name"], " and ".join(words) or "do nothing on", table_name), None
    adapter = make_adapter(cfg, log)
    tz = zone(tzname)
    totals = {"created": 0, "updated": 0, "unchanged": 0, "marked_gone": 0, "errors": 0, "skipped": 0}
    problems_all, labels, nbatch = [], [], 0
    try:
        for batch in adapter.batches():
            nbatch += 1
            now = datetime.datetime.now(tz)
            try:
                _n, _t, mirror, _z = table_rows(lark, cfg["data_hub"], cfg["table_id"])
                creates, updates, problems, counts = plan_batch(
                    batch, cfg, fields, tzname, mirror, now.strftime("%Y-%m-%d %H:%M:%S"), now.strftime("%Y-%m-%d"))
                write_batch(lark, cfg, creates, updates, can, table_name, log)
                bad = read_back(lark, cfg, fields, tzname, creates, updates) if (creates or updates) else []
            except Stop as stop:
                batch.failed(stop.line)
                raise
            if bad:
                batch.failed("read-back")
                raise Stop(1, "FAILED: %d row(s) of %s did not read back as written (%s)."
                           % (len(bad), batch.label, bad[0]),
                           "run again: it reads the Mirror first and rewrites only what differs. If it repeats, "
                           "look at those rows in Lark.")
            for k in totals:
                totals[k] += counts.get(k, 0)
            problems_all += problems
            labels.append(batch.label)
            batch.done(counts)
            log("batch_done", label=batch.label, **{k: counts[k] for k in totals})
    except adapters.SourceError as exc:
        raise Stop(5, "FAILED: the source could not be read: %s." % exc,
                   "fix the file or the source as the line says; a file that keeps failing moves to "
                   "'Needs a look' after three runs.")
    notes = getattr(adapter, "notes", [])
    if not nbatch:
        tail = (" (%s)" % "; ".join(notes)) if notes else ""
        return 0, "UP TO DATE: nothing new to copy into '%s'%s." % (table_name, tail), None
    words = "%d new, %d changed, %d unchanged, %d marked not in %s" % (
        totals["created"], totals["updated"], totals["unchanged"], totals["marked_gone"], cfg["software"])
    if totals["errors"] or totals["skipped"] or problems_all:
        line = "FAILED: copied into '%s' from %s (%s), but %d row(s) went to Error and %d were not copied%s." % (
            table_name, ", ".join(labels), words, totals["errors"], totals["skipped"],
            (": " + "; ".join(problems_all)) if problems_all else "")
        return 6, line, ("open '%s' in Lark, filter Sync Status = Error, and read each row's Sync Note; fix the "
                         "record in %s (or add the missing option in Lark), then run again." % (table_name, cfg["software"]))
    if not (totals["created"] or totals["updated"] or totals["marked_gone"]):
        return 0, "UP TO DATE: '%s' already matches %s (%s)." % (table_name, ", ".join(labels), words), None
    return 0, "COPIED: '%s' from %s: %s; every written row read back." % (table_name, ", ".join(labels), words), None


def guard_paths(cfg, include_self=True):
    paths = [cfg["home"], cfg.get("schema_path") or SCHEMA_PATH, sys.executable,
             cfg.get("log_dir") or "~/Library/Logs/breakthrough-company-os"] + list(cfg["lark_cmd"])
    if cfg.get("files"):
        paths += [cfg["files"]["drop"], cfg["files"]["copied"], cfg["files"]["needs_look"]]
    if include_self:
        paths.append(os.path.abspath(__file__))
    for p in paths:
        if p and os.sep in p:
            hit = protected_part(p)
            if hit:
                raise Stop(2, "FAILED: %s is inside %s, which a schedule cannot open." % (p, hit),
                           "move it outside ~/Documents, ~/Desktop and ~/Downloads, configure again, and run "
                           "prepare-schedule again.")


def verb_run(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    log = Log(cfg)
    if args.scheduled:
        guard_paths(cfg)
    lock = open(os.path.join(home, "run.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EAGAIN, errno.EACCES):
            return 0, "SKIPPED: another run of '%s' is busy." % cfg["name"], None
        raise
    log("run_start", scheduled=bool(args.scheduled), verb=args.verb)
    try:
        code, line, nxt = do_run(cfg, args, log)
    except Stop as stop:
        code, line, nxt = stop.code, stop.line, stop.nxt
    log("run_end", exit=code)
    if args.verb == "run":
        save_status(cfg, code, line, nxt)
    return code, line, nxt


# [configure, status, prepare-schedule]

def verb_configure(args):
    name = " ".join(args.name.split())
    home = os.path.abspath(os.path.expanduser(args.home or default_home(name)))
    with open(args.registry_state) as fh:
        st = json.load(fh)
    if not st.get("complete", True) or "machine" not in st.get("tables", {}):
        return 2, "FAILED: the registry in %s is not finished or has no Machine Registry yet." % args.registry_state, \
            "the Chief runs registry.py add-registry machine first."
    if not re.match(r"^cli_[0-9a-z]+$", args.app_id or ""):
        return 2, "FAILED: --app-id is the App ID (cli_...), never the App Secret.", "pass the App ID."
    pairs = {}
    for p in args.column or []:
        if "=" not in p:
            return 2, "FAILED: --column is '<source column>=<Mirror column>', got %r." % p, "fix that pair."
        src, col = (x.strip() for x in p.split("=", 1))
        pairs[src] = col
    if not pairs:
        return 2, "FAILED: give at least one --column pair.", "name the columns to copy."
    formats = {}
    for p in args.date_format or []:
        col, fmt = (x.strip() for x in p.split("=", 1))
        formats.setdefault(col, []).append(fmt)
    lark_cmd = args.lark_cmd or ([args.node_bin or shutil.which("node") or "/usr/local/bin/node",
                                  args.lark_bin or shutil.which("lark-cli") or "lark-cli"])
    lark_cmd = [os.path.abspath(os.path.expanduser(x)) if os.sep in x else x for x in lark_cmd]
    rule = keychain_rule(args.schema_path)
    service, account = keychain_item(name, rule)
    cfg = {"name": name, "slug": slug_of(name, rule), "software": args.software or name.rsplit(" pipe", 1)[0],
           "route": args.route, "data_hub": st["data_hub_base"]["token"], "table_id": args.table_id,
           "registry": {"base": st["registry_base"]["token"], "info_table": st["tables"]["info"],
                        "table_table": st["tables"]["table"], "machine_table": st["tables"]["machine"]},
           "auth": {"app_id": args.app_id, "keychain_service": service, "keychain_account": account},
           "schedule_minutes": args.schedule_minutes, "lark_cmd": lark_cmd}
    if args.route in ("manual-export", "auto-export"):
        root = os.path.expanduser(args.drop_root or "~/Breakthrough Pipes/%s" % name)
        cfg["files"] = {"drop": os.path.join(root, "Drop exports here"), "copied": os.path.join(root, "Copied"),
                        "needs_look": os.path.join(root, "Needs a look"), "settle_seconds": args.settle_seconds}
    else:
        if not (args.source_base and args.source_table and args.source_app_id):
            return 2, "FAILED: route api (lark-base) needs --source-base, --source-table and --source-app-id.", \
                "give the source table and the source app's App ID."
        cfg["source"] = {"adapter": "lark-base", "base": args.source_base, "table": args.source_table,
                         "auth": dict(zip(("keychain_service", "keychain_account"),
                                          keychain_item(name, rule, source=True)), app_id=args.source_app_id)}
    for key in ("log_dir", "token_url", "security_bin", "retry_sleep", "schema_path"):
        if getattr(args, key, None) is not None:
            cfg[key] = getattr(args, key)
    for p in [home] + ([cfg["files"]["drop"]] if cfg.get("files") else []):
        hit = protected_part(p)
        if hit:
            return 2, "FAILED: %s is inside %s, which a schedule cannot open." % (p, hit), \
                "choose a place outside ~/Documents, ~/Desktop and ~/Downloads."
    os.makedirs(home, exist_ok=True)
    if cfg.get("files"):
        for k in ("drop", "copied"):
            os.makedirs(cfg["files"][k], exist_ok=True)
    write_json(config_path(home), cfg)
    write_json(os.path.join(home, "mapping.json"),
               {"source_ref": args.source_ref, "columns": pairs, "formats": formats})
    where = (" Drop exports into: %s" % cfg["files"]["drop"]) if cfg.get("files") else ""
    return 0, "CONFIGURED: '%s' in %s.%s" % (name, home, where), \
        "python3 pipe.py check --home %s" % shlex.quote(home)


def verb_status(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    st = read_status(home)
    if not st.get("last_run"):
        return 5, "NO RUN YET: this Pipe has not run.", "python3 pipe.py run --home %s" % shlex.quote(home)
    lr = st["last_run"]
    print("Last run: %s, exit %s: %s" % (lr["at"], lr["exit"], lr["line"]))
    print("Last good run: %s" % st.get("last_good", "never"))
    lf = st.get("last_failed")
    if lr["exit"] not in (0,) and lf:
        return 1, "LAST RUN FAILED at %s." % lf["at"], lf.get("next")
    return 0, "OK", None


def plist_for(cfg, python):
    home = cfg["home"]
    log_dir = os.path.expanduser(cfg.get("log_dir") or "~/Library/Logs/breakthrough-company-os")
    path_dirs = []
    for x in list(cfg["lark_cmd"]) + [python]:
        if os.sep in x and os.path.dirname(x) not in path_dirs:
            path_dirs.append(os.path.dirname(x))
    p = {"Label": "com.breakthrough-company-os.pipe.%s" % cfg["slug"],
         "ProgramArguments": [python, os.path.join(home, "code", "pipe.py"), "run", "--home", home, "--scheduled"],
         "WorkingDirectory": home,
         "StandardOutPath": os.path.join(log_dir, "%s.launchd.log" % cfg["slug"]),
         "StandardErrorPath": os.path.join(log_dir, "%s.launchd.log" % cfg["slug"]),
         "RunAtLoad": True, "ThrottleInterval": 60,
         "StartInterval": max(15, int(cfg.get("schedule_minutes") or 60)) * 60,
         "EnvironmentVariables": {"PATH": ":".join(path_dirs + ["/usr/bin", "/bin"])}}
    if cfg.get("files"):
        p["WatchPaths"] = [cfg["files"]["drop"]]
    return p


def write_launch_files(home, cfg, python):
    """The parts of an install made from this computer's config: the config without the skill's schema path,
    and the plist. prepare-schedule and apply-code both write them here."""
    cfg_on_disk = json.load(open(config_path(home)))
    cfg_on_disk.pop("schema_path", None)  # the scheduled copy reads the schema beside it
    write_json(config_path(home), cfg_on_disk)
    os.makedirs(os.path.expanduser(cfg.get("log_dir") or "~/Library/Logs/breakthrough-company-os"), exist_ok=True)
    plist = plist_for(cfg, python)
    ppath = os.path.join(home, "%s.plist" % plist["Label"])
    with open(ppath, "wb") as fh:
        plistlib.dump(plist, fh)
    return ppath, plist


def machine(home):
    """What apply-code needs to know about this Pipe."""
    m = mc()
    cfg = load_config(home)
    label = "com.breakthrough-company-os.pipe.%s" % cfg["slug"]
    old = m.read_plist(os.path.join(home, "%s.plist" % label)) or {}
    python = (old.get("ProgramArguments") or ["/usr/bin/python3"])[0]

    def lock():
        fh = open(os.path.join(home, "run.lock"), "w")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            fh.close()
            return None
    return {"home": home, "name": cfg["name"], "kind": "pipe", "labels": [label], "daemon": False,
            "plan": code_plan(), "busy": lambda: None, "lock": lock,
            "regenerate": lambda: write_launch_files(home, cfg, python),
            "check": [sys.executable, os.path.abspath(__file__), "check", "--home", home],
            "proof_extra": [("one run by hand, as the schedule runs it",
                             [python, os.path.join(home, "code", "pipe.py"), "run", "--home", home, "--scheduled"])],
            "check_note": "it reads the source and the Mirror table and writes nothing; then one run copies what is new, "
                          "as the schedule would.",
            "log_file": None}


def verb_prepare(args):
    home = os.path.abspath(os.path.expanduser(args.home))
    cfg = load_config(home)
    python = os.path.abspath(args.python or "/usr/bin/python3")
    guard_paths(dict(cfg, schema_path=os.path.join(home, "code", "registry-schema.json")), include_self=False)
    for p in (home, python):
        if protected_part(p):
            return 2, "FAILED: %s is inside a folder a schedule cannot open." % p, "choose another place."
    code = os.path.join(home, "code")
    mc().write_plan(code_plan(), code)
    ppath, plist = write_launch_files(home, cfg, python)
    agents = "~/Library/LaunchAgents/%s.plist" % plist["Label"]
    print("Prepared, loaded nothing. In this order:")
    print("  1. run once by hand:  %s %s run --home %s --scheduled" % (
        python, shlex.quote(os.path.join(code, "pipe.py")), shlex.quote(home)))
    print("  2. cp %s %s" % (shlex.quote(ppath), agents))
    print("     launchctl bootstrap gui/$(id -u) %s" % agents)
    print("  3. watch %s for the first scheduled line" % os.path.join(
        os.path.expanduser(cfg.get("log_dir") or "~/Library/Logs/breakthrough-company-os"), "%s.log" % cfg["slug"]))
    print("  4. the daily backup: if this computer has none yet, my-second-brain's backup.py prepare-schedule")
    return 0, "PREPARED: %s" % ppath, None


def main(argv=None):
    ap = argparse.ArgumentParser(description="One Pipe: copies records into a Mirror table of the Data Hub.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("configure")
    p.add_argument("--home")
    p.add_argument("--name", required=True)
    p.add_argument("--software", help="the software's name, as the Sync Note says it (default: the name before ' pipe')")
    p.add_argument("--registry-state", required=True)
    p.add_argument("--table-id", required=True)
    p.add_argument("--route", required=True, choices=["api", "auto-export", "manual-export"])
    p.add_argument("--app-id", required=True)
    p.add_argument("--schedule-minutes", type=int, default=60)
    p.add_argument("--source-ref", required=True, help="the source column holding the software's own number")
    p.add_argument("--column", action="append", help="<source column>=<Mirror column>")
    p.add_argument("--date-format", action="append", help="<Mirror column>=<strptime format>, e.g. Order Date=%%d/%%m/%%Y")
    p.add_argument("--drop-root")
    p.add_argument("--settle-seconds", type=int, default=120)
    p.add_argument("--source-base")
    p.add_argument("--source-table")
    p.add_argument("--source-app-id")
    p.add_argument("--lark-bin")
    p.add_argument("--node-bin")
    p.add_argument("--lark-cmd", nargs="+", help=argparse.SUPPRESS)
    p.add_argument("--log-dir", help=argparse.SUPPRESS)
    p.add_argument("--token-url", help=argparse.SUPPRESS)
    p.add_argument("--security-bin", help=argparse.SUPPRESS)
    p.add_argument("--retry-sleep", type=float, help=argparse.SUPPRESS)
    p.add_argument("--schema-path", help=argparse.SUPPRESS)
    for verb in ("check", "run", "status", "prepare-schedule"):
        q = sub.add_parser(verb)
        q.add_argument("--home", required=True)
        if verb == "run":
            q.add_argument("--scheduled", action="store_true")
        if verb == "prepare-schedule":
            q.add_argument("--python")
    if mc():
        mc().add_verbs(sub)
    args = ap.parse_args(argv)
    if args.verb != "run":
        args.scheduled = False
    if args.verb in ("code-status", "apply-code"):
        return mc().run_verb(args, HERE, os.path.abspath(os.path.expanduser(args.home)), "pipe.py",
                             lambda home: machine(home), Stop)
    try:
        if args.verb == "configure":
            code, line, nxt = verb_configure(args)
        elif args.verb in ("check", "run"):
            code, line, nxt = verb_run(args)
        elif args.verb == "status":
            code, line, nxt = verb_status(args)
        else:
            code, line, nxt = verb_prepare(args)
    except Stop as stop:
        code, line, nxt = stop.code, stop.line, stop.nxt
    print(line)
    if nxt:
        print("Next: %s" % nxt)
    if mc() and getattr(args, "home", None):
        mc().tail(args, HERE, os.path.abspath(os.path.expanduser(args.home)), code_plan, ("check",))
    return code


if __name__ == "__main__":
    sys.exit(main())
