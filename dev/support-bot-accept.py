#!/usr/bin/env python3
"""Acceptance for the Support bot (build step 19): scripts/support-bot/.

    python3 dev/support-bot-accept.py

Offline only: Lark is dev/fixtures/watcher/fake-lark-cli.py and the Keychain is
dev/fixtures/watcher/fake-security.sh, in a throwaway folder that stands in for HOME. No real tenant,
no lark-cli profile, no launchctl, nothing written outside the temp folder. The test values are
obviously fake (cli_TEST..., SECRET-TEST-...).

Parts
    U  the pure rules (dev/fixtures/support-bot/unit.mjs): the 80% line, alerts, who is told, words
    C  support_bot.py configure, check, prepare-schedule, status, remove
    T  a problem report from a private chat: the card, the press, one Requests row, the Super Admin told
    P  Requests: a new System problem told to the Super Admin with a link only; the asker told on close
    H  Machine Health: usage at 80%, stopped machines and problems raised once, closed when they clear
    G  the daily digest of open knowledge CRs to each page author
    S  what it never does: no words in the log, writes only to Requests, catch-up, restart, parking
"""
import hashlib
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "breakthrough-company-os")
SCRIPTS = os.path.join(SKILL, "scripts")
BOT = os.path.join(SCRIPTS, "support-bot")
DAEMON = os.path.join(BOT, "daemon")
SHARED = os.path.join(SCRIPTS, "shared")
SCHEMA = os.path.join(SCRIPTS, "pipe", "registry-schema.json")
FIX = os.path.join(ROOT, "dev", "fixtures")
FAKE_LARK = os.path.join(FIX, "watcher", "fake-lark-cli.py")
FAKE_SEC = os.path.join(FIX, "watcher", "fake-security.sh")
NODE = shutil.which("node") or "/usr/local/bin/node"

APP = "cli_TESTsupport1"
MACHINE = "Office Mac"
NAME = "Support bot"
ACCOUNT = "support-bot-support-bot"
SECRET = "SECRET-TEST-not-a-real-secret-77"
OPS_URL = "https://acme.larksuite.com/base/bscOpsTEST"
# open_id, chat with the bot, union_id, name
PEOPLE = {"alex": ("ou_alex", "oc_alex", "on_alex", "Alex"), "sa": ("ou_sa", "oc_sa", "on_sa", "Mei"),
          "ali": ("ou_ali", "oc_ali", "on_ali", "Ali"), "hod": ("ou_hod", "oc_hod", "on_hod", "Hana"),
          "bo": ("ou_bo", "oc_bo", "on_bo", "Bo"), "zed": ("ou_zed", "oc_zed", "on_zed", "Zed")}
TICKET_WORDS = "CANARY-TICKET-the order bot keeps saying 9f2e"
TICKET_MORE = "CANARY-SECOND-LINE-it started at noon 31ab"
GATE_WORDS = "CANARY-GATE-REPORT-c77d"
KCR_WORDS = "CANARY-KCR-please fix the price page 5e1a"
TIMING = {"TICK_MS": 120, "REQUESTS_EACH_MS": 0, "HEALTH_EACH_MS": 0, "REGISTRY_EACH_MS": 10 ** 12, "ROSTER_MISS_GAP_MS": 0,
          "STREAM_DELAY_MS": 50, "BACKOFF_MS": 20, "RESPAWN_BASE_MS": 100, "CALL_TIMEOUT_MS": 8000, "PARK_RECHECK_MS": 10 ** 9,
          "CATCH_UP_BACK_MS": 60_000}

RESULTS = []


def check(cid, what, cond, detail=""):
    RESULTS.append((cid, what, bool(cond)))
    print("%s %s %s%s" % ("PASS" if cond else "FAIL", cid, what, "" if cond else ": %s" % str(detail)[:600]))
    sys.stdout.flush()
    return bool(cond)


def two_lark_copies(e, cid):
    """A Mac with two lark-cli copies: a system-wide one beside node (nodejs.org's /usr/local/bin) and the
    configured one. A bare `lark-cli` on the configured PATH must be the configured one."""
    decoy = os.path.join(e.tmp, "decoy-system-bin")
    os.makedirs(decoy)
    os.symlink(NODE, os.path.join(decoy, "node"))
    with open(os.path.join(decoy, "lark-cli"), "w") as fh:
        fh.write("#!/bin/sh\necho DECOY-LARK-CLI\nexit 97\n")
    os.chmod(os.path.join(decoy, "lark-cli"), 0o755)
    two, short = os.path.join(e.tmp, "two-copies-home"), tempfile.mkdtemp(prefix="2l", dir="/tmp")
    try:
        code, out = e.configure("--home", two, "--node-bin", os.path.join(decoy, "node"), "--lark-config-dir", short)
        path = json.load(open(os.path.join(two, "config.json"))).get("path", "") if code == 0 else ""
    finally:
        shutil.rmtree(short, ignore_errors=True)
    found = subprocess.run(["/bin/zsh", "-f", "-c", "command -v lark-cli"], env={"PATH": path}, capture_output=True, text=True).stdout.strip()
    check(cid, "with a second lark-cli beside node, a bare lark-cli on the configured PATH is the configured one",
          code == 0 and found == os.path.join(e.bin, "lark-cli"), (out[-300:], path, found))


def wait(pred, timeout=15.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = pred()
        except Exception:  # noqa: BLE001  a half-written state file reads as not yet
            v = None
        if v:
            return v
        time.sleep(step)
    return None


def jload(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def jsave(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def local_ms(y, mo, d, h, mi):
    return int(time.mktime((y, mo, d, h, mi, 0, 0, 0, -1)) * 1000)


class Env:
    def __init__(self, tmp):
        self.tmp = tmp
        self.home_dir = os.path.join(tmp, "Users", "tester")
        self.home = os.path.join(self.home_dir, "Library", "Application Support", "breakthrough-company-os", "support-bot")
        self.bin = os.path.join(tmp, "bin")
        self.lark_dir = os.path.join(tmp, "fake-lark")
        self.clock = os.path.join(tmp, "clock")
        self.sec_log = os.path.join(tmp, "security.log")
        self.token_file = os.path.join(tmp, "token.json")
        self.state_file = os.path.join(tmp, "registry-state.json")
        self.logfile = os.path.join(self.home_dir, "Library", "Logs", "breakthrough-company-os", "support-bot.log")
        self.daemon_out = os.path.join(tmp, "daemon.out")
        # lark-cli's folder holds the event bus socket, and macOS caps a socket path at 104 bytes:
        # a short folder of its own, as the Watcher's suite does; removed at the end.
        self.lark_cfg = tempfile.mkdtemp(prefix="sl", dir="/tmp")
        for d in (self.home_dir, self.bin, self.lark_dir):
            os.makedirs(d, exist_ok=True)
        os.symlink(NODE, os.path.join(self.bin, "node"))
        os.symlink(FAKE_LARK, os.path.join(self.bin, "lark-cli"))
        os.symlink(FAKE_SEC, os.path.join(self.bin, "security"))
        jsave(self.token_file, {"code": 0, "tenant_access_token": "t-TEST-not-a-token", "expire": 7200})
        self.now_ms = local_ms(2026, 11, 19, 8, 0)
        self.set_clock(self.now_ms)
        self.n = 0
        self.proc = None
        self.secrets = "%s=%s" % (ACCOUNT, SECRET)
        jsave(self.state_file, {
            "registry_base": {"token": "reg"}, "data_hub_base": {"token": "hub"}, "complete": True,
            "tables": {"info": "tInfo", "table": "tTable", "machine": "tMachine", "brain": "tBrain", "staff": "tStaff"},
            "operations_base": {"token": "ops", "name": "ZZ Operations", "url": OPS_URL},
            "operations_tables": {"requests": "tReq", "health": "tHealth"}})

    # [time]
    def set_clock(self, ms):
        self.now_ms = int(ms)
        with open(self.clock, "w") as fh:
            fh.write(str(self.now_ms))

    def advance(self, **kw):
        self.set_clock(self.now_ms + int(kw.get("hours", 0) * 3600_000 + kw.get("minutes", 0) * 60_000 + kw.get("seconds", 0) * 1000))

    # [the fake Lark's files]
    def lark(self, name, default=None):
        return jload(os.path.join(self.lark_dir, name), default)

    def lark_save(self, name, data):
        jsave(os.path.join(self.lark_dir, name), data)

    def lines(self, name):
        try:
            return [json.loads(ln) for ln in open(os.path.join(self.lark_dir, name)) if ln.strip()]
        except OSError:
            return []

    def tables(self):
        return self.lark("tables.json", {}) or {}

    def table(self, tid):
        return self.tables().get(tid, {})

    def put_rows(self, tid, rows):
        t = self.tables()
        t.setdefault(tid, {}).update(rows)
        self.lark_save("tables.json", t)

    def set_row(self, tid, rid, **fields):
        t = self.tables()
        t.setdefault(tid, {}).setdefault(rid, {}).update(fields)
        self.lark_save("tables.json", t)

    def sends(self):
        """Every message the app sent: {to, chat, text, card}. A card's text is its body as the fake keeps it (step 23
        round 5, P23: a notice that links into the Operations Base goes as a card)."""
        out = []
        cards = ((self.lark("db.json", {}) or {}).get("cards") or {})
        for c in self.lines("calls.jsonl"):
            a = c["argv"]
            v = lambda f: a[a.index(f) + 1] if f in a else None  # noqa: E731
            if a[:2] == ["im", "+messages-send"] and "--markdown" in a:
                out.append({"to": v("--user-id"), "chat": v("--chat-id"), "text": v("--markdown"), "card": False})
            elif a[:2] == ["im", "+messages-send"] and v("--msg-type") == "interactive":
                try:
                    cid = json.loads(v("--content") or "{}").get("data", {}).get("card_id")
                except ValueError:
                    cid = None
                body = json.dumps((cards.get(cid) or {}).get("data") or {}, ensure_ascii=False)
                els = re.findall(r'"content": "((?:[^"\\]|\\.)*)"', body)
                text = "\n".join(json.loads('"%s"' % x) for x in els) if els else body
                out.append({"to": v("--user-id"), "chat": v("--chat-id"), "text": text, "card": True})
        return out

    def dm_cards(self, open_id):
        return [s for s in self.sends() if s["to"] == open_id and s["card"]]

    def dms(self, open_id):
        return [s["text"] for s in self.sends() if s["to"] == open_id]

    def chat_texts(self, chat):
        return [s["text"] for s in self.sends() if s["chat"] == chat and not s["card"]]

    def cards_to(self, chat):
        db = self.lark("db.json", {}) or {}
        return [m for m in (db.get("messages") or {}).values() if m.get("chat_id") == chat and m.get("message_type") == "interactive"]

    def card(self, card_id):
        return ((self.lark("db.json", {}) or {}).get("cards", {}).get(card_id) or {})

    def writes(self):
        return self.lines("writes.jsonl")

    # [programs]
    def env(self, **extra):
        e = {"HOME": self.home_dir, "PATH": "%s:/usr/bin:/bin" % self.bin, "USER": "tester", "LOGNAME": "tester", "SHELL": "/bin/zsh",
             "LANG": "en_US.UTF-8", "FAKE_LARK_DIR": self.lark_dir, "FAKE_SECRETS": self.secrets, "FAKE_DATA_HUB": "hub",
             "FAKE_APP_CREATE_BASES": "ops", "FAKE_SECURITY_LOG": self.sec_log, "RP_CLOCK_FILE": self.clock}
        e.update(extra)
        return e

    def sb(self, *args, timeout=90):
        p = subprocess.run([sys.executable, os.path.join(BOT, "support_bot.py")] + list(args), capture_output=True, text=True,
                           env=self.env(), timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout + p.stderr

    def configure(self, *extra, state=None, app=APP):
        return self.sb("configure", "--home", self.home, "--machine", MACHINE, "--app-id", app, "--registry-state", state or self.state_file,
                       "--lang", "en", "--node-bin", os.path.join(self.bin, "node"), "--lark-bin", os.path.join(self.bin, "lark-cli"),
                       "--security-bin", os.path.join(self.bin, "security"), "--token-url", "file://" + self.token_file,
                       "--log-dir", os.path.dirname(self.logfile), "--lark-config-dir", self.lark_cfg,
                       "--timing", json.dumps(TIMING),
                       "--test-env", json.dumps({"FAKE_LARK_DIR": self.lark_dir, "FAKE_DATA_HUB": "hub", "FAKE_APP_CREATE_BASES": "ops",
                                                 "RP_CLOCK_FILE": self.clock}), *extra)

    def cfg(self):
        return jload(os.path.join(self.home, "config.json"), {})

    def inject(self, key, ev):
        d = os.path.join(self.lark_dir, "inject", key)
        os.makedirs(d, exist_ok=True)
        self.n += 1
        tmp = os.path.join(d, ".%06d.tmp" % self.n)
        with open(tmp, "w") as fh:
            json.dump(ev, fh)
        os.replace(tmp, os.path.join(d, "%06d.json" % self.n))

    def message(self, who, text, chat_type="p2p", mtype="text", chat=None, union=False):
        self.n += 1
        mid = "om_in_%d" % self.n
        oid, ochat, on, _name = PEOPLE[who]
        sender = {"open_id": oid, "union_id": on} if union else oid
        self.inject("im.message.receive_v1", {"type": "im.message.receive_v1", "event_id": "ev_%d" % self.n, "message_id": mid,
                                              "chat_id": chat or ochat, "chat_type": chat_type, "message_type": mtype, "content": text,
                                              "sender_id": sender, "sender_type": "user", "create_time": str(self.now_ms)})
        return mid

    def press(self, ticket, action, who, event_id=None, message=None):
        self.n += 1
        ev = {"type": "card.action.trigger", "event_id": event_id or "tap_%d" % self.n, "operator_id": PEOPLE[who][0],
              "chat_id": PEOPLE[who][1], "message_id": message or ticket.get("messageId"), "action_tag": "button",
              "action_value": json.dumps({"t": ticket["id"], "a": action})}
        self.inject("card.action.trigger", ev)
        return ev

    def tickets(self):
        return (jload(os.path.join(self.home, "state", "tickets.json"), {}) or {}).get("tickets", {})

    def ticket_of(self, who, state=None):
        ts = [t for t in self.tickets().values() if t["from"] == PEOPLE[who][0] and (state is None or t["state"] == state)]
        ts.sort(key=lambda t: t["at"])
        return ts[-1] if ts else None

    def watch(self):
        return jload(os.path.join(self.home, "state", "watch.json"), {}) or {}

    def status(self):
        return jload(os.path.join(self.home, "state", "status.json"), {}) or {}

    def log(self):
        try:
            return open(self.logfile).read()
        except OSError:
            return ""

    def ticks(self, n=3):
        """Wait for n more ticks (the heartbeat is rewritten every tick)."""
        hb = os.path.join(self.home, "state", "heartbeat.json")
        for _ in range(n):
            before = os.path.getmtime(hb) if os.path.exists(hb) else 0
            wait(lambda: os.path.exists(hb) and os.path.getmtime(hb) > before, 10, 0.02)

    def start(self):
        self.proc = subprocess.Popen([NODE, "--disable-warning=ExperimentalWarning", os.path.join(self.home, "code", "support-bot.mjs"),
                                      "--home", self.home], env=self.env(), stdin=subprocess.DEVNULL,
                                     stdout=open(self.daemon_out, "a"), stderr=subprocess.STDOUT, start_new_session=True)
        return wait(lambda: self.status().get("pid") == self.proc.pid and self.status().get("state") in ("running", "parked"), 20)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait(5)
        time.sleep(0.3)

    def kill(self):
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(5)
        time.sleep(0.3)


def schema():
    return json.load(open(SCHEMA))


def seed(e):
    s = schema()
    staff = {}
    for i, (slug, role, sa, status) in enumerate((("alex", "Founder", False, "Active"), ("sa", "Lead", True, "Active"), ("ali", "Staff", False, "Active"),
                                                   ("hod", "HOD", False, "Active"), ("bo", "Staff", False, "Left"))):
        oid, _c, on, name = PEOPLE[slug]
        staff["recS%d" % i] = {"Name": name, "Person": [{"id": oid}], "Union ID": on, "Role": [role], "Super Admin": sa, "Status": [status]}
    e.put_rows("tInfo", {"recI": {"Schema version": s["schema_version"], "Data Hub base": "hub"}})
    e.put_rows("tMachine", {"recM1": {"Name": NAME, "Kind": ["Support bot"], "Machine": MACHINE, "Actions": ""},
                            "recM2": {"Name": "Sales gate bot", "Kind": ["Gate bot"], "Chat": "oc_sales", "Actions": "reports"}})
    e.put_rows("tTable", {"recT1": {"Table": "Orders", "Table ID": "tOrders", "Role": ["Source"]}})
    e.put_rows("tStaff", staff)
    e.put_rows("tReq", {})
    e.put_rows("tHealth", {})
    e.put_rows("tOrders", {"recO1": {"Customer": "Hub row"}})
    fields = {"tReq": [{"field_name": f["name"], "type": f["lark"]["type"]} for f in s["operations_tables"]["requests"]["fields"]],
              "tHealth": [{"field_name": f["name"], "type": f["lark"]["type"]} for f in s["operations_tables"]["health"]["fields"]]}
    e.lark_save("fields.json", fields)


def req_rows(e, **match):
    out = []
    for rid, f in e.table("tReq").items():
        if all((f.get(k) == v) or (isinstance(f.get(k), list) and v in f.get(k)) for k, v in match.items()):
            out.append((rid, f))
    return out


def text_of(v):
    if isinstance(v, list):
        return ",".join(text_of(x) for x in v)
    if isinstance(v, dict):
        return str(v.get("text") or v.get("name") or v.get("id") or "")
    return "" if v is None else str(v)


# [U]

def part_u():
    p = subprocess.run([NODE, os.path.join(FIX, "support-bot", "unit.mjs"), DAEMON], capture_output=True, text=True, timeout=120)
    lines = p.stdout.splitlines()
    for ln in lines:
        if ln.startswith("FAIL"):
            print(ln)
    count = next((int(ln.split()[1]) for ln in lines if ln.startswith("COUNT")), 0)
    check("U1", "%d unit checks of the pure rules pass (the 80%% line, alerts, who is told, the digest, words)" % count,
          p.returncode == 0 and count >= 30, p.stderr[-600:])


# [C]

def part_c(e):
    s = schema()
    sys.path.insert(0, BOT)
    rc, out = e.configure(app="SECRET-looks-like-a-secret")
    check("C1", "configure refuses an --app-id that is not an App ID, before anything is written",
          rc == 2 and "never the App Secret" in out and not os.path.exists(os.path.join(e.home, "config.json")), out)
    bare = os.path.join(e.tmp, "state-no-ops.json")
    st = jload(e.state_file)
    jsave(bare, {k: v for k, v in st.items() if not k.startswith("operations")})
    rc, out = e.configure(state=bare)
    check("C2", "configure refuses a state file with no Operations Base, and says to run org.py add-operations",
          rc == 2 and "add-operations" in out and not os.path.exists(os.path.join(e.home, "config.json")), out)
    rc, out = e.configure()
    cfg = e.cfg()
    check("C3", "configure writes the config: the Keychain item from support_bot_keychain, the Operations ids and URL, no secret",
          rc == 0 and cfg.get("keychain_account") == ACCOUNT and cfg.get("keychain_service") == s["support_bot_keychain"]["service"]
          and cfg.get("operations") == {"base": "ops", "requests": "tReq", "health": "tHealth", "url": OPS_URL}
          and cfg.get("name") == NAME and cfg.get("machine") == MACHINE and SECRET not in json.dumps(cfg) and SECRET not in out
          and "security add-generic-password -U -s breakthrough-company-os -a %s -w" % ACCOUNT in out, out)
    two_lark_copies(e, "C3")
    import importlib.util
    spec = importlib.util.spec_from_file_location("support_bot", os.path.join(BOT, "support_bot.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ex = s["support_bot_keychain"]["examples"]
    got = {n: mod.keychain_item(n, s)[1] for n in ex}
    check("C4", "the Keychain account follows the schema's own examples (ASCII and Chinese names)", got == ex, got)
    # local_status.py and dashboard.py are read-only tools a person runs from the skill, never a machine's code
    shared_now = sorted(f for f in os.listdir(SHARED) if f != "README.md" and os.path.isfile(os.path.join(SHARED, f))
                        and not f.startswith(".") and f not in ("local_status.py", "local_code.py", "dashboard.py", "machine_code.py"))
    check("C5", "the install copies every file of scripts/shared (shared/README.md: each machine copies them all)",
          sorted(mod.SHARED_FILES) == shared_now, (sorted(mod.SHARED_FILES), shared_now))
    check("C6", "every daemon file it copies exists, and support_bot.py takes only names remote_port.py still defines",
          all(os.path.exists(os.path.join(DAEMON, f)) for f in mod.DAEMON_FILES)
          and all(hasattr(mod.rp, n) for n in mod.FROM_REMOTE_PORT), mod.DAEMON_FILES)

    e.secrets = ""
    rc, out = e.sb("check", "--home", e.home)
    check("C7", "check with no key item stops with the Terminal line to type it, and reads no secret",
          rc == 2 and "security add-generic-password -U -s breakthrough-company-os -a %s -w" % ACCOUNT in out
          and "w=1" not in (open(e.sec_log).read() if os.path.exists(e.sec_log) else ""), out)
    e.secrets = "%s=%s" % (ACCOUNT, SECRET)

    def bad_check(cid, what, mutate, restore, code, words):
        mutate()
        rc, out = e.sb("check", "--home", e.home)
        restore()
        return check(cid, what, rc == code and words in out and "Next:" in out and SECRET not in out, out)
    staff = e.table("tStaff")
    bad_check("C8", "check refuses two Super Admins (the contract keeps exactly one)",
              lambda: e.set_row("tStaff", "recS0", **{"Super Admin": True}), lambda: e.set_row("tStaff", "recS0", **{"Super Admin": False}),
              2, "exactly one")
    bad_check("C9", "check refuses when the Machine Registry row is another Kind",
              lambda: e.set_row("tMachine", "recM1", Kind=["Gate bot"]), lambda: e.set_row("tMachine", "recM1", Kind=["Support bot"]),
              2, "not a Support bot")
    bad_check("C10", "check refuses a registry at another schema version (exit 4)",
              lambda: e.set_row("tInfo", "recI", **{"Schema version": s["schema_version"] + 1}),
              lambda: e.set_row("tInfo", "recI", **{"Schema version": s["schema_version"]}), 4, "schema")
    fields = e.lark("fields.json")
    bad_check("C11", "check refuses a Requests table without a column the schema names",
              lambda: e.lark_save("fields.json", dict(fields, tReq=[f for f in fields["tReq"] if f["field_name"] != "Ref"])),
              lambda: e.lark_save("fields.json", fields), 2, "no column Ref")
    bad_check("C12", "check refuses a removed Machine Registry row",
              lambda: e.set_row("tMachine", "recM1", **{"Removed on": "2026-11-01"}),
              lambda: e.set_row("tMachine", "recM1", **{"Removed on": ""}), 2, "removed")
    rc, out = e.sb("prepare-schedule", "--home", e.home)
    check("C13", "prepare-schedule refuses before check has passed", rc == 2 and "check" in out, out)
    rc, out = e.sb("check", "--home", e.home)
    check("C14", "check passes: key there, own row live, one Super Admin and a Chief, both Operations tables readable with every column",
          rc == 0 and "CHECKED" in out and "Mei" in out and "Alex" in out and SECRET not in out
          and os.path.exists(os.path.join(e.home, "state", "check-passed.json")), out)
    check("C15", "the app's key is read once with -w and never printed",
          "w=1" in (open(e.sec_log).read() if os.path.exists(e.sec_log) else "") and SECRET not in out)
    # Pre-release S4: the app's own tenant scopes against the Support list, read from Lark's own list of the app's
    # scopes (GET /open-apis/application/v6/scopes, --as bot), never `auth scopes` (refused with outside credentials).
    check("S4a", "S4: Lark refuses the app's scope list: check says 'not checked' with Lark's reason, says how to compare by hand, and still passes",
          rc == 0 and "App permissions: not checked: Lark did not answer the app's scope list" in out and "--for support" in out
          and "exactly the support list" not in out, out[-400:])
    sc_calls = [c["argv"] for c in e.lines("calls.jsonl") if "scopes" in " ".join(c.get("argv", []))]
    check("S4b", "S4: the scope read is `api GET /open-apis/application/v6/scopes` as the app (--as bot); `auth scopes` is never called",
          sc_calls and all(a[:3] == ["api", "GET", "/open-apis/application/v6/scopes"] and a[-2:] == ["--as", "bot"] for a in sc_calls), sc_calls)
    sup = json.load(open(os.path.join(SCRIPTS, "pipe", "registry-schema.json")))["support_bot_scopes"]["app"]
    jsave(os.path.join(e.lark_dir, "app_scopes.json"), {"tenant": sup + ["im:chat:create"], "user": ["offline_access"]})
    rc, out8 = e.sb("check", "--home", e.home)
    check("S4c", "S4: a granted tenant scope beyond the Support list fails check, named, with the console as the Next",
          rc == 2 and "EXTRA: im:chat:create (tenant side, granted" in out8 and "Permissions & Scopes" in out8, out8[-400:])
    jsave(os.path.join(e.lark_dir, "app_scopes.json"), {"tenant": sup, "user": []})
    rc, out8 = e.sb("check", "--home", e.home)
    check("S4d", "S4: exactly the Support list on the tenant side reads back so",
          rc == 0 and "App permissions: exactly the support list on the tenant side" in out8, out8[-300:])
    jsave(os.path.join(e.lark_dir, "app_scopes.json"), {"raw": {"ok": True, "identity": "bot", "data": {"scopes": []}}})
    rc, out8 = e.sb("check", "--home", e.home)
    check("S4e", "S4: an empty scope list is 'not checked', never a pass",
          "App permissions: not checked: Lark's scope list came back empty" in out8 and "exactly the support list" not in out8, out8[-300:])
    os.unlink(os.path.join(e.lark_dir, "app_scopes.json"))
    rc, out = e.sb("prepare-schedule", "--home", e.home)
    pl = plistlib.load(open(os.path.join(e.home, "com.breakthrough-company-os.support-bot.plist"), "rb")) if rc == 0 else {}
    code = os.path.join(e.home, "code")
    have = set(os.listdir(code)) if os.path.isdir(code) else set()
    check("C16", "prepare-schedule writes the plist and the code (daemon, every shared file, the schema), and loads nothing",
          rc == 0 and pl.get("Label") == "com.breakthrough-company-os.support-bot" and pl.get("KeepAlive") is True
          and pl["ProgramArguments"][-3:] == [os.path.join(code, "support-bot.mjs"), "--home", e.home]
          and {"support-bot.mjs", "tickets.mjs", "judge.mjs", "words.mjs", "registry-schema.json", "package.json", "shared"} <= have
          and sorted(os.listdir(os.path.join(code, "shared"))) == sorted(mod.SHARED_FILES)
          and not os.path.exists(os.path.join(e.home_dir, "Library", "LaunchAgents")) and "launchctl bootstrap" in out, out)
    rc, out = e.sb("status", "--home", e.home)
    check("C17", "status before the first start says so", rc == 2 and "NOT STARTED" in out, out)
    # round 8b (B4): on the company computer the Next names the machine as the kit knows it (machine.json beside
    # fixed/), never its registry Name, which bcos-fixed does not know
    kit = os.path.join(e.tmp, "b4-kit")
    os.makedirs(os.path.join(kit, "fixed"))
    open(os.path.join(kit, "fixed", "keyfile-security"), "w").close()
    jsave(os.path.join(kit, "machine.json"), {"machines": [{"name": "Support bot", "kind": "support-bot", "home": e.home}]})
    cfg_path = os.path.join(e.home, "config.json")
    keep = open(cfg_path).read()
    cfg = json.loads(keep)
    cfg.update(security_bin=os.path.join(kit, "fixed", "keyfile-security"), name="ZZ-TEST-HCOS-CC Support bot")
    jsave(cfg_path, cfg)
    rc, out = e.sb("status", "--home", e.home)
    with open(cfg_path, "w") as fh:
        fh.write(keep)
    check("C17b", "B4: on the company computer, status's Next names bcos-fixed with the kit's machine name, not the registry Name "
          "(restart, as nothing paused it: 8c F5)",
          rc == 2 and ("restart 'Support bot'" in out) and "resume" not in out and "ZZ-TEST-HCOS-CC" not in out
          and os.path.join(kit, "fixed", "bcos-fixed") in out, out)
    return mod


# [the daemon]

def part_t(e):
    check("T0", "the daemon starts: running, with the roster read", e.start() and e.status().get("state") == "running"
          and "daemon.start" in e.log() and "super_admin=yes" in e.log(), (e.status(), open(e.daemon_out).read()[-800:]))
    e.ticks(2)

    # A stranger, and a member in a group: nothing but one refusal.
    e.message("zed", "hello can you help")
    wait(lambda: e.chat_texts("oc_zed"), 10)
    e.message("zed", "hello again")
    e.ticks(3)
    zt = e.chat_texts("oc_zed")
    check("T1", "someone off the roster gets one fixed refusal a day, and no card", len(zt) == 1 and "staff roster" in zt[0]
          and not e.cards_to("oc_zed") and not e.table("tReq"), zt)
    e.message("bo", "I left but here is a problem")
    e.ticks(3)
    check("T2", "a person marked Left on the roster is refused the same way", len(e.chat_texts("oc_bo")) == 1 and not e.cards_to("oc_bo"))
    e.message("ali", "a problem said in a group", chat_type="group", chat="oc_group1")
    e.ticks(3)
    check("T3", "nothing is taken in a group (S6): no card, no reply", not e.chat_texts("oc_group1") and not e.cards_to("oc_group1")
          and not e.cards_to("oc_ali"))

    # Ali reports in two messages.
    m1 = e.message("ali", TICKET_WORDS)
    t = wait(lambda: (e.ticket_of("ali", "pending") or {}).get("cardId") and e.ticket_of("ali", "pending"), 10)
    cards = e.cards_to("oc_ali")
    body = json.dumps(e.card(t["cardId"]).get("data", {}), ensure_ascii=False) if t else ""
    check("T4", "a roster member's private message gets a card with their own words and Send / Cancel, and no Requests row yet",
          t and len(cards) == 1 and TICKET_WORDS in body and "Send" in body and "Cancel" in body and not e.table("tReq"), (t, cards))
    e.message("ali", TICKET_MORE)
    wait(lambda: TICKET_MORE in json.dumps(e.card(t["cardId"]).get("data", {})), 10)
    body = json.dumps(e.card(t["cardId"]).get("data", {}), ensure_ascii=False)
    check("T5", "a second message while the card waits is added to the same card (one ticket, no second card)",
          len(e.cards_to("oc_ali")) == 1 and TICKET_WORDS in body and TICKET_MORE in body and len(e.ticket_of("ali")["message_ids"]) == 2)
    e.message("ali", "{}", mtype="image")
    wait(lambda: e.chat_texts("oc_ali"), 10)
    check("T6", "a picture gets a one-line answer to use words; the card is untouched",
          any("in words" in x for x in e.chat_texts("oc_ali")) and len(e.cards_to("oc_ali")) == 1)
    e.press(e.ticket_of("ali"), "send", "alex")
    e.ticks(3)
    check("T7", "a press by someone other than the reporter writes nothing", not e.table("tReq") and e.ticket_of("ali")["state"] == "pending")
    ev = e.press(e.ticket_of("ali"), "send", "ali")
    rows = wait(lambda: req_rows(e, Kind=["System problem"]), 10)
    wait(lambda: e.dms("ou_sa"), 10)
    rid, f = rows[0] if rows else (None, {})
    check("T8", "Send writes one Requests row: System problem, Open, Raised by the reporter, Assigned to the Super Admin, Message ID, Ref",
          len(rows or []) == 1 and f.get("Status") == ["Open"] and f.get("Raised by") == [{"id": "ou_ali"}]
          and f.get("Assigned to") == [{"id": "ou_sa"}] and f.get("Raised through") == NAME and f.get("Message ID") == m1
          and f.get("Ref") == "ticket:%s" % m1 and TICKET_WORDS in f.get("Request", "") and TICKET_MORE in f.get("Request", ""), f)
    tk = wait(lambda: e.ticket_of("ali", "sent"), 10)
    wait(lambda: e.card(tk["cardId"]).get("data", {}).get("header", {}).get("template") == "green", 10)
    data = e.card(tk["cardId"]).get("data", {}) if tk else {}
    check("T9", "the card turns green and says who has it; the ticket file no longer keeps the words",
          tk and data.get("header", {}).get("template") == "green" and "Mei" in json.dumps(data) and tk.get("text") is None
          and TICKET_WORDS not in open(os.path.join(e.home, "state", "tickets.json")).read(), tk)
    sa = e.dms("ou_sa")
    check("T10", "the Super Admin gets a private message with a link to the row, never the words",
          len(sa) == 1 and "%s?table=tReq&record=%s" % (OPS_URL, rid) in sa[0] and TICKET_WORDS not in sa[0] and "Support bot" in sa[0], sa)
    check("P23", "P23 (step 23 round 5): that notice is a card, so Lark does not unfurl the Operations link into a grid preview whose "
          "first column shows people's own words; the link is still the row's own", len(e.dm_cards("ou_sa")) == 1
          and "record=%s" % rid in e.dm_cards("ou_sa")[0]["text"] and not [x for x in e.sends() if x["to"] == "ou_sa" and not x["card"]], e.sends()[-2:])
    e.inject("card.action.trigger", ev)
    e.press(e.ticket_of("ali"), "send", "ali")
    e.ticks(4)
    check("T11", "the same tap again and a second press write nothing more and tell nobody twice",
          len(req_rows(e, Kind=["System problem"])) == 1 and len(e.dms("ou_sa")) == 1)

    # Cancel, and expiry.
    e.message("ali", "never mind this one")
    t2 = wait(lambda: (e.ticket_of("ali", "pending") or {}).get("cardId") and e.ticket_of("ali", "pending"), 10)
    e.press(t2, "cancel", "ali")
    wait(lambda: e.tickets()[t2["id"]]["state"] == "cancelled", 10)
    wait(lambda: e.card(t2["cardId"]).get("data", {}).get("header", {}).get("template") == "grey", 10)
    check("T12", "Cancel sends nothing: the card goes grey and no row is written",
          e.card(t2["cardId"]).get("data", {}).get("header", {}).get("template") == "grey" and len(req_rows(e)) == 1)
    e.message("ali", "this one I will forget to press")
    t3 = wait(lambda: (e.ticket_of("ali", "pending") or {}).get("cardId") and e.ticket_of("ali", "pending"), 10)
    e.advance(hours=25)
    wait(lambda: e.tickets()[t3["id"]]["state"] == "expired", 10)
    e.press(t3, "send", "ali")
    e.ticks(3)
    check("T13", "a card not pressed in 24 hours expires grey; a late press writes nothing",
          e.tickets()[t3["id"]]["state"] == "expired" and e.card(t3["cardId"]).get("data", {}).get("header", {}).get("template") == "grey"
          and len(req_rows(e)) == 1)

    # The roster changes: someone added is answered without a restart.
    e.set_row("tStaff", "recS9", Name="Zed", Person=[{"id": "ou_zed"}], **{"Union ID": "on_zed", "Role": ["Staff"], "Super Admin": False, "Status": ["Active"]})
    e.advance(hours=24)
    e.message("zed", "now I am on the roster")
    check("T14", "a person added to the roster gets a card without a restart", wait(lambda: e.cards_to("oc_zed"), 10))
    return rid


def part_p(e, ticket_row):
    # A Gate bot's "report a problem" row.
    e.put_rows("tReq", {"recGATE": {"Request": GATE_WORDS, "Kind": ["System problem"], "Status": ["Open"], "Raised by": [{"id": "ou_hod"}],
                                    "Assigned to": [{"id": "ou_sa"}], "Raised through": "Sales gate bot", "Message ID": "om_gate1",
                                    "Ref": "problem:om_gate1:ou_hod", "Raised at": e.now_ms}})
    got = wait(lambda: [x for x in e.dms("ou_sa") if "recGATE" in x], 10)
    e.ticks(4)
    sa = [x for x in e.dms("ou_sa") if "recGATE" in x]
    check("P1", "a new System problem from a Gate bot reaches the Super Admin once, with the machine, the reporter and a link, never the words",
          got and len(sa) == 1 and "Sales gate bot" in sa[0] and "Hana" in sa[0] and GATE_WORDS not in sa[0]
          and "record=recGATE" in sa[0], sa)
    # Closing rows.
    t = e.now_ms + 60_000
    e.advance(minutes=2)
    e.set_row("tReq", ticket_row, Status=["Done"], Outcome="Restarted the order bot", **{"Closed at": t, "Closed by": [{"id": "ou_sa"}]})
    told = wait(lambda: e.dms("ou_ali"), 10)
    e.ticks(4)
    ali = e.dms("ou_ali")
    check("P2", "when the Super Admin closes the row, the reporter hears it once: done, their own words, the Outcome",
          told and len(ali) == 1 and "has been handled" in ali[0] and "Restarted the order bot" in ali[0] and "CANARY-TICKET" in ali[0], ali)
    e.put_rows("tReq", {
        "recDCR": {"Request": "x", "Kind": ["Data CR"], "Status": ["Done"], "Raised by": [{"id": "ou_hod"}], "Closed at": t, "Ref": "d1"},
        "recOLD": {"Request": "x", "Kind": ["Knowledge CR"], "Status": ["Done"], "Raised by": [{"id": "ou_hod"}], "Closed at": local_ms(2026, 1, 1, 9, 0), "Ref": "k0"},
        "recSELF": {"Request": "x", "Kind": ["Knowledge CR"], "Status": ["Declined"], "Raised by": [{"id": "ou_hod"}], "Closed by": [{"id": "ou_hod"}], "Closed at": t, "Ref": "k1"},
        "recKCR": {"Request": "fix the opening hours", "Kind": ["Knowledge CR"], "Status": ["Declined"], "Raised by": [{"id": "ou_hod"}],
                   "Closed by": [{"id": "ou_alex"}], "Outcome": "The hours are right", "Closed at": t, "Ref": "k2"}})
    wait(lambda: e.dms("ou_hod"), 10)
    e.ticks(4)
    hod = e.dms("ou_hod")
    check("P3", "the asker of a declined knowledge CR is told; a Data CR (its Gate bot tells), a row closed before the bot started, "
          "and one the asker closed himself are not", len(hod) == 1 and "was declined" in hod[0] and "The hours are right" in hod[0], hod)


def health_row(e, **f):
    base = {"Computer": MACHINE, "Last beat": e.now_ms, "Running": "Support bot", "Stopped": "", "Login route": ["Subscription"],
            "Weekly usage %": 20, "Note": ""}
    base.update(f)
    e.put_rows("tHealth", {"recH1": base})


def part_h(e):
    before_sa, before_alex = len(e.dms("ou_sa")), len(e.dms("ou_alex"))
    health_row(e, **{"Weekly usage %": 79})
    e.ticks(4)
    check("H1", "79% of the weekly limit raises nothing", not req_rows(e, Ref="alert:%s:usage:weekly" % MACHINE) and len(e.dms("ou_sa")) == before_sa)
    health_row(e, **{"Weekly usage %": 85})
    rows = wait(lambda: req_rows(e, Ref="alert:%s:usage:weekly" % MACHINE), 10)
    wait(lambda: len(e.dms("ou_alex")) > before_alex, 10)
    e.ticks(4)
    rid, f = rows[0] if rows else (None, {})
    sa_new, alex_new = e.dms("ou_sa")[before_sa:], e.dms("ou_alex")[before_alex:]
    check("H2", "85% raises one System problem row (no Raised by, Assigned to the Super Admin, linked to the computer's row)",
          len(rows or []) == 1 and f.get("Status") == ["Open"] and not f.get("Raised by") and f.get("Assigned to") == [{"id": "ou_sa"}]
          and f.get("Link") == "%s?table=tHealth&record=recH1" % OPS_URL and "85%" in f.get("Request", ""), f)
    check("H3", "the Super Admin and the Chief each get one message with the number and the row's link, and no second on the next scans",
          len(sa_new) == 1 and len(alex_new) == 1 and "85%" in sa_new[0] and "record=%s" % rid in sa_new[0], (sa_new, alex_new))
    health_row(e, **{"Weekly usage %": 10})
    wait(lambda: e.table("tReq")[rid].get("Status") == ["Done"], 10)
    e.ticks(3)
    check("H4", "when the number falls back the row closes by itself, Done with an Outcome, and nobody is messaged (no all-clear)",
          e.table("tReq")[rid].get("Status") == ["Done"] and "cleared on its own" in e.table("tReq")[rid].get("Outcome", "")
          and len(e.dms("ou_sa")) == before_sa + 1 and len(e.dms("ou_alex")) == before_alex + 1)
    health_row(e, **{"Weekly usage %": 90})
    again = wait(lambda: [r for r in req_rows(e, Ref="alert:%s:usage:weekly" % MACHINE) if r[1].get("Status") == ["Open"]], 10)
    check("H5", "crossing the line again raises a new row (the old one stays closed, never reopened)",
          again and again[0][0] != rid and e.table("tReq")[rid].get("Status") == ["Done"])
    health_row(e, **{"Weekly usage %": 20, "Extra usage spent": 8.2, "Extra usage limit": 10,
                     "Stopped": "Xero pipe: failed (exit 3)\nSales watcher: paused",
                     "Note": "weekly use 85% (line 80%); usage not read since 2026-11-19T07:00:00"})
    wait(lambda: req_rows(e, Ref="alert:%s:stopped:Xero pipe" % MACHINE), 10)
    e.ticks(4)
    refs = sorted(text_of(f.get("Ref")) for _r, f in req_rows(e) if f.get("Status") == ["Open"] and text_of(f.get("Ref")).startswith("alert:"))
    check("H6", "extra usage at 82%, a failed machine and the note each raise one row; a paused machine and the heartbeat's own usage words do not",
          len(refs) == 3 and "alert:%s:usage:extra" % MACHINE in refs and "alert:%s:stopped:Xero pipe" % MACHINE in refs
          and any(r.startswith("alert:%s:note:" % MACHINE) for r in refs) and not any("Sales watcher" in r for r in refs), refs)
    last = e.dms("ou_sa")[-1]
    check("H7", "alerts found together go out as one message per person (grouped)",
          "Xero pipe" in last and "usage not read" in last and "82" in last, last)
    n = len(req_rows(e))
    health_row(e, **{"Last beat": e.now_ms - 3600_000, "Weekly usage %": 99, "Stopped": "", "Note": ""})
    e.ticks(4)
    check("H8", "a row whose beat is an hour old is not judged: nothing raised, nothing closed", len(req_rows(e)) == n
          and len([1 for _r, f in req_rows(e) if f.get("Status") == ["Open"] and text_of(f.get("Ref")).startswith("alert:")]) == 3)
    health_row(e, **{"Login route": ["API key"], "Weekly usage %": None, "Key spend this month": 45, "Key spend limit": 50,
                     "Extra usage spent": None, "Extra usage limit": None})
    wait(lambda: req_rows(e, Ref="alert:%s:usage:key" % MACHINE), 10)
    e.ticks(3)
    open_alerts = sorted(text_of(f.get("Ref")) for _r, f in req_rows(e) if f.get("Status") == ["Open"] and text_of(f.get("Ref")).startswith("alert:"))
    check("H9", "with the API key switch on, the key's spend at 90% of its limit is the alert, and what cleared was closed",
          open_alerts == ["alert:%s:usage:key" % MACHINE], open_alerts)
    told = e.watch().get("told_problem", {})
    check("H10", "the bot's own alert rows are not announced a second time as new problems",
          all(r in told for r, f in req_rows(e) if text_of(f.get("Ref")).startswith("alert:")))
    health_row(e)
    e.ticks(4)
    # Round 8c (C6, the B9 addendum's premise, untested live in round 8b): a failed backup in Stopped raises one alert to
    # the Super Admin and the owner within one scan, and no second one while the same failure stands, though its words
    # change (round 8c's Stopped words carry the run's reason, cut, and a later beat may say less).
    sa0, alex0 = len(e.dms("ou_sa")), len(e.dms("ou_alex"))
    ref = "alert:%s:stopped:Backup" % MACHINE
    health_row(e, **{"Stopped": "Backup: failed (exit 1): the backup refused to run: its app cli_zz00000000000002 holds "
                                "base:record:update, outside its 5 \u2026"})
    rows = wait(lambda: req_rows(e, Ref=ref), 10)
    wait(lambda: len(e.dms("ou_sa")) > sa0 and len(e.dms("ou_alex")) > alex0, 10)
    sa1, alex1 = e.dms("ou_sa")[sa0:], e.dms("ou_alex")[alex0:]
    check("H11", "a failed Backup in Stopped raises one System problem within one scan, and the Super Admin and the owner each get "
          "one message naming the Backup and its reason",
          len(rows or []) == 1 and rows[0][1].get("Status") == ["Open"] and len(sa1) == 1 and len(alex1) == 1
          and "Backup" in sa1[0] and "base:record:update" in sa1[0], (rows, sa1, alex1))
    e.ticks(4)
    health_row(e, **{"Stopped": "Backup: failed (exit 1)"})
    e.ticks(4)
    open_rows = [r for r in req_rows(e, Ref=ref) if r[1].get("Status") == ["Open"]]
    check("H12", "no second alert while the same failure stands, even when its words change between beats",
          len(req_rows(e, Ref=ref)) == 1 and len(open_rows) == 1 and len(e.dms("ou_sa")) == sa0 + 1 and len(e.dms("ou_alex")) == alex0 + 1,
          (req_rows(e, Ref=ref), len(e.dms("ou_sa")) - sa0, len(e.dms("ou_alex")) - alex0))
    health_row(e)
    wait(lambda: e.table("tReq")[rows[0][0]].get("Status") == ["Done"], 10)
    e.ticks(3)


def part_g(e):
    e.put_rows("tReq", {
        "recK1": {"Request": KCR_WORDS, "Kind": ["Knowledge CR"], "Status": ["Open"], "Raised by": [{"id": "ou_ali"}], "Assigned to": [{"id": "ou_hod"}],
                  "Link": "https://acme.larksuite.com/wiki/wikPriceTEST", "Raised at": local_ms(2026, 11, 18, 10, 0), "Ref": "kcr1"},
        "recK2": {"Request": KCR_WORDS, "Kind": ["Knowledge CR"], "Status": ["Open"], "Raised by": [{"id": "ou_ali"}], "Assigned to": [{"id": "ou_hod"}],
                  "Link": "https://acme.larksuite.com/wiki/wikHoursTEST", "Raised at": local_ms(2026, 11, 17, 10, 0), "Ref": "kcr2"},
        "recK3": {"Request": KCR_WORDS, "Kind": ["Knowledge CR"], "Status": ["Open"], "Raised by": [{"id": "ou_ali"}],
                  "Link": "https://acme.larksuite.com/wiki/wikUnknownTEST", "Raised at": local_ms(2026, 11, 18, 11, 0), "Ref": "kcr3"}})
    d = time.localtime(e.now_ms / 1000)
    e.set_clock(local_ms(d.tm_year, d.tm_mon, d.tm_mday + 1, 8, 59))
    hod0, alex0 = len(e.dms("ou_hod")), len(e.dms("ou_alex"))
    e.ticks(5)
    check("G1", "before the digest time nobody gets a digest", len(e.dms("ou_hod")) == hod0 and len(e.dms("ou_alex")) == alex0)
    e.advance(minutes=1)
    wait(lambda: len(e.dms("ou_hod")) > hod0 and len(e.dms("ou_alex")) > alex0, 10)
    e.ticks(4)
    hod, alex = e.dms("ou_hod")[hod0:], e.dms("ou_alex")[alex0:]
    check("G2", "at 09:00 each page author gets one message: the count and the links, oldest first, never the words",
          len(hod) == 1 and hod[0].startswith("2 change requests") and hod[0].index("wikHoursTEST") < hod[0].index("wikPriceTEST")
          and KCR_WORDS not in hod[0], hod)
    check("G3", "a knowledge CR assigned to nobody goes to the Chief", len(alex) == 1 and "wikUnknownTEST" in alex[0] and KCR_WORDS not in alex[0], alex)
    e.advance(hours=5)
    e.ticks(4)
    check("G4", "only once a day", len(e.dms("ou_hod")) == hod0 + 1)
    e.advance(hours=19)
    wait(lambda: len(e.dms("ou_hod")) > hod0 + 1, 10)
    check("G5", "the next day again", len(e.dms("ou_hod")) == hod0 + 2)


def part_s(e):
    log = e.log()
    leaked = [w for w in (TICKET_WORDS, TICKET_MORE, GATE_WORDS, KCR_WORDS, "never mind this one", "hello can you help") if w in log]
    check("S1", "the log holds no words anyone wrote (S3)", log and not leaked, leaked)
    ws = e.writes()
    bad = [w for w in ws if w.get("table") != "tReq" or w.get("as") != "bot" or w.get("cmd") not in ("+record-batch-create", "+record-batch-update")]
    check("S2", "every write is a create or an update of Requests, as the bot's own app; nothing else is ever written",
          ws and not bad and e.table("tOrders") == {"recO1": {"Customer": "Hub row"}}, bad)
    calls = e.lines("calls.jsonl")
    check("S3", "it never reads the Data Hub, never runs claude, and never deletes a row",
          not any("hub" in c["argv"] for c in calls) and not any(c["argv"][:2] in (["base", "+record-delete"], ["base", "+record-batch-delete"]) for c in calls)
          and not os.path.exists(os.path.join(e.tmp, "claude-called")), [c["argv"][:4] for c in calls if "hub" in c["argv"]][:3])
    rc, out = e.sb("status", "--home", e.home)
    check("S4", "status reads the daemon's own files: running, its last scans", rc == 0 and "State: running" in out and "Last requests:" in out, out)
    hb = jload(os.path.join(e.home, "state", "heartbeat.json"), {})
    check("S5", "the beat holds counts only", set(hb) <= {"at", "pid", "tickets_pending", "alerts_active"} and hb.get("pid") == e.proc.pid, hb)

    # Catch-up: a message sent while the daemon was down is read when the stream comes back.
    e.stop()
    check("S6", "SIGTERM stops it cleanly", e.status().get("state") == "stopped" and not os.path.exists(os.path.join(e.home, "state", "daemon.lock")))
    bus = jload(os.path.join(e.lark_cfg, "events", APP, "bus.json"), {})
    check("S6b", "F17 (step 23 round 2): the stop takes the event bus down with it (event stop --app-id), nothing left to linger",
          bus.get("stopped") is True and bus.get("consumers", 0) == 0, bus)
    db = e.lark("db.json", {})
    db.setdefault("messages", {})["om_while_down"] = {"message_id": "om_while_down", "chat_id": "oc_ali", "sender": {"id": "ou_ali", "sender_type": "user"},
                                                       "sender_id": "ou_ali", "message_type": "text", "content": "CANARY-WHILE-DOWN-8d1c",
                                                       "create_time": str(e.now_ms)}
    e.lark_save("db.json", db)
    # A ticket left claimed by a crash goes back to waiting for a press.
    tf = os.path.join(e.home, "state", "tickets.json")
    T = jload(tf)
    T["tickets"]["t-crashed"] = {"id": "t-crashed", "from": "ou_ali", "chat_id": "oc_ali", "message_ids": ["om_crash"], "text": "x", "at": e.now_ms,
                                 "updatedAt": e.now_ms, "state": "claimed", "to": "ou_sa", "to_name": "Mei", "seq": 1}
    jsave(tf, T)
    e.start()
    got = wait(lambda: [t for t in e.tickets().values() if "om_while_down" in t.get("message_ids", []) and t.get("cardId")], 15)
    check("S7", "a message sent while it was down is read on restart (catch-up) and gets its card", got and got[0].get("cardId"), got)
    check("S8", "a ticket left claimed by a crash goes back to pending, for a new press", e.tickets()["t-crashed"]["state"] == "pending")

    # Round 8b (B1): one daemon per home, with a lock that proves its owner.
    before = e.status()
    second = subprocess.Popen([NODE, "--disable-warning=ExperimentalWarning", os.path.join(e.home, "code", "support-bot.mjs"), "--home", e.home],
                              env=e.env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        rc2 = second.wait(20)
        said = second.stdout.read().decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        os.killpg(second.pid, signal.SIGKILL)
        rc2, said = None, "still running after 20 seconds (parked)"
    check("S8b", "B1: a second daemon on a home a live daemon holds exits non-zero (8) instead of parking, and leaves the first one's status alone",
          rc2 == 8 and "another Support bot daemon is running (pid %d)" % e.proc.pid in said and e.status().get("pid") == e.proc.pid
          and e.status().get("state") == before.get("state") and "daemon.lock-held" in e.log(), (rc2, said[-300:], e.status()))
    e.stop()
    jsave(os.path.join(e.home, "state", "daemon.lock"), {"pid": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    up = e.start()
    check("S8c", "B1: a lock left naming another user's live pid (EPERM, as round 8's pid 565) is taken over with one log line, and the bot runs",
          up and e.status().get("state") == "running" and re.search(r"daemon\.lock-taken-over pid=1 why=pid 1 belongs to another user", e.log()),
          (up, e.status(), e.log()[-400:]))

    # Its own row removed while it runs: at the next registry read it parks, says why, and tells the
    # Super Admin. Removed before it starts: it parks at once, and still finds whom to tell.
    e.stop()
    cfg = e.cfg()
    cfg["timing"] = dict(TIMING, REGISTRY_EACH_MS=0)
    jsave(os.path.join(e.home, "config.json"), cfg)
    e.start()
    told0 = len(e.dms("ou_sa"))
    e.set_row("tMachine", "recM1", **{"Removed on": "2026-11-20"})
    st = wait(lambda: e.status().get("state") == "parked" and e.status(), 15)
    check("S9", "a row removed while it runs parks it at the next registry read, with the reason and the next step, and the Super Admin is told",
          st and "removed" in st.get("reason", "") and st.get("next") and wait(lambda: len(e.dms("ou_sa")) > told0 and "stopped" in e.dms("ou_sa")[-1], 10), st)
    rc, out = e.sb("status", "--home", e.home)
    check("S10", "status says it is parked and why", rc == 2 and "removed" in out, out)
    e.kill()
    e.advance(hours=24)
    told1 = len(e.dms("ou_sa"))
    e.start()
    st = wait(lambda: e.status().get("state") == "parked" and e.status().get("pid") == e.proc.pid and e.status(), 15)
    check("S10b", "removed before it starts: it parks at once, reads the roster alone and tells the Super Admin",
          st and "removed" in st.get("reason", "") and wait(lambda: len(e.dms("ou_sa")) > told1, 10), st)
    e.kill()
    rc, out = e.sb("remove", "--home", e.home)
    check("S11", "remove prints the stop lines and the Chief's remove-machine, clears only lark-cli's folder, keeps the key item",
          rc == 0 and "launchctl bootout" in out and "remove-machine" in out and not os.path.exists(e.lark_cfg)
          and os.path.exists(os.path.join(e.home, "config.json")), out)


# [prose and line length]

def part_w():
    files = []
    for d in (BOT, os.path.join(FIX, "support-bot")):
        for dp, _dn, fs in os.walk(d):
            files += [os.path.join(dp, f) for f in fs]
    files += [os.path.join(SKILL, "references", "add-the-support-bot.md"), os.path.abspath(__file__)]
    files = [f for f in files if f.endswith((".py", ".mjs", ".md", ".json")) and "__pycache__" not in f]
    long_lines = [(f, i + 1) for f in files if os.path.exists(f) for i, ln in enumerate(open(f, encoding="utf-8")) if len(ln) > 1900]
    check("W1", "no line over 1900 characters in any file of this step", not long_lines, long_lines)
    prose = [os.path.join(SKILL, "references", "add-the-support-bot.md"), os.path.join(BOT, "README.md")]
    bad = []
    for f in prose:
        if not os.path.exists(f):
            bad.append((f, "missing"))
            continue
        inside = False
        for i, ln in enumerate(open(f, encoding="utf-8")):
            if ln.strip().startswith("```"):
                inside = not inside
                continue
            if inside or ln.startswith("|---") or ln.strip() == "---":
                continue
            if "\u2014" in ln or " -- " in ln or " - " in ln:
                bad.append((os.path.basename(f), i + 1))
    check("W2", "the README and the reference have no em dash, double dash or spaced hyphen", not bad, bad)


def main():
    tmp = tempfile.mkdtemp(prefix="sb-accept-")
    e = Env(tmp)
    try:
        seed(e)
        part_u()
        part_c(e)
        row = part_t(e)
        part_p(e, row)
        part_h(e)
        part_g(e)
        part_s(e)
        part_w()
    finally:
        try:
            e.kill()
        except Exception:  # noqa: BLE001
            pass
        if os.environ.get("KEEP"):
            print("kept %s and %s" % (tmp, e.lark_cfg))
        else:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(e.lark_cfg, ignore_errors=True)
    passed = sum(1 for r in RESULTS if r[2])
    print("\n%d/%d passed" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
