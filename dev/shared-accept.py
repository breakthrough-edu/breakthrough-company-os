#!/usr/bin/env python3
"""Acceptance for the shared code for bots (build step 12): scripts/shared/ registry.mjs and
registry_rules.py, requests.mjs, ledger.mjs, heartbeat.mjs and machine_status.py, person-base.mjs,
plus the two small step 12 changes outside it (claude_route.py's --security-bin, and the company
computer's fixed scripts reading step 12a's rules file instead of a copy).

    python3 dev/shared-accept.py

Offline only: Lark is dev/fixtures/watcher/fake-lark-cli.py in a throwaway folder; no real tenant,
no Keychain, no lark-cli profile, nothing outside the temp folder.

Parts
    U  the JS unit checks (dev/fixtures/shared/unit.mjs)
    P  the Python registry reader over the same cases (dev/fixtures/shared/registry-cases.json)
    X  both readers made the same of every case
    R  the registry read end to end, as a machine's own app, in JS and in Python
    Q  Requests in the Operations Base: raise, the Ref dedupe, close once, the lists
    W  a row as a person: create with read-back, adopt, change with read-back, the Void stamp
    M  the beat and status files: written by heartbeat.mjs, read by machine_status.py
    K  claude_route.py --security-bin is documented; the fixed scripts read claude-route.json
    B  ruling R3: every case of registry-schema.json line_grammar.bracket_rule.cases, Python and JS alike
    L  ruling R1 (one api helper, no query string in an api path), R2 (one reply reader) and F7 (refusals classified)
    LK round 8b: the one daemon lock (lock.mjs, B1), daemon_running with another user's pid, the kit's machine
       name and the company computer's resume line (B4, B7)
    DS pre-release: local_status.py (the machines on this Mac, and which stopped) and dashboard.py (one read-only
       page on 127.0.0.1): their read paths never call Lark (a stand-in lark-cli fails the check if called)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "breakthrough-company-os")
SCRIPTS = os.path.join(SKILL, "scripts")
SHARED = os.path.join(SCRIPTS, "shared")
SCHEMA = os.path.join(SCRIPTS, "pipe", "registry-schema.json")
FIX = os.path.join(ROOT, "dev", "fixtures", "shared")
CASES = os.path.join(FIX, "registry-cases.json")
FAKE_LARK = os.path.join(ROOT, "dev", "fixtures", "watcher", "fake-lark-cli.py")
NODE = shutil.which("node") or "node"

sys.path.insert(0, SHARED)
import registry_rules as RR  # noqa: E402
import machine_status as MS  # noqa: E402

RESULTS = []


def check(part, what, cond, detail=""):
    RESULTS.append((part, what, bool(cond)))
    print("%s %s %s%s" % ("PASS" if cond else "FAIL", part, what, "" if cond else ": %s" % str(detail)[:600]))


def slim(g):
    return {k: g[k] for k in ("verb", "table", "field", "view") if k in g}


# [U and X: the JS unit file]

def part_u(tmp):
    p = subprocess.run([NODE, os.path.join(FIX, "unit.mjs"), SHARED, SCHEMA, CASES, os.path.join(tmp, "unit")],
                       capture_output=True, text=True, timeout=120)
    lines = p.stdout.splitlines()
    fails = [ln for ln in lines if ln.startswith("FAIL")]
    for ln in fails:
        print(ln)
    count = next((int(ln.split()[1]) for ln in lines if ln.startswith("COUNT")), 0)
    check("U", "%d unit checks of the registry reader, the Requests writer, the ledger, the beat and the person writer pass" % count,
          p.returncode == 0 and not fails and count > 0, p.stderr[-400:])
    res = next((json.loads(ln[len("RESULTS "):]) for ln in lines if ln.startswith("RESULTS ")), None)
    return res


# [P: the Python reader over the same cases]

def part_p(cases, schema):
    out = {"actions": [], "info": [], "own": [], "staff": [], "plan": [], "roles": []}
    for c in cases["actions"]:
        r = RR.parse_actions(c["text"], c["kind"], schema)
        grants = [slim(g) for g in r["grants"]]
        out["actions"].append({"grants": grants, "bad": len(r["bad"])})
        check("P", "Actions, %s: %s" % (c["kind"], c["why"]), grants == c["grants"] and len(r["bad"]) == c["bad"]
              and all(b["why"] for b in r["bad"]), r)
    for c in cases["info"]:
        p = RR.check_info([{"id": "i%d" % i, "fields": f} for i, f in enumerate(c["rows"])], schema, c["dataHub"])
        out["info"].append(p["code"] if p else None)
        check("P", "Registry Info %s with Data Hub %s: %s" % (json.dumps(c["rows"])[:60], c["dataHub"], c["code"] or "fine"),
              (p["code"] if p else None) == c["code"] and (not p or (p["why"] and p["next"] and p["exit"] in (2, 4))), p)
    for c in cases["plan"]:
        plan = RR.plan_of([{"id": "i%d" % i, "fields": f} for i, f in enumerate(c["rows"])], schema)
        waits = RR.waits_for_pro(plan, schema)
        out["plan"].append([plan, waits])
        check("P", "Lark plan, %s: %s" % (c["why"], c["plan"]), plan == c["plan"] and waits == c["waits"], [plan, waits])
    for c in cases["own"]:
        row, p = RR.own_row(c["rows"], c["name"], c["kind"])
        out["own"].append(p["code"] if p else row["id"])
        check("P", "own row '%s' as %s: %s" % (c["name"], c["kind"], c["code"] or "found"), (p["code"] if p else None) == c["code"], p)
    for c in cases["staff_cases"]:
        m = RR.staff_member(cases["staff"], c["union"])
        out["staff"].append(m["id"] if m else None)
        check("P", "Staff Roster by Union ID '%s': %s" % (c["union"], c["id"] or "nobody"),
              (m["id"] if m else None) == c["id"] and RR.person_of(m) == c["person"], m)
    for c in cases["roles"]:
        r = RR.role_name(c["cell"])
        out["roles"].append(r)
        check("P", "Role %r: %s" % (c["cell"], c["why"]), r == c["role"], r)
    check("P", "a Role read is never an old name, so what a writer writes from it is Chief or Lead",
          not any(RR.role_name(c["cell"]) in RR.ROLE_RENAMED for c in cases["roles"])
          and RR.ROLE_RENAMED == {"Founder": "Chief", "HOD": "Lead"}, RR.ROLE_RENAMED)
    sa = RR.super_admins(cases["staff"])
    check("P", "the Super Admin is the Active row ticked, never a leaver still ticked", [r["id"] for r in sa] == ["s1"], sa)
    check("P", "the registry ids come from the Chief's state file, Operations included",
          RR.registry_from_state(cases["state"]) == cases["reg"], RR.registry_from_state(cases["state"]))
    menu = RR.menu_of(RR.parse_actions(cases["actions"][0]["text"] + "\n" + cases["actions"][1]["text"], "Gate bot", schema)["grants"])
    check("P", "a Gate bot's menu says which of the seven items are on and on what",
          menu["answers"] and menu["suggests"] and menu["reports"] and menu["creates"] == ["Orders"] and menu["reads"] == ["Orders"]
          and menu["changes"] == [{"table": "Orders", "field": "Status"}, {"table": "Customers", "field": None}]
          and menu["shows"] == [{"table": "Orders", "view": "This week"}], menu)
    return out


def part_x(js, py):
    if js is None:
        check("X", "the JS unit file gave its results", False)
        return
    for k in ("actions", "info", "own", "staff", "plan", "roles"):
        check("X", "both registry readers made the same of every %s case" % k, js.get(k) == py.get(k), (js.get(k), py.get(k)))


# [the fake Lark]

class Env:
    def __init__(self, tmp):
        self.tmp = tmp
        self.lark = os.path.join(tmp, "lark")
        os.makedirs(self.lark)
        self.token = os.path.join(tmp, "token-answer.json")
        json.dump({"code": 0, "tenant_access_token": "t-TEST-not-a-token", "expire": 7200}, open(self.token, "w"))
        self.paths = {"larkConfig": os.path.join(tmp, "lc"), "token": os.path.join(tmp, "state", "token.json"),
                      "logins": os.path.join(tmp, "logins"), "state": os.path.join(tmp, "state"),
                      "heartbeat": os.path.join(tmp, "state", "heartbeat.json"), "status": os.path.join(tmp, "state", "status.json")}
        for d in (self.paths["larkConfig"], self.paths["state"], self.paths["logins"]):
            os.makedirs(d, exist_ok=True)
        self.test_env = {"FAKE_LARK_DIR": self.lark, "FAKE_DATA_HUB": "hub", "FAKE_APP_CREATE_BASES": "ops"}
        self.cfg = {"app_id": "cli_TEST", "lark_bin": FAKE_LARK, "path": os.environ.get("PATH", "/usr/bin:/bin"),
                    "token_url": "file://" + self.token, "data_hub": "hub", "test_env": self.test_env}
        self.reg = json.load(open(CASES))["reg"]
        self.reg = {"base": "reg", "tables": dict(self.reg["tables"]), "operations": self.reg["operations"]}

    def save(self, name, data):
        json.dump(data, open(os.path.join(self.lark, name), "w"), ensure_ascii=False)

    def load(self, name, default):
        try:
            return json.load(open(os.path.join(self.lark, name)))
        except (OSError, ValueError):
            return default

    def lines(self, name):
        try:
            return [json.loads(ln) for ln in open(os.path.join(self.lark, name)) if ln.strip()]
        except OSError:
            return []

    def person(self, slug, prof, open_id, create=(), dead=False):
        d = os.path.join(self.paths["logins"], slug)
        os.makedirs(d, exist_ok=True)
        json.dump({prof: {}}, open(os.path.join(d, "fake-profiles.json"), "w"))
        json.dump({prof: {"open_id": open_id, "scopes": []}}, open(os.path.join(d, "fake-login.json"), "w"))
        users = self.load("users.json", {})
        users[prof] = {"create": list(create), "dead": dead}
        self.save("users.json", users)

    def drive(self, step):
        spec = os.path.join(self.tmp, "spec-%s.json" % step)
        json.dump({"shared": SHARED, "schema": SCHEMA, "cfg": self.cfg, "paths": self.paths, "reg": self.reg, "step": step}, open(spec, "w"))
        p = subprocess.run([NODE, os.path.join(FIX, "drive.mjs"), spec], capture_output=True, text=True, timeout=180,
                           env=dict(os.environ, HOME=self.tmp))
        line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
        if not line:
            print(p.stdout[-800:], p.stderr[-800:])
            return {}
        return json.loads(line[len("RESULT "):])

    def run(self, args):
        """registry_rules' run(): one fake lark-cli call as the app."""
        env = dict(os.environ, **self.test_env)
        p = subprocess.run([FAKE_LARK] + args + ["--as", "bot"], capture_output=True, text=True, env=env, timeout=60)
        d = json.loads(p.stdout)
        return d.get("data", d)


def seed_registry(e):
    t = e.load("tables.json", {})
    t["tInfo"] = {"recI": {"Schema version": 1, "Data Hub base": "hub"}}
    t["tMachine"] = {
        "recM1": {"Name": "Sales gate bot", "Kind": ["Gate bot"], "Chat": "oc_sales",
                  "Actions": "answers\ncreates Orders\nreads Orders\nchanges Orders (Status)\nsuggests\nreports\nshows Orders (This week)\ndeletes Orders"},
        "recM2": {"Name": "Xero pipe", "Kind": ["Pipe"], "Actions": "creates Xero Invoices"},
        "recM3": {"Name": "Support bot", "Kind": ["Support bot"], "Actions": ""},
    }
    t["tTable"] = {"recT1": {"Table": "Orders", "Table ID": "tOrders", "Role": ["Source"]}}
    t["tStaff"] = {
        "recS1": {"Name": "Alex", "Person": [{"id": "ou_alex"}], "Union ID": "on_alex", "Role": ["Chief"], "Super Admin": True, "Status": ["Active"]},
        "recS2": {"Name": "Ali", "Person": [{"id": "ou_ali"}], "Union ID": "on_ali", "Role": ["Staff"], "Super Admin": False, "Status": ["Active"]},
    }
    t["tReq"] = {}
    t["tOrders"] = {}
    e.save("tables.json", t)
    e.save("fields.json", {"tOrders": [
        {"field_name": "Customer", "type": "text"}, {"field_name": "Amount", "type": "number"},
        {"field_name": "Source Ref", "type": "text"}, {"field_name": "Void", "type": "checkbox"},
        {"field_name": "Created by", "type": "created_by"}]})


# [R]

def part_r(e, schema):
    r = e.drive("registry")
    g = r.get("gate") or {}
    check("R", "a Gate bot reads its own row, its menu and the Staff Roster as its own app", g.get("ok") and g["me"]["id"] == "recM1"
          and g["menu"]["answers"] and g["menu"]["shows"] == [{"table": "Orders", "view": "This week"}] and len(g.get("staff") or []) == 2, g)
    check("R", "a line its Kind may not use grants nothing and is reported, and the rest still reads",
          [b["line"] for b in g.get("actions", {}).get("bad", [])] == ["deletes Orders"] and len(g["actions"]["grants"]) == 7, g.get("actions"))
    check("R", "a machine registered as another Kind is refused with a reason and a next step",
          r.get("wrongKind", {}).get("ok") is False and r["wrongKind"].get("code") == "kind" and r["wrongKind"].get("next"), r.get("wrongKind"))
    check("R", "a Support bot reads with no Actions and no menu", r.get("support", {}).get("ok") and r["support"]["menu"] is None
          and not r["support"]["actions"]["grants"], r.get("support"))
    calls = e.lines("calls.jsonl")
    reads = [c for c in calls if c["argv"][:2] == ["base", "+record-list"] and "reg" in c["argv"]]
    check("R", "every registry read ran as the app (--as bot), with the app's own env and no person's profile",
          reads and all("--as" in c["argv"] and c["argv"][c["argv"].index("--as") + 1] == "bot" and "--profile" not in c["argv"]
                        and "LARKSUITE_CLI_APP_ID" in c["env"] for c in reads), len(reads))
    py = RR.read_registry(e.run, e.reg, schema, "Sales gate bot", "Gate bot", data_hub="hub", staff=True)
    check("R", "the Python reader reads the same row, menu and roster", py.get("ok") and py["me"]["id"] == "recM1"
          and py["menu"] == RR.menu_of(py["actions"]["grants"]) and py["menu"]["changes"] == [{"table": "Orders", "field": "Status"}]
          and len(py["staff"]) == 2 and [b["line"] for b in py["actions"]["bad"]] == ["deletes Orders"], py)
    t = e.load("tables.json", {})
    t["tInfo"]["recI"]["Schema version"] = 2
    e.save("tables.json", t)
    p2 = RR.read_registry(e.run, e.reg, schema, "Sales gate bot", "Gate bot", data_hub="hub")
    check("R", "a registry on a newer schema stops the reader (exit 4) and says which side to update",
          p2.get("ok") is False and p2.get("exit") == 4 and "this side" in p2.get("next", ""), p2)
    t["tInfo"]["recI"]["Schema version"] = 1
    e.save("tables.json", t)


# [Q]

def part_q(e):
    r = e.drive("requests")
    a1, a2, b, a3 = r.get("a1", {}), r.get("a2", {}), r.get("b", {}), r.get("a3", {})
    check("Q", "a Request is raised, read back, and a second raise with the same Ref finds the Open row instead",
          a1.get("state") == "raised" and a2 == {"state": "open", "record": a1.get("record")}, (a1, a2))
    rows = e.load("tables.json", {}).get("tReq", {})
    row = rows.get(a1.get("record"), {})
    check("Q", "the row holds the schema's columns (a select as a list of option names, as Lark takes it): Kind, Status, Raised through its own name, Ref, Raised by, Assigned to, Link, Raised at",
          row.get("Kind") == ["System problem"] and row.get("Status") == ["Done"] and row.get("Raised through") == "Sales gate bot"
          and row.get("Ref") == "sales:om_A" and row.get("Raised by") == [{"id": "ou_ali"}] and row.get("Assigned to") == [{"id": "ou_alex"}]
          and row.get("Link", "").startswith("https://") and row.get("Raised at") and row.get("Message ID") == "om_A", row)
    check("Q", "a data CR carries its Table, Record and Change", rows.get(b.get("record"), {}).get("Change") == "Status: Paid"
          and rows[b["record"]].get("Table") == "Orders" and rows[b["record"]].get("Record") == "rec_000001", rows.get(b.get("record")))
    check("Q", "close sets Done once with Outcome, Closed at and Closed by; a second close leaves it as it is",
          r.get("closeA", {}).get("state") == "closed" and r.get("closeAgain") == {"state": "already", "record": a1.get("record"), "status": "Done"}
          and row.get("Outcome") == "Card sent again" and row.get("Closed at") and row.get("Closed by") == [{"id": "ou_alex"}], (r.get("closeA"), r.get("closeAgain"), row))
    check("Q", "R13: Raised at and Closed at are written as epoch milliseconds of the instant (a Base in any zone reads them right)",
          all(isinstance(row.get(k), int) and not isinstance(row.get(k), bool) and row[k] > 1_600_000_000_000 for k in ("Raised at", "Closed at")),
          (row.get("Raised at"), row.get("Closed at")))
    check("Q", "once the row is closed, the same Ref raises a new row; the closed one is never reopened",
          a3.get("state") == "raised" and a3.get("record") not in (a1.get("record"), b.get("record"))
          and r.get("byRef") == sorted([a1.get("record"), a3.get("record")]), (a3, r.get("byRef")))
    check("Q", "the lists: every Open row, narrowed by Kind and by who it is assigned to; rows closed since a time",
          r.get("open") == sorted([b.get("record"), a3.get("record")]) and r.get("openCR") == [b.get("record")] and r.get("openNobody") == []
          and r.get("closed") == [a1.get("record")], (r.get("open"), r.get("openCR"), r.get("closed")))
    check("Q", "a Kind the schema does not have is refused before any call", r.get("badKind") == {"error": "bad"}, r.get("badKind"))
    check("Q", "pointed at the Data Hub, the app is refused by Lark and nothing is written there",
          r.get("onHub", {}).get("error") and "hub" not in json.dumps(e.load("tables.json", {}).get("tReq", {})), r.get("onHub"))
    w = [x for x in e.lines("writes.jsonl") if x.get("base") == "ops"]
    check("Q", "every Requests write was the app's own (--as bot), never a person's", w and all(x["as"] == "bot" and not x.get("profile") for x in w), w)


# [W]

def part_w(e):
    r = e.drive("person")
    w1, w2 = r.get("w1", {}), r.get("w2", {})
    rec = e.load("tables.json", {}).get("tOrders", {}).get(w1.get("record"), {})
    check("W", "a row is created as the person who pressed, read back cell by cell, Created by them",
          w1.get("state") == "written" and not w1.get("adopted") and rec.get("Created by") == [{"id": "ou_alex_login", "name": "gate-alex"}], (w1, rec))
    check("W", "the Gate bot's row carries Source Ref and no Source Note", rec.get("Source Ref") == "oc_sales:om_1" and "Source Note" not in rec, rec)
    check("W", "the same Source Ref again adopts the row already there: never a second row",
          w2.get("state") == "written" and w2.get("adopted") and w2.get("record") == w1.get("record")
          and len(e.load("tables.json", {}).get("tOrders", {})) == 1, w2)
    check("W", "a stamp column is not changed unless the machine names it (the undo's Void)",
          r.get("voidRefused", {}).get("state") == "failed" and r.get("voided", {}).get("state") == "changed" and rec.get("Void") is True,
          (r.get("voidRefused"), r.get("voided")))
    check("W", "a change is written and read back", r.get("amount", {}).get("state") == "changed" and rec.get("Amount") == 1250, (r.get("amount"), rec))
    check("W", "a system column is never changed", r.get("system", {}).get("state") == "failed", r.get("system"))
    check("W", "a table the person may not add to is refused by Lark, in plain words", r.get("notMine", {}).get("state") == "failed"
          and "may not add rows to Other" in r["notMine"].get("why", ""), r.get("notMine"))
    check("W", "without the login's own id nothing is written (fail closed)", r.get("noId", {}).get("state") == "login", r.get("noId"))
    check("W", "a dead login asks the person to sign in again, for a create and for a change",
          r.get("dead", {}).get("state") == "login" and r.get("deadChange", {}).get("state") == "login", (r.get("dead"), r.get("deadChange")))
    calls = [c for c in e.lines("calls.jsonl") if "hub" in c["argv"] and ("tOrders" in c["argv"] or "tOther" in c["argv"])]
    check("W", "every Data Hub call ran as the person's own profile (gate-<slug>), with no app id or Secret in its env",
          calls and all(c["argv"][c["argv"].index("--as") + 1] == "user" and c["argv"][c["argv"].index("--profile") + 1].startswith("gate-")
                        and "LARKSUITE_CLI_APP_SECRET" not in c["env"] and "LARKSUITE_CLI_APP_ID" not in c["env"] for c in calls), len(calls))


# [M]

def part_m(tmp):
    home = os.path.join(tmp, "machine")
    os.makedirs(os.path.join(home, "state"))
    code = ("import(process.argv[1]).then(({ createHeartbeat }) => { const h = createHeartbeat({ heartbeat: process.argv[2], status: process.argv[3] });"
            " h.beat({ waiting: 3 }); h.status('paused', { reason: 'a test', exit_code: 9 }); })")
    p = subprocess.run([NODE, "-e", code, "file://" + os.path.join(SHARED, "heartbeat.mjs"),
                        os.path.join(home, "state", "heartbeat.json"), os.path.join(home, "state", "status.json")],
                       capture_output=True, text=True, timeout=60)
    hb = MS.read_beat(home)
    check("M", "a beat written by heartbeat.mjs reads fresh in Python, with its counts", p.returncode == 0 and hb and hb["fresh"] and hb["waiting"] == 3, (p.stderr, hb))
    check("M", "and reads stale once it is old", MS.read_beat(home, now=time.time() + 600)["fresh"] is False)
    st = MS.read_status(home)
    check("M", "the status file says the state, the reason and the exit code", st.get("state") == "paused" and st.get("exit_code") == 9 and st.get("reason"), st)
    check("M", "no lock, or a pid that is gone, is not a running daemon", not MS.daemon_running(home))
    open(os.path.join(home, "state", "daemon.lock"), "w").close()
    json.dump({"at": "2026-11-19T00:00:00Z", "pid": os.getpid()}, open(os.path.join(home, "state", "heartbeat.json"), "w"))
    check("M", "a lock and a live pid is a running daemon, however old the beat (a sleeping computer is not down)", MS.daemon_running(home))
    check("M", "a home with nothing written reads as nothing", MS.read_beat(tmp) is None and MS.read_status(tmp) == {})


# [LK: round 8b, the one daemon lock and the kit's names]

def dummy_daemon(script, home):
    """A live node process of ours whose command line is `node ... <script> --home <home>`, as launchd starts a
    daemon: it stands in for a daemon that really holds its home."""
    return subprocess.Popen([NODE, "-e", "setInterval(() => {}, 1e9)", os.path.join(SCRIPTS, script), "--home", home],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def take(lock, script, home):
    """takeLock in a node process of its own: -> (answer, what the log got, the lock file afterwards)."""
    code = ("import(process.argv[1]).then(({ takeLock }) => { const logged = []; "
            "const r = takeLock(process.argv[2], { script: process.argv[3], home: process.argv[4], log: (e, f) => logged.push([e, f]) }); "
            "console.log(JSON.stringify({ r, logged, pid: process.pid })); })")
    p = subprocess.run([NODE, "-e", code, "file://" + os.path.join(SHARED, "lock.mjs"), lock, script, home],
                       capture_output=True, text=True, timeout=60)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": p.stderr[-400:]}, [], None
    return out["r"], out["logged"], dict(json.load(open(lock)), taker=out["pid"])


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def part_lk(tmp):
    home = os.path.join(tmp, "lk-home")
    os.makedirs(os.path.join(home, "state"))
    lock = os.path.join(home, "state", "daemon.lock")
    script = "support-bot.mjs"
    # pid 1 is launchd, root's: kill(1, 0) answers EPERM to us, which the old lock read as alive (round 8: pid 565, AppleQEMUGuestAgent)
    json.dump({"pid": 1, "at": iso_now()}, open(lock, "w"))
    r, logged, after = take(lock, script, home)
    check("LK", "B1: a lock naming a live pid of another user (EPERM) is taken over, with one log line saying so",
          r.get("ok") is True and "another user" in str(r.get("took")) and after and after["pid"] == after["taker"]
          and [e for e, _f in logged] == ["daemon.lock-taken-over"], (r, logged))
    d = dummy_daemon(os.path.join("support-bot", "daemon", script), home)
    try:
        time.sleep(0.3)
        json.dump({"pid": d.pid, "at": iso_now()}, open(lock, "w"))
        r, logged, after = take(lock, script, home)
        check("LK", "B1: a lock naming a live pid of our own daemon (node, this daemon file, this home) still refuses, and the lock is left alone",
              r.get("ok") is False and r.get("pid") == d.pid and after["pid"] == d.pid and not logged, (r, logged, after))
        json.dump({"pid": d.pid, "at": "2020-01-01T00:00:00Z"}, open(lock, "w"))
        r, logged, after = take(lock, script, home)
        check("LK", "B1: a lock written before this boot is taken over, even when its pid is alive, ours and runs this daemon",
              r.get("ok") is True and "before this boot" in str(r.get("took")) and after["pid"] == after["taker"], (r, logged))
        json.dump({"pid": d.pid, "at": iso_now()}, open(lock, "w"))
        r, logged, after = take(lock, "watcher.mjs", home)
        json.dump({"pid": d.pid, "at": iso_now()}, open(lock, "w"))
        r2, _l, _a = take(lock, script, os.path.join(tmp, "another-home"))
        check("LK", "B1: a live pid of ours running another daemon, or this daemon for another home, is not this lock's owner",
              r.get("ok") is True and "not this daemon" in str(r.get("took")) and r2.get("ok") is True, (r, r2))
    finally:
        d.kill()
        d.wait(5)
    json.dump({"pid": d.pid, "at": iso_now()}, open(lock, "w"))
    r, logged, after = take(lock, script, home)
    check("LK", "B1: a lock naming a pid that is gone is taken over", r.get("ok") is True and "is gone" in str(r.get("took")), r)
    # the four daemons take this one lock; none keeps a copy of the old check
    daemons = {n: open(os.path.join(SCRIPTS, n)).read() for n in ("gate-bot/daemon/gate-bot.mjs", "watcher/daemon/watcher.mjs",
                                                                  "support-bot/daemon/support-bot.mjs", "auditor/daemon/auditor.mjs")}
    bad = [n for n, t in daemons.items() if "takeLock(paths.lock" not in t or "pidAlive" in t or "EPERM" in t]
    check("LK", "B1: the Gate bot, the Watcher, the Support bot and the Auditor all take the one shared lock (no copy of the EPERM check)", not bad, bad)

    # machine_status.daemon_running: a beat whose pid another user holds is not this machine's daemon
    mh = os.path.join(tmp, "lk-machine")
    os.makedirs(os.path.join(mh, "state"))
    open(os.path.join(mh, "state", "daemon.lock"), "w").close()
    json.dump({"at": iso_now(), "pid": 1}, open(os.path.join(mh, "state", "heartbeat.json"), "w"))
    check("LK", "B1: daemon_running is False when the beat's pid belongs to another user (EPERM)", MS.daemon_running(mh) is False)

    # B4, B7: the kit's machine name and the resume line, from machine.json beside fixed/
    kit = os.path.join(tmp, "lk-kit")
    os.makedirs(os.path.join(kit, "fixed"))
    sec = os.path.join(kit, "fixed", "keyfile-security")
    open(sec, "w").close()
    sb_home, gate_home = os.path.join(tmp, "lk-sb"), os.path.join(tmp, "lk-gate")
    json.dump({"machines": [{"name": "Support bot", "kind": "support-bot", "home": sb_home},
                            {"name": "Sales gate", "kind": "gate-bot", "home": gate_home},
                            {"name": "Other gate", "kind": "gate-bot", "home": os.path.join(tmp, "x")}]}, open(os.path.join(kit, "machine.json"), "w"))
    w0 = MS.start_words(sec, sb_home, "support-bot")   # not paused: status again, then restart (N5, 8c F5)
    state = os.path.join(tmp, "lk-state")
    os.makedirs(state)
    json.dump({"paths": {"state": state}, "machines": json.load(open(os.path.join(kit, "machine.json")))["machines"]},
              open(os.path.join(kit, "machine.json"), "w"))
    json.dump({"paused": ["Support bot"]}, open(os.path.join(state, "paused.json"), "w"))
    w1 = MS.start_words(sec, sb_home, "support-bot")
    w2 = MS.start_words(sec, os.path.join(tmp, "moved"), "support-bot")
    w3 = MS.start_words(sec, os.path.join(tmp, "unknown"), "gate-bot")
    w4 = MS.start_words("/usr/bin/security", sb_home, "support-bot")
    check("LK", "B4/B7: on the company computer the Next is `sudo <fixed>/bcos-fixed resume '<kit name>'` (by home, or the kit's only one of "
          "that kind); with no single match it says where the name is; on a personal Mac prepare-schedule's lines",
          w1 == "on the company computer: sudo %s resume 'Support bot' (then status again)" % os.path.join(kit, "fixed", "bcos-fixed")
          and "resume 'Support bot'" in w2 and "status lists this machine's name" in w3 and w4 == "run prepare-schedule's lines.",
          [w1, w2, w3, w4])
    check("N5", "8c F5: a machine nobody paused (not in paused.json) gets no resume Next: status again, then restart by its kit name",
          "resume" not in w0 and "status again in a minute" in w0 and "restart 'Support bot'" in w0, w0)
    code = ("import(process.argv[1]).then(({ kitMachineName }) => console.log(JSON.stringify([kitMachineName(process.argv[2], process.argv[3], 'support-bot'),"
            " kitMachineName(process.argv[2], process.argv[4], 'gate-bot'), kitMachineName('/usr/bin/security', process.argv[3], 'support-bot')])))")
    p = subprocess.run([NODE, "-e", code, "file://" + os.path.join(SHARED, "util.mjs"), sec, sb_home, gate_home], capture_output=True, text=True, timeout=60)
    try:
        names = json.loads(p.stdout.strip())
    except ValueError:
        names = p.stderr[-300:]
    check("LK", "B4: kitMachineName reads the kit's name from machine.json (JS), and none off the company computer",
          names == ["Support bot", "Sales gate", None], names)


# [K]

def part_k():
    p = subprocess.run([sys.executable, os.path.join(SHARED, "claude_route.py"), "on", "--help"], capture_output=True, text=True, timeout=60)
    doc = open(os.path.join(SHARED, "claude_route.py")).read()
    check("K", "claude_route.py --security-bin is a documented flag (help and the file's own usage)",
          "--security-bin PATH" in p.stdout and "keyfile-security" in p.stdout and "--security-bin PATH (every verb)" in doc, p.stdout[-400:])
    rules = json.load(open(os.path.join(SHARED, "claude-route.json")))
    sys.path.insert(0, os.path.join(SCRIPTS, "company-computer", "fixed"))
    import bcos_common as C  # noqa: E402
    check("K", "the fixed scripts' route names are step 12a's own, read from claude-route.json",
          C.ROUTE == {"dir": rules["dir"], "route_file": rules["route_file"], "cost_dir": rules["cost_dir"],
                      "keychain": (rules["keychain"]["service"], rules["keychain"]["account"])}
          and C.KEY_ENV[:len(rules["key_env"])] == tuple(rules["key_env"]) and C.KEY_ENV_PREFIX == rules["key_env_prefix"]
          and "ROUTE = {\"dir\": \"Library" not in open(C.__file__).read(), (C.ROUTE, C.KEY_ENV))
    env = {"ANTHROPIC_API_KEY": "x", "ANTHROPIC_SOMETHING_NEW": "x", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_OAUTH_TOKEN": "x", "PATH": "/bin"}
    check("K", "every key variable in the rules, the prefix, and the setup-token are dropped before a claude starts here",
          C.strip_key_env(env) == {"PATH": "/bin"}, C.strip_key_env(env))
    sys.path.insert(0, os.path.join(SCRIPTS, "company-computer"))
    import company_computer as CC  # noqa: E402
    src = CC.FIXED_FROM.get("claude-route.json")
    check("K", "the kit installs claude-route.json beside the fixed scripts, from step 12a's own file",
          "claude-route.json" in CC.FIXED_FILES and src and os.path.realpath(src) == os.path.realpath(os.path.join(SHARED, "claude-route.json")), src)


# [L: ruling R1, every lark-cli api call through one helper, no query string in any api path]

import re as _re
RAW_API = _re.compile(r"""\[\s*['"]api['"]\s*,\s*['"](GET|POST|PUT|PATCH|DELETE)['"]""")
HELPER_PATH = _re.compile(r"""(?:apiArgs|api_args)\(\s*['"][A-Za-z]+['"]\s*,\s*([`'"])((?:(?!\1).)*)\1""")
HELPERS = {os.path.join(SHARED, "lark.mjs"), os.path.join(SHARED, "lark_api.py")}


def api_violations(root, helpers=HELPERS):
    """(file:line, why) for every api call built by hand, and every api path literal with '?' or '#'."""
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
        for f in files:
            if not f.endswith((".py", ".mjs")):
                continue
            path = os.path.join(base, f)
            with open(path, errors="ignore") as fh:
                for i, line in enumerate(fh, 1):
                    where = "%s:%d" % (os.path.relpath(path, root), i)
                    if path not in helpers and RAW_API.search(line):
                        out.append((where, "an api call built by hand (use apiArgs / api_args)"))
                    for m in HELPER_PATH.finditer(line):
                        if "?" in m.group(2) or "#" in m.group(2):
                            out.append((where, "an api path with a query string: %s" % m.group(2)))
    return out


def part_l(tmp):
    bad = api_violations(SCRIPTS)
    check("L", "R1: no script builds a lark-cli api call by hand, and no api path carries '?' or '#' (lark-cli 1.0.97 refuses it)",
          not bad, bad[:5])
    plant = os.path.join(tmp, "plant")
    os.makedirs(plant)
    with open(os.path.join(plant, "x.mjs"), "w") as fh:
        fh.write("await call(['api', 'GET', `/open-apis/wiki/v2/spaces?page_size=10`]);\n"
                 "await call(apiArgs('GET', `/open-apis/im/v1/chats/${c}/members?member_id_type=open_id`));\n")
    with open(os.path.join(plant, "y.py"), "w") as fh:
        fh.write('d = run(["api", "GET", "/open-apis/wiki/v2/spaces?page_size=10"])\n')
    got = api_violations(plant, helpers=set())
    check("L", "the R1 scan catches a hand-built call and a query string in either language (round 1's own lines)", len(got) == 3, got)
    sys.path.insert(0, SHARED)
    import lark_api as LA  # noqa: E402
    try:
        LA.api_args("GET", "/open-apis/wiki/v2/spaces?page_size=10")
        refused = False
    except ValueError:
        refused = True
    check("L", "api_args refuses a path with a query string before any call, and puts the query in --params",
          refused and LA.api_args("GET", "/open-apis/wiki/v2/spaces", params={"page_size": 10}) ==
          ["api", "GET", "/open-apis/wiki/v2/spaces", "--params", '{"page_size":10}'])
    live_fields = {"ok": True, "identity": "user", "data": {"fields": [{"id": "f1", "name": "Source Ref", "type": "text"}], "total": 1}}
    check("L", "R2: reply_data and list_of read lark-cli 1.0.97's envelope and the bare body alike",
          [x["name"] for x in LA.list_of(live_fields, "fields", "items")] == ["Source Ref"]
          and LA.list_of({"items": [1]}, "items") == [1] and LA.reply_data({"code": 0, "data": {"a": 1}}) == {"a": 1})
    scope = {"ok": False, "error": {"type": "permission", "code": 99991672, "message": "Access denied. One of the following scopes is required: "
                                    "[wiki:wiki, wiki:wiki:readonly, wiki:space:retrieve]"}}
    k1, l1, n1 = LA.refusal(scope, 1, "api GET /open-apis/wiki/v2/spaces")
    inval = {"ok": False, "error": {"type": "validation", "code": 1063001, "message": "Invalid parameter"}}
    k2, l2, n2 = LA.refusal(inval, 1, "drive +member-add")
    k3, l3, n3 = LA.refusal(None, None, "base +record-list", timed_out=True)
    k4, l4, n4 = LA.refusal(scope, 1, "contact users", identity="hcos-founder")
    check("L", "F7: a missing scope is named with where it is turned on, never 'again once Lark answers'",
          k1 == "scope" and "wiki:space:retrieve" in n1 and "developer console" in n1 and "Lark answers" not in n1 and "99991672" in l1, (l1, n1))
    check("L", "F7: Invalid parameter is a configuration fault with Lark's message kept, not lag",
          k2 == "invalid" and "Invalid parameter" in l2 and "Lark answers" not in n2, (l2, n2))
    check("L", "F7: only a timeout says run again once Lark answers", k3 == "lag" and "once Lark answers" in n3, n3)
    check("L", "F7: a login's missing scope is named, with a re-login line for that profile",
          "--profile hcos-founder --recommend --scope" in n4 and "wiki:space:retrieve" in n4, n4)
    # Step 23 round 3. R5 amended (R2-F2): live, a re-login that grants anything new replaces the grants (224
    # scopes, then 220 after a --scope of the missing ones). Every login remedy is the login's whole line.
    schema = json.load(open(os.path.join(SCRIPTS, "pipe", "registry-schema.json")))
    founder = (schema.get("founder_login") or {}).get("scope") or []
    k5, l5, n5 = LA.refusal(scope, 1, "contact users", identity="hcos-founder", schema=schema, login="founder")
    check("L", "R5 amended: a Chief login's missing scope gives the whole line: --recommend, every founder_login scope, then the one Lark "
          "named; no 'without dropping the rest'",
          founder and ('--profile hcos-founder --recommend --scope "%s ' % " ".join(founder)) in n5
          and all(x in n5.split("--scope", 1)[1].split('"')[1].split() for x in ("wiki:wiki:readonly", "wiki:space:retrieve"))
          and "without dropping" not in n5 and "keeps only what that line asks for" in n5, n5)
    fl = LA.login_line(schema, "founder", "p", ["wiki:wiki", "im:message.send_as_user"])
    check("L", "R5 amended: login_line never drops the login's own list, whatever is missing (its list first, others after, no duplicates)",
          fl == 'lark-cli auth login --profile p --recommend --scope "%s im:message.send_as_user" --no-wait --json'
          % " ".join(LA.login_scopes(schema, "founder")[0])
          and LA.login_line(schema, "gate_person", "gate-x").startswith("lark-cli auth login --profile gate-x --scope ")
          and "--recommend" not in LA.login_line(schema, "gate_person", "gate-x"), fl)
    # The two logins that already ran their whole list (shared/pairing.mjs and the Watcher) ask exactly what logins says.
    gate_person = json.load(open(os.path.join(SCRIPTS, "gate-bot", "daemon", "scopes.json")))["person"]
    five = json.load(open(os.path.join(SCRIPTS, "watcher", "daemon", "scopes.json")))
    five = five.get("person") or five.get("scopes") or five.get("five") or five
    check("L", "R5 amended: the Gate person login (pairing.mjs) and the Watcher Confirmer's login ask for exactly their whole list",
          LA.login_scopes(schema, "gate_person")[0] == gate_person and LA.login_scopes(schema, "watcher_confirmer")[0] == five,
          (LA.login_scopes(schema, "watcher_confirmer"), five))
    # The shared case lists: from the synced schema, or HCOS_SCHEMA (my-second-brain's) to prove them before the sync.
    synced = json.load(open(os.environ["HCOS_SCHEMA"])) if os.environ.get("HCOS_SCHEMA") else schema
    lcases = (synced.get(LA.LOGINS_KEY) or {}).get("cases")
    if not lcases:
        check("L", "R5 amended: registry-schema.json carries logins.cases (my-second-brain owns it; master syncs it)", False,
              "not synced yet: the lines stand in from founder_login, gate_bot_scopes and the Watcher's five")
    else:
        bad = [(c.get("why"), LA.login_line(synced, c["login"], c["profile"], c.get("missing") or []))
               for c in lcases if LA.login_line(synced, c["login"], c["profile"], c.get("missing") or []) != c["line"]]
        check("L", "R5 amended: login_line builds every line in logins.cases exactly (%d cases)" % len(lcases), not bad, bad[:2])
        bad = [x for x in LA.LOGINS if LA.login_scopes(synced, x) != LA.login_scopes({k: v for k, v in synced.items() if k != LA.LOGINS_KEY}, x)]
        check("L", "R5 amended: the stand-ins for an unsynced schema give the same whole lists as logins", not bad, bad)
    # R2-F10: Lark names wiki:wiki, wiki:wiki:readonly and wiki:space:retrieve; the Next names the one on the Gate list.
    k6, l6, n6 = LA.refusal(scope, 1, "api GET /open-apis/wiki/v2/spaces", schema=schema, app_kind="gate")
    check("L", "R2-F10: the app's Next names only the scope on that app's shipped list when Lark names several",
          "turns on wiki:space:retrieve for the app" in n6 and "wiki:wiki" not in n6, n6)
    # R8: one case list, registry-schema.json scope_check.cases, run by scopes --check in both repos.
    cases = (synced.get("scope_check") or {}).get("cases")
    if not cases:
        check("L", "R8: registry-schema.json carries scope_check.cases (master syncs it from my-second-brain)", False, "absent")
    else:
        bad = []
        for c in cases:
            r = LA.scope_check(c["for"], LA.case_export(synced, c), synced)
            want = {k: {side: sorted((c.get(k) or {}).get(side, [])) for side in LA.SIDES} for k in ("extra", "missing")}
            got = {k: {side: sorted(r[k][side]) for side in LA.SIDES} for k in ("extra", "missing")}
            if got != want:
                bad.append((c.get("why", "")[:80], got, want))
        check("L", "R8: scopes --check gives every case in scope_check.cases its extra and missing scopes, per side (%d cases)" % len(cases), not bad, bad[:2])
    # R8, the verb itself on round 2's recorded Gate export (27 extras, removed by hand live).
    tmp = tempfile.mkdtemp(prefix="sc-")
    try:
        g = schema["gate_bot_scopes"]
        exp = os.path.join(tmp, "e.json")
        json.dump({"scopes": {"tenant": g["app"] + ["im:chat:create", "im:message:send_multi_users"], "user": g["person"] + ["offline_access"]}}, open(exp, "w"))
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", exp, "--for", "gate"], capture_output=True, text=True)
        check("L", "R8: `lark_api.py scopes --check <export> --for gate` names each extra scope, exits 1 with a Next; Lark's offline_access is tolerated",
              p.returncode == 1 and "EXTRA: im:chat:create" in p.stdout and "EXTRA: im:message:send_multi_users" in p.stdout
              and "offline_access" not in p.stdout and "Next:" in p.stdout, p.stdout[-500:])
        json.dump({"scopes": {"tenant": g["app"], "user": g["person"]}}, open(exp, "w"))
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", exp, "--for", "gate"], capture_output=True, text=True)
        check("L", "R8: an app holding exactly its list passes", p.returncode == 0 and p.stdout.startswith("PASS"), p.stdout)
        # R3-F8 (step 23 round 4): round 3 live pasted a two-scope Export of a 222-scope app (the search box was not empty).
        json.dump({"scopes": {"tenant": g["app"][:2], "user": g["person"][:1]}}, open(exp, "w"))
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", exp, "--for", "gate"], capture_output=True, text=True)
        check("F8a", "R3-F8: an Export far shorter than the list with nothing extra says it looks filtered in place of the MISSING list, "
              "and the Next is the schema's export_rule (clear the scope search box) and Export again",
              p.returncode == 1 and "This Export looks filtered: it holds 3 of the gate list's %d scopes" % (len(g["app"]) + len(g["person"])) in p.stdout
              and "MISSING" not in p.stdout and LA.export_rule(schema) in p.stdout.split("Next:")[-1], p.stdout[-700:])
        json.dump({"scopes": {"tenant": g["app"][1:], "user": g["person"]}}, open(exp, "w"))
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", exp, "--for", "gate"], capture_output=True, text=True)
        check("F8b", "R3-F8: one scope missing is a MISSING line, not a filtered paste", p.returncode == 1 and "MISSING: %s" % g["app"][0] in p.stdout
              and "looks filtered" not in p.stdout, p.stdout[-500:])
        json.dump({"scopes": {"tenant": g["app"][:2] + ["im:chat:create"], "user": g["person"]}}, open(exp, "w"))
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", exp, "--for", "gate"], capture_output=True, text=True)
        check("F8c", "R3-F8: a short Export that also holds an extra scope is a real mismatch, not called filtered",
              "EXTRA: im:chat:create" in p.stdout and "looks filtered" not in p.stdout, p.stdout[-500:])
        nxt = p.stdout.split("Next:")[-1]
        check("F4a", "R3-F4: the scopes --check Next carries the schema's publish_rule (true on both kinds of tenant: a version only if the "
              "console shows one, nothing to wait for when the change already shows as on) and its export_rule (clear the search box)",
              LA.publish_rule(schema) in nxt and "already shows as on" in nxt and "publish a new version" not in nxt
              and LA.export_rule(schema) in nxt and "clear the scope search box" in nxt, nxt)
        # R3-F8 (step 23 round 4): round 3's own paste, the Lead app's Export taken with a search left in the box.
        sus = os.path.join(FIX, "s8-hod-export-after.SUSPECT-filtered.json")
        hod = LA.kind_scopes(schema, "hod")
        p = subprocess.run([sys.executable, os.path.join(SHARED, "lark_api.py"), "scopes", "--check", sus, "--for", "lead"], capture_output=True, text=True)
        check("F8e", "R3-F8: round 3's s8-hod-export-after.SUSPECT-filtered.json (2 of the Lead list) looks filtered, names no MISSING scope, "
              "and its Next is to clear the search box and Export again", p.returncode == 1
              and "This Export looks filtered: it holds 2 of the Lead list's %d scopes" % (len(hod["tenant"]) + len(hod["user"])) in p.stdout
              and "MISSING" not in p.stdout and LA.export_rule(schema) in p.stdout, p.stdout[-700:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # R3-F4 and R3-F8: the words and the share are read from scope_check, never copied (my-second-brain owns them).
    alt = json.loads(json.dumps(schema))
    alt.setdefault("scope_check", {}).update({"publish_rule": "PUBLISH-RULE-X.", "export_rule": "EXPORT-RULE-Y.", "filtered_below": 0.01})
    ga = LA.kind_scopes(alt, "gate")
    r_short = LA.scope_check("gate", {"scopes": {"tenant": ga["tenant"][:2], "user": ga["user"][:1]}}, alt)
    code_s, lines_s = LA.check_words("gate", r_short, alt)
    r_x = LA.scope_check("gate", {"scopes": {"tenant": ga["tenant"] + ["im:chat:create"], "user": ga["user"]}}, alt)
    code_x, lines_x = LA.check_words("gate", r_x, alt)
    check("F4c", "R3-F4/F8: lark_api reads publish_rule, export_rule and filtered_below from the schema (a changed schema changes the "
          "words and the share)", code_x == 1 and "PUBLISH-RULE-X." in lines_x[-1] and "EXPORT-RULE-Y." in lines_x[-1]
          and not any("looks filtered" in l for l in lines_s) and any(l.startswith("MISSING") for l in lines_s), (lines_x[-1:], lines_s[-2:]))
    # R3-F4 and R3-F8 over every shipped file (code and references; the synced schema is my-second-brain's to word).
    old = ("publish a new version", "publishes a new version", "admin approves the request first", "removes every scope not on the list, publishes, and saves")
    hits = []
    for root, _dirs, files in os.walk(os.path.join(ROOT, "breakthrough-company-os")):
        for f in files:
            if f == "registry-schema.json" or not f.endswith((".md", ".py", ".mjs", ".json")):
                continue
            t = open(os.path.join(root, f), errors="ignore").read()
            hits += ["%s: %s" % (f, o) for o in old if o in t]
    check("F4b", "R3-F4: no shipped file tells the owner to publish a new version, or to wait for an admin, as if every tenant asked for it",
          not hits, hits)
    # R3-F4 and R3-F8 guard (step 23 round 4): the add-a references are prose and cannot read the schema, so they carry
    # scope_check's own publish and export sentences, and this fails the moment one stops saying what the schema says.
    refs = {f: open(os.path.join(ROOT, "breakthrough-company-os", "references", f)).read()
            for f in ("add-a-gate-bot.md", "add-the-support-bot.md", "add-the-auditor.md", "add-a-watcher.md")}
    drift = ref_drift(refs, schema)
    bent = dict(refs, **{"add-a-gate-bot.md": refs["add-a-gate-bot.md"].replace("nothing to publish or wait for", "nothing to wait for")
                        .replace("clear the scope search box", "empty the search")})
    check("F8d", "R3-F4/F8: every add-a reference says what scope_check's publish_rule says (all four) and its export_rule (the three "
          "with an Export): word for word when the schema carries them, else their key clauses", not drift, drift)
    check("F8g", "R3-F4/F8: the reference guard fails when a reference's publish or export sentence drifts from the schema's",
          sorted(ref_drift(bent, schema)) == ["add-a-gate-bot.md: export", "add-a-gate-bot.md: publish"], ref_drift(bent, schema))
    # The JS and Python halves read the same keys and stand in with the same words while the copy lacks them.
    js = ("import { publishRule, exportRule } from %s; const s = JSON.parse(process.argv[1]);"
          "console.log(JSON.stringify([publishRule(s), exportRule(s), publishRule(null), exportRule(null)]))" % json.dumps("file://" + os.path.join(SHARED, "lark.mjs")))
    p = subprocess.run([NODE, "--input-type=module", "-e", js, json.dumps(schema)], capture_output=True, text=True)
    want = [LA.publish_rule(schema), LA.export_rule(schema), LA.publish_rule(None), LA.export_rule(None)]
    got = json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else p.stderr[-300:]
    check("F4d", "R3-F4/F8: lark.mjs publishRule/exportRule and lark_api.py publish_rule/export_rule give the same sentences, from the "
          "schema and without it", got == want, (got, want))
    # The scripts read the sentences through those helpers (the references cannot): a schema with other words changes
    # the refusal Next (lark.mjs), the Watcher's re-pair help (watcher.py), and no other code file words them itself.
    alt = json.loads(json.dumps(schema))
    alt.setdefault("scope_check", {}).update({"publish_rule": "Zz publish rule X.", "export_rule": "Zz export rule Y."})
    js = ("import { larkRefusal } from %s; const s = JSON.parse(process.argv[1]);"
          "console.log(larkRefusal({ larkMessage: 'missing scope wiki:wiki:readonly' }, 'a read', { schema: s }).next)"
          % json.dumps("file://" + os.path.join(SHARED, "lark.mjs")))
    p = subprocess.run([NODE, "--input-type=module", "-e", js, json.dumps(alt)], capture_output=True, text=True)
    check("F4e", "R3-F4: larkRefusal's missing-scope Next is the schema's publish_rule", "zz publish rule X; then start it again" in p.stdout,
          p.stdout[-300:] + p.stderr[-300:])
    tmp2 = tempfile.mkdtemp(prefix="pr-")
    try:
        altp = os.path.join(tmp2, "registry-schema.json")
        json.dump(alt, open(altp, "w"))
        code = ("import importlib.util, sys; sp = importlib.util.spec_from_file_location('w', sys.argv[1]); w = importlib.util.module_from_spec(sp); "
                "sp.loader.exec_module(w); print(w.revoke_help('ann', {'schema_path': sys.argv[2]}))")
        p = subprocess.run([sys.executable, "-c", code, os.path.join(SCRIPTS, "watcher", "watcher.py"), altp], capture_output=True, text=True)
        check("F4f", "R3-F4: the Watcher's re-pair help carries the schema's publish_rule", "Zz publish rule X. Then the person pairs again." in p.stdout
              or "Zz publish rule X. Then pair again." in p.stdout, p.stdout[-300:] + p.stderr[-300:])
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)
    words = ("nothing to publish or wait for", "nothing to wait for", "clear the scope search box", "clears the scope search box")
    own = []
    for root, _dirs, files in os.walk(SCRIPTS):
        for f in files:
            if f.endswith((".py", ".mjs")) and f not in ("lark_api.py", "lark.mjs"):
                t = open(os.path.join(root, f), errors="ignore").read()
                own += ["%s: %s" % (f, w) for w in words if w in t]
    check("F4g", "R3-F4/F8: no script words the publish or export sentence itself; only lark_api.py and lark.mjs hold the stand-in",
          not own, own)


REF_KEYS = {"publish": ("publish_rule", "shows as on, there is nothing to publish or wait for"),
            "export": ("export_rule", "clear the scope search box")}
REF_EXPORT = ("add-a-gate-bot.md", "add-the-support-bot.md", "add-the-auditor.md")


def ref_drift(refs, schema):
    """['<file>: publish' | '<file>: export'] for each reference whose sentence no longer says the schema's: the exact
    scope_check sentence when the schema carries it, its key clause while the synced copy lacks it."""
    sc = (schema or {}).get("scope_check") or {}
    out = []
    for f, t in sorted(refs.items()):
        for what, (key, clause) in REF_KEYS.items():
            if what == "export" and f not in REF_EXPORT:
                continue
            need = str(sc.get(key) or "").strip() or clause
            if need not in t:
                out.append("%s: %s" % (f, what))
    return out


# [B: ruling R3, bracketed field names, the one case list both halves run]
# The cases live in registry-schema.json line_grammar.bracket_rule.cases (my-second-brain owns it;
# scripts/pipe/registry-schema.json here is its synced copy). bracket_rule.tables is the registered names
# every case runs against; each case: line, reads, then table and field when it reads, and why.

# The lines cos brought to the list (round 2): a sync that drops one of them is a FAIL, never a pass.
COS_LINES = [
    "changes ZZ-TEST-HCOS-ACC23 Payments (Amount (RM))",
    "changes ZZ-TEST-HCOS-ACC23 Payments",
    "changes   zz-test-hcos-acc23   payments (Amount (RM))",
    "changes Orders (2024) (amount)",
    "changes Orders (Status)",
    "changes Orders Archive (Status)",
    "changes Sales Order (Amount (RM))",
    "changes Customers (Credit (RM))",
    "changes Customers",
    "changes Orders ()",
    "changes Orders (Status",
    "changes ZZ-TEST-HCOS-ACC23 Payments (Amount (RM)",
    "changes Orders Status",
    "changes",
]


def part_b(schema):
    br = (schema.get("line_grammar") or {}).get("bracket_rule") or {}
    cases, tables = br.get("cases"), br.get("tables")
    if not isinstance(cases, list) or not cases or not isinstance(tables, list):
        check("B", "registry-schema.json carries line_grammar.bracket_rule.cases (master syncs it from my-second-brain)", False,
              "no bracket_rule cases and tables in %s" % SCHEMA)
        return
    have = {c.get("line") for c in cases}
    missing = [l for l in COS_LINES if l not in have]
    check("B", "the synced case list holds every line cos brought (%d), round 1's live line among them" % len(COS_LINES),
          not missing, missing)
    malformed = [c.get("line") for c in cases if not isinstance(c.get("reads"), bool) or (c["reads"] and "table" not in c)]
    check("B", "every case says whether it reads, and a case that reads names its table", not malformed, malformed)
    if malformed:
        return
    want = [{"reads": True, "table": c["table"], "field": c.get("field")} if c["reads"] else {"reads": False} for c in cases]
    py = []
    for c in cases:
        r = RR.parse_actions(c["line"], "Gate bot", schema, tables)
        g = r["grants"][0] if r["grants"] else None
        py.append({"reads": True, "table": g["table"], "field": g.get("field")} if g else {"reads": False})
    js_src = ("import { readFileSync } from 'node:fs'; import { pathToFileURL } from 'node:url';"
              "const R = await import(pathToFileURL(process.argv[1]).href);"
              "const schema = JSON.parse(readFileSync(process.argv[2], 'utf8'));"
              "const br = schema.line_grammar.bracket_rule;"
              "console.log(JSON.stringify(br.cases.map((c) => {"
              " const g = R.parseActions(c.line, 'Gate bot', schema, br.tables).grants[0];"
              " return g ? { reads: true, table: g.table, field: g.field ?? null } : { reads: false }; })));")
    p = subprocess.run([NODE, "--input-type=module", "-e", js_src, os.path.join(SHARED, "registry.mjs"), SCHEMA],
                       capture_output=True, text=True, timeout=60)
    try:
        js = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        js = None
    for i, c in enumerate(cases):
        check("B", "R3 Python: %s (%s)" % (c["line"], c.get("why", "")), py[i] == want[i], py[i])
        check("B", "R3 JS: %s" % c["line"], js is not None and js[i] == want[i], js[i] if js else p.stderr[-300:])
    live = "changes ZZ-TEST-HCOS-ACC23 Payments (Amount (RM))"
    cut = RR.parse_actions(live, "Gate bot", schema)["grants"]
    check("B", "with no registered names the live line still reads as Payments / Amount (RM) (from the end)",
          [slim(g) for g in cut] == [{"verb": "changes", "table": "ZZ-TEST-HCOS-ACC23 Payments", "field": "Amount (RM)"}], cut)


# [DS: local_status.py and the dashboard]

LARK_TRAP = """#!/bin/sh
echo "called: $*" >> "%s"
exit 1
"""


def ds_world(tmp):
    """A throwaway LaunchAgents folder with three machines: a Pipe not run yet (idle), a Pipe whose last run failed,
    and a backup whose last good copy is 30 hours old on a 20 hour rule (overdue); and a lark-cli that records any call."""
    import datetime
    import plistlib
    d = os.path.join(tmp, "ds")
    agents, binp = os.path.join(d, "LaunchAgents"), os.path.join(d, "bin")
    for x in (agents, binp):
        os.makedirs(x, exist_ok=True)
    trap = os.path.join(d, "lark-called.txt")
    for n in ("lark-cli", "lark"):
        with open(os.path.join(binp, n), "w") as fh:
            fh.write(LARK_TRAP % trap)
        os.chmod(os.path.join(binp, n), 0o755)
    homes = {}
    for slug in ("zz-idle", "zz-broken"):
        h = os.path.join(d, "homes", slug)
        os.makedirs(h, exist_ok=True)
        homes[slug] = h
        with open(os.path.join(agents, "com.breakthrough-company-os.pipe.%s.plist" % slug), "wb") as fh:
            plistlib.dump({"Label": "com.breakthrough-company-os.pipe.%s" % slug, "StartInterval": 3600,
                           "ProgramArguments": [sys.executable, os.path.join(h, "code", "pipe.py"), "run", "--home", h, "--scheduled"]}, fh)
    with open(os.path.join(homes["zz-broken"], "status.json"), "w") as fh:
        json.dump({"last_run": {"at": "2026-11-20T09:00:00+08:00", "exit": 3, "line": "FAILED: the source refused"},
                   "last_failed": {"at": "2026-11-20T09:00:00+08:00", "next": "look at the source"}}, fh)
    bk = os.path.join(d, "homes", "backup")
    os.makedirs(bk, exist_ok=True)
    good = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=30)).isoformat(timespec="seconds")
    with open(os.path.join(bk, "backup.py"), "w") as fh:
        fh.write("import sys\nif sys.argv[1] == 'status':\n    print('Last good backup: %s')\n    print('Last run: %s, ok: copied')\n" % (good, good))
    with open(os.path.join(agents, "com.my-second-brain.backup.plist"), "wb") as fh:
        plistlib.dump({"Label": "com.my-second-brain.backup", "StartInterval": 3600,
                       "ProgramArguments": [sys.executable, os.path.join(bk, "backup.py"), "run", "--config", os.path.join(bk, "c.json"),
                                            "--scheduled", "--if-due", "20"]}, fh)
    with open(os.path.join(agents, "com.example.not-ours.plist"), "wb") as fh:
        plistlib.dump({"Label": "com.example.not-ours", "ProgramArguments": ["/bin/false"]}, fh)
    env = dict(os.environ, PATH="%s:%s" % (binp, os.environ.get("PATH", "")))
    return agents, trap, env


def part_ds(tmp):
    agents, trap, env = ds_world(tmp)
    ls = os.path.join(SHARED, "local_status.py")
    empty = os.path.join(tmp, "ds", "no-agents")
    os.makedirs(empty, exist_ok=True)
    p = subprocess.run([sys.executable, ls, "--agents-dir", empty], capture_output=True, text=True, env=env, timeout=120)
    check("DS1", "local_status.py with no machines on this Mac prints nothing and exits 0", p.returncode == 0 and not p.stdout.strip(), p.stdout + p.stderr)
    p = subprocess.run([sys.executable, ls, "--agents-dir", agents], capture_output=True, text=True, env=env, timeout=120)
    lines = p.stdout.strip().splitlines()
    check("DS2", "local_status.py prints one line per stopped machine (a failed Pipe, an overdue backup), none for an idle one, exit 0",
          p.returncode == 0 and len(lines) == 2 and any("pipe.zz-broken" in x and "LAST RUN FAILED" in x for x in lines)
          and any("com.my-second-brain.backup" in x and "overdue" in x for x in lines) and "zz-idle" not in p.stdout
          and "not-ours" not in p.stdout, p.stdout + p.stderr)
    p = subprocess.run([sys.executable, ls, "--agents-dir", agents, "--json"], capture_output=True, text=True, env=env, timeout=120)
    try:
        got = {m["label"]: m for m in json.loads(p.stdout)["machines"]}
    except (ValueError, KeyError):
        got = {}
    check("DS3", "local_status.py --json: the idle Pipe is idle, the broken Pipe failed, the overdue backup failed with its last good copy",
          got.get("com.breakthrough-company-os.pipe.zz-idle", {}).get("state") == "idle"
          and got.get("com.breakthrough-company-os.pipe.zz-broken", {}).get("state") == "failed"
          and got.get("com.my-second-brain.backup", {}).get("state") == "failed"
          and got.get("com.my-second-brain.backup", {}).get("last_good") and len(got) == 3, p.stdout[:600] + p.stderr)
    alone = os.path.join(tmp, "ds", "alone")
    os.makedirs(alone, exist_ok=True)
    shutil.copy2(ls, os.path.join(alone, "local_status.py"))
    p = subprocess.run([sys.executable, os.path.join(alone, "local_status.py")], capture_output=True, text=True, env=env, timeout=60)
    check("DS4", "local_status.py without the company OS skill around it prints one line and exits 0",
          p.returncode == 0 and p.stdout.strip() == "No company OS skill here: nothing to check.", p.stdout + p.stderr)
    # the dashboard: a free port on 127.0.0.1, the page, its status read, Ctrl-C
    import signal
    import socket
    import urllib.request
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    sk.close()
    d = subprocess.Popen([sys.executable, os.path.join(SHARED, "dashboard.py"), "--port", str(port), "--agents-dir", agents],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    first = d.stdout.readline()
    page = status = None
    try:
        page = urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=30).read().decode()
        status = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/status" % port, timeout=120).read().decode())
    except Exception as exc:  # noqa: BLE001
        status = {"error": str(exc)}
    d.send_signal(signal.SIGINT)
    try:
        rest = d.communicate(timeout=30)[0]
    except subprocess.TimeoutExpired:
        d.kill()
        rest = ""
    states = sorted(m.get("state") for c in status for m in c.get("machines", [])) if isinstance(status, list) else []
    check("DS5", "the dashboard serves on 127.0.0.1 at the given port: a page that asks every 30 seconds while open, and a status read of this Mac",
          ("http://127.0.0.1:%d" % port) in first and page and "setInterval(read, 30000)" in page and states == ["failed", "failed", "idle"],
          "%s | %s | %s" % (first, str(status)[:400], (page or "")[:100]))
    check("DS6", "Ctrl-C stops the dashboard cleanly (exit 0, Stopped.)", d.returncode == 0 and "Stopped." in rest, "%s %s" % (d.returncode, rest))
    check("DS7", "no read path called Lark: the stand-in lark-cli was never run", not os.path.exists(trap),
          open(trap).read() if os.path.exists(trap) else "")
    src = open(os.path.join(SHARED, "dashboard.py")).read() + open(ls).read()
    check("DS8", "the dashboard and local_status.py name no Lark command and no login check (no lark-cli, no --verify, no login_live)",
          "lark-cli" not in src.replace("never asks Lark", "") and "--verify" not in src and "login_live" not in src, "found one")


def main():
    schema = json.load(open(SCHEMA))
    cases = json.load(open(CASES))
    tmp = tempfile.mkdtemp(prefix="shared-accept-")
    try:
        js = part_u(tmp)
        py = part_p(cases, schema)
        part_x(js, py)
        part_b(schema)
        part_l(tmp)
        e = Env(tmp)
        seed_registry(e)
        e.person("alex", "gate-alex", "ou_alex_login", create=["tOrders"])
        e.person("dead", "gate-dead", "ou_dead_login", create=["tOrders"], dead=True)
        part_r(e, schema)
        part_q(e)
        part_w(e)
        part_m(tmp)
        part_lk(tmp)
        part_k()
        part_ds(tmp)
    finally:
        if all(r[2] for r in RESULTS):
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print("Kept for a look: %s" % tmp)
    passed = sum(1 for r in RESULTS if r[2])
    print("\n%d/%d checks passed" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
