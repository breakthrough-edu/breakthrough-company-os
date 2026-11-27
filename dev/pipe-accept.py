#!/usr/bin/env python3
"""
pipe-accept.py - acceptance for the Pipe (HCOS build step 8; Plan U37).

WHAT IT CHECKS
    Part A, the code and the contract (always runs, no network):
      A1  the vendored registry-schema.json carries Machine Registry 'Schedule'
          and 'Removed on' and the four Mirror receipt columns (U37 (1), (4));
          with --msb <my-second-brain checkout>, the copy equals its source.
      A2  the skill folder is laid out for `npx skills add`: SKILL.md in a
          same-named subfolder, its description quoted.
      A3  no prose in the shipped files uses an em dash or a double hyphen.

    Part B, pipe.py against a fake lark-cli, a fake Keychain and a local token
      server (always runs, no network): configure, check, every run outcome
      (first copy, second run writes nothing, one change, gone rows, hand
      imported rows, bad values to Error, duplicate refs, empty and short
      exports, XLSX with dates, the lark-base adapter), every refusal (schema
      version both ways, removed row, missing row, Actions without creates,
      a Source table, wrong receipt columns, no time zone, no Keychain item,
      protected paths, a busy lock, an unsettled file, a file that keeps
      failing), 429 retried, logs free of copied values, and prepare-schedule
      writing a plist without ever calling launchctl.

    Part S, the fault sweep (always runs, no network): a wrapper fails one
      lark-cli call at a time, at every position a clean run uses, in three
      modes (blip, outage, lost: the call takes effect and its answer never
      arrives), for a first copy and for a change copy. Each faulted run ends
      non-zero with a Next line and no traceback; a clean run after it ends
      exit 0; the Mirror then holds exactly what a run with no fault leaves
      (each Source Ref once, the same values); the file ends in Copied.

    Part L, live once on a free test org (only with --live): needs the Pipe's
      own app, its Secret in the login Keychain, and a registry made by
      my-second-brain's registry.py (state file). A manual-export Pipe copies
      a test CSV into the ZZ-TEST Mirror; the Chief reads it back with
      their own identity; a second run with the same rows changes nothing;
      the Machine Registry row reads back.

    $ python3 dev/pipe-accept.py
    $ python3 dev/pipe-accept.py --msb <path to your my-second-brain checkout>
    $ python3 dev/pipe-accept.py --live --registry-state <state> --table-id <tbl> \\
          --name "<Machine Registry name>" --app-id cli_... --profile hcos-founder

EXIT
    0 every check passed · 1 a check failed (each FAIL line says which)
"""
import argparse
import copy
import fcntl
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "breakthrough-company-os"
PIPE_DIR = SKILL / "scripts" / "pipe"
PIPE = PIPE_DIR / "pipe.py"
SCHEMA = PIPE_DIR / "registry-schema.json"
FIX = REPO / "dev" / "fixtures" / "pipe"
FAKE = FIX / "fake-lark-cli.py"
NTH = FIX / "nth-fail-lark-cli.py"
SECURITY = FIX / "fake-security.sh"
NAME = "ZZ Test Shop pipe"
TZ = "Asia/Kuala_Lumpur"

passes, failures = [], []


def ok(name, detail=""):
    passes.append((name, detail))


def fail(name, detail):
    failures.append((name, detail))


def check(name, cond, detail_ok, detail_fail):
    (ok if cond else fail)(name, detail_ok if cond else detail_fail)


# [part A]

def part_a(msb):
    s = json.loads(SCHEMA.read_text())
    machine = [f["name"] for f in s["registries"]["machine"]["fields"]]
    check("A1 Machine Registry has Schedule and Removed on", "Schedule" in machine and "Removed on" in machine,
          "both", str(machine))
    stamp = {f["name"]: f["lark"] for f in s.get("mirror_table_stamp", {}).get("fields", [])}
    check("A1 the four receipt columns", list(stamp) == ["Source Ref", "Sync Status", "Last Synced", "Sync Note"]
          and [o["name"] for o in stamp["Sync Status"]["options"]] == ["Imported by hand", "Synced", "Error"],
          "Source Ref, Sync Status (3 options), Last Synced, Sync Note", str(list(stamp)))
    if msb:
        src = Path(msb) / "my-second-brain" / "scripts" / "registry" / "registry-schema.json"
        check("A1 the copy equals my-second-brain's", src.exists() and src.read_bytes() == SCHEMA.read_bytes(),
              str(src), "DRIFT: run dev/sync-registry-schema.py --msb %s" % msb)
    sys.path.insert(0, str(PIPE_DIR))
    import pipe as pipe_mod
    kc = s.get("pipe_keychain", {})
    wrong = {n: pipe_mod.keychain_item(n, kc) for n, want in kc.get("examples", {}).items()
             if pipe_mod.keychain_item(n, kc) != (kc["service"], want)}
    check("A4 pipe.py reads its Keychain item by the schema's rule and follows its examples",
          kc.get("examples") and not wrong, "%d examples" % len(kc.get("examples", {})), "misread: %s" % wrong)
    if msb:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "registry", str(Path(msb) / "my-second-brain" / "scripts" / "registry" / "registry.py"))
        reg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reg)
        names = ["X pipe"] + list(kc.get("examples", {}))
        drift = []
        for n in names:
            for route in ("manual-export", "api"):
                want = "Air, login Keychain item %s / %s" % pipe_mod.keychain_item(n, kc)
                if route == "api":
                    want += "; the source app's: %s / %s" % pipe_mod.keychain_item(n, kc, source=True)
                got = reg.pipe_key_location(s, n, "Air", route)
                if got != want:
                    drift.append("%s (%s): row says %r, the Pipe reads %r" % (n, route, got, want))
        check("A5 a Pipe named 'X pipe': the Machine Registry Key location names exactly the item the Pipe reads",
              not drift, "%d names, both routes" % len(names), " | ".join(drift[:3]))
    sk = SKILL / "SKILL.md"
    head = sk.read_text().split("---")[1] if sk.exists() else ""
    m = re.search(r'^description:\s*(.+)$', head, re.M)
    check("A2 SKILL.md in a same-named subfolder, description quoted",
          sk.exists() and m is not None and m.group(1).strip().startswith('"') and "name: breakthrough-company-os" in head,
          str(sk.relative_to(REPO)), "missing, or description not in quotes")
    bad = []
    for p in list(SKILL.rglob("*.md")) + [REPO / "README.md"]:
        if not p.exists():
            bad.append("%s missing" % p.relative_to(REPO))
            continue
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if "—" in line or "–" in line or re.search(r"(?<![`\w-])--(?![\w`-])", line):
                bad.append("%s:%d" % (p.relative_to(REPO), i))
    check("A3 no em dash or double hyphen in prose", not bad, "clean", ", ".join(bad[:5]))


# [fixtures]

class TokenServer:
    def __init__(self):
        self.count = 0
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                outer.count += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                good = body.get("app_secret") in ("fake-secret", "fake-source-secret")
                ans = {"code": 0, "tenant_access_token": "t-fake-%d" % outer.count, "expire": 7200} if good \
                    else {"code": 10014, "msg": "app secret invalid"}
                data = json.dumps(ans).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/token" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


def receipt_fields(schema):
    return [dict(f["lark"], id="fld%s" % i) for i, f in enumerate(schema["mirror_table_stamp"]["fields"])]


def seed(schema, extra_rows=None):
    reg, hub, src = "basREG", "basHUB", "basSRC"
    business = [{"id": "fldA", "name": "Order No", "type": "text"},
                {"id": "fldB", "name": "Customer", "type": "text"},
                {"id": "fldC", "name": "Amount", "type": "number"},
                {"id": "fldD", "name": "Order Date", "type": "datetime", "style": {"format": "yyyy-MM-dd"}},
                {"id": "fldE", "name": "Status", "type": "select",
                 "options": [{"name": "Open"}, {"name": "Paid"}, {"name": "Cancelled"}]}]
    mirror = {"name": "ZZ Orders", "fields": business + receipt_fields(schema), "records": {}}
    if extra_rows:
        mirror["records"].update(extra_rows)
    return {"seq": 100, "bases": {
        reg: {"name": "ZZ Registry", "tables": {
            "tblINFO": {"name": "Registry Info", "fields": [{"name": "Schema version", "type": "number"},
                                                             {"name": "Data Hub base", "type": "text"}],
                        "records": {"recI": {"Schema version": schema["schema_version"], "Data Hub base": hub}}},
            "tblTREG": {"name": "Table Registry", "fields": [{"name": "Table", "type": "text"},
                                                             {"name": "Table ID", "type": "text"},
                                                             {"name": "Role", "type": "select",
                                                              "options": [{"name": "Source"}, {"name": "Mirror"}]}],
                        "records": {"recT": {"Table": "ZZ Orders", "Table ID": "tblMIR", "Role": ["Mirror"]}}},
            "tblMREG": {"name": "Machine Registry", "fields": [
                {"name": n, "type": t} for n, t in (("Name", "text"), ("Kind", "select"), ("Route", "select"),
                                                    ("Actions", "text"), ("Removed on", "datetime"))],
                        "records": {"recM": {"Name": NAME, "Kind": ["Pipe"], "Route": ["manual-export"],
                                             "Actions": "creates ZZ Orders\nchanges ZZ Orders"},
                                    "recR": {"Name": "Old pipe", "Kind": ["Pipe"], "Route": ["api"],
                                             "Actions": "creates ZZ Orders",
                                             "Removed on": "2026-11-01T00:00:00.000+08:00"}}}}},
        hub: {"name": "ZZ Data Hub", "time_zone": TZ, "tables": {"tblMIR": mirror}},
        src: {"name": "ZZ Other Lark", "time_zone": TZ, "tables": {"tblSRC": {
            "name": "Orders there", "fields": business[:3] + [business[4]], "records": {}}}}}}


class Env:
    def __init__(self, tmp, schema, server, lark_bin=FAKE, extra_rows=None, route="manual-export"):
        self.tmp = Path(tmp)
        self.fake = self.tmp / "lark.json"
        self.fake.write_text(json.dumps(seed(schema, extra_rows)))
        self.calls = self.tmp / "calls.jsonl"
        self.home = self.tmp / "home"
        self.logs = self.tmp / "logs"
        self.drop_root = self.tmp / "pipes" / NAME
        self.state = self.tmp / "registry-state.json"
        self.state.write_text(json.dumps({"complete": True, "registry_base": {"token": "basREG"},
                                          "data_hub_base": {"token": "basHUB"},
                                          "tables": {"info": "tblINFO", "table": "tblTREG", "machine": "tblMREG"}}))
        self.env = dict(os.environ, FAKE_LARK_STATE=str(self.fake), FAKE_LARK_CALLS=str(self.calls),
                        FAKE_SECRETS="pipe-zz-test-shop-pipe=fake-secret,pipe-zz-test-shop-pipe-source=fake-source-secret",
                        NTH_COUNTER=str(self.tmp / "n"), NTH_MODE="none")
        args = ["configure", "--home", str(self.home), "--name", NAME, "--software", "ZZ Test Shop",
                "--registry-state", str(self.state), "--table-id", "tblMIR", "--route", route,
                "--app-id", "cli_zzpipe", "--source-ref", "Order No",
                "--column", "Customer=Customer", "--column", "Amount=Amount", "--column", "Order Date=Order Date",
                "--column", "Status=Status", "--date-format", "Order Date=%d/%m/%Y",
                "--drop-root", str(self.drop_root), "--settle-seconds", "0",
                "--lark-cmd", sys.executable, str(lark_bin), "--log-dir", str(self.logs),
                "--token-url", server.url, "--security-bin", str(SECURITY), "--retry-sleep", "0"]
        if route == "api":
            args += ["--source-base", "basSRC", "--source-table", "tblSRC", "--source-app-id", "cli_zzsource"]
        self.configured = self.pipe(*args)

    def pipe(self, *args, script=PIPE):
        p = subprocess.run([sys.executable, str(script)] + list(args), capture_output=True, text=True, env=self.env)
        return p.returncode, p.stdout + p.stderr

    def run(self, *extra):
        return self.pipe("run", "--home", str(self.home), *extra)

    def lark(self):
        return json.loads(self.fake.read_text())

    def set_lark(self, s):
        self.fake.write_text(json.dumps(s))

    def mirror(self):
        return self.lark()["bases"]["basHUB"]["tables"]["tblMIR"]["records"]

    def by_ref(self):
        out = {}
        for rid, r in self.mirror().items():
            out.setdefault(r.get("Source Ref"), []).append(r)
        return out

    def drop(self, name, text):
        d = self.drop_root / "Drop exports here"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)

    def writes(self):
        if not self.calls.exists():
            return 0
        return sum(1 for l in self.calls.read_text().splitlines()
                   if json.loads(l)["args"][1] in ("+record-batch-create", "+record-batch-update"))

    def reset_calls(self):
        if self.calls.exists():
            self.calls.unlink()


CSV1 = ("Order No,Customer,Amount,Order Date,Status\n"
        "SO-1,Kim Lee Builders,1200.50,03/11/2026,Open\n"
        "SO-2,Tan Hardware,\"2,400\",04/11/2026,Paid\n"
        "SO-3,Wong Trading,99,05/11/2026,Open\n")
CSV1_REORDERED = ("Order No,Customer,Amount,Order Date,Status\n"
                  "SO-3,Wong Trading,99,05/11/2026,Open\n"
                  "SO-1,Kim Lee Builders,1200.50,03/11/2026,Open\n"
                  "SO-2,Tan Hardware,2400,04/11/2026,Paid\n")
CSV_CHANGED = CSV1.replace("SO-3,Wong Trading,99,", "SO-3,Wong Trading,150,")
CSV_SHORT = "\n".join(CSV1.strip().splitlines()[:3]) + "\n"


def make_xlsx(path):
    def cell(ref, v, style=None):
        if isinstance(v, str):
            return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, v)
        return '<c r="%s"%s><v>%s</v></c>' % (ref, ' s="1"' if style else "", v)
    rows = [["Order No", "Customer", "Amount", "Order Date", "Status"],
            ["SO-7", "Lim Steel", 310.25, (46000, True), "Open"],
            ["SO-8", "Ong Paint", 42, (46001, True), "Paid"]]
    xml_rows = []
    for i, r in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(r):
            ref = "%s%d" % ("ABCDE"[j], i)
            cells.append(cell(ref, v[0], True) if isinstance(v, tuple) else cell(ref, v))
        xml_rows.append('<row r="%d">%s</row>' % (i, "".join(cells)))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", '<workbook %s %s><sheets><sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>' % (ns, rns))
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/styles.xml", '<styleSheet %s><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>' % ns)
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet %s><sheetData>%s</sheetData></worksheet>' % (ns, "".join(xml_rows)))


def strip_synced(records):
    """The Mirror without the time a copy was taken, keyed by Source Ref."""
    out = {}
    for r in records.values():
        out.setdefault(r.get("Source Ref"), []).append({k: v for k, v in r.items() if k != "Last Synced"})
    return out


# [part B]

def part_b(schema, server):
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        code, out = e.configured
        check("B1 configure", code == 0 and (e.home / "config.json").exists() and (e.home / "mapping.json").exists()
              and (e.drop_root / "Drop exports here").is_dir(), "config, mapping, drop folder", out[-300:])
        cfg = json.loads((e.home / "config.json").read_text())
        check("B1 no secret in the config", "fake-secret" not in json.dumps(cfg), "App ID and Keychain account only",
              "the secret leaked into config.json")
        check("B1 the config names the Keychain item the schema's rule gives",
              (cfg["auth"]["keychain_service"], cfg["auth"]["keychain_account"])
              == ("breakthrough-company-os", "pipe-zz-test-shop-pipe"), cfg["auth"]["keychain_account"], str(cfg["auth"]))

        code, out = e.pipe("check", "--home", str(e.home))
        check("B2 check", code == 0 and out.startswith("CHECKED:") and "add rows to and change rows in" in out,
              out.strip().splitlines()[0], "exit %s: %s" % (code, out[-400:]))
        calls = [json.loads(l) for l in e.calls.read_text().splitlines()]
        check("B2 every lark-cli call as its own app: --as bot, a tenant token, no profile",
              calls and all(c["as"] == "bot" and c["tat"] and not c["profile"] for c in calls),
              "%d calls" % len(calls), str([c for c in calls if not (c["as"] == "bot" and c["tat"])][:2]))

        code, out = e.run()
        check("B3 nothing dropped: up to date", code == 0 and out.startswith("UP TO DATE:"), out.strip(), out[-300:])

        e.drop("orders-1.csv", CSV1)
        e.reset_calls()
        code, out = e.run()
        m = e.by_ref()
        check("B4 first copy", code == 0 and out.startswith("COPIED:") and "3 new" in out and len(m) == 3
              and all(len(v) == 1 and v[0]["Sync Status"] == ["Synced"] and v[0].get("Last Synced") for v in m.values()),
              out.strip().splitlines()[0], "exit %s: %s | %s" % (code, out[-300:], m))
        so2 = (m.get("SO-2") or [{}])[0]
        check("B4 values typed: number with a thousands comma, date in the Data Hub's zone, select",
              so2.get("Amount") == 2400 and so2.get("Order Date") == "2026-11-04T00:00:00.000+08:00"
              and so2.get("Status") == ["Paid"], "SO-2 reads 2400, 2026-11-04+08:00, Paid", str(so2))
        copied = list((e.drop_root / "Copied").iterdir())
        check("B4 the file moved to Copied, nothing deleted", len(copied) == 1 and "orders-1.csv" in copied[0].name
              and not list((e.drop_root / "Drop exports here").iterdir()), copied[0].name if copied else "", str(copied))
        st = json.loads((e.home / "status.json").read_text())
        check("B4 status.json", st["last_run"]["exit"] == 0 and st.get("last_good"), st["last_run"]["line"][:80], str(st))

        before = copy.deepcopy(e.mirror())
        e.drop("orders-1 again.csv", CSV1)
        e.reset_calls()
        code, out = e.run()
        check("B5 the same file again: moved as 'same file', nothing written",
              code == 0 and e.writes() == 0 and e.mirror() == before and "same file" in out
              and any("same file as" in p.name for p in (e.drop_root / "Copied").iterdir()),
              out.strip(), "exit %s writes %d: %s" % (code, e.writes(), out[-300:]))

        e.drop("orders-2.csv", CSV1_REORDERED)
        e.reset_calls()
        code, out = e.run()
        check("B6 second run with the same records: nothing written, Last Synced untouched",
              code == 0 and out.startswith("UP TO DATE:") and e.writes() == 0 and e.mirror() == before,
              out.strip().splitlines()[0], "exit %s writes %d: %s" % (code, e.writes(), out[-300:]))

        e.drop("orders-3.csv", CSV_CHANGED)
        e.reset_calls()
        code, out = e.run()
        after = e.mirror()
        changed = [rid for rid in after if after[rid] != before.get(rid)]
        check("B7 one changed record: only its row is written",
              code == 0 and "1 changed" in out and len(changed) == 1 and after[changed[0]]["Amount"] == 150
              and after[changed[0]]["Source Ref"] == "SO-3", out.strip().splitlines()[0],
              "exit %s, changed rows %s: %s" % (code, changed, out[-300:]))

        before = copy.deepcopy(e.mirror())
        e.drop("orders-4.csv", CSV_SHORT.replace("Wong", "x"))
        code, out = e.run()
        m = e.by_ref()
        check("B8 a record missing from a whole export gets one Sync Note, never removed",
              code == 0 and len(m) == 3 and m["SO-3"][0].get("Sync Note", "").startswith("Not in ZZ Test Shop's latest copy since")
              and m["SO-3"][0]["Amount"] == 150, out.strip().splitlines()[0], "%s | %s" % (out[-300:], m.get("SO-3")))
        e.drop("orders-5.csv", CSV_SHORT.replace("Wong", "x") + "\n")
        e.reset_calls()
        code, out = e.run()
        check("B8 the note is written once", code == 0 and e.writes() == 0, out.strip().splitlines()[0],
              "writes %d: %s" % (e.writes(), out[-200:]))
        e.drop("orders-6.csv", CSV_CHANGED + "\n")
        code, out = e.run()
        m = e.by_ref()
        check("B8 a record back in the export loses its note", code == 0 and not m["SO-3"][0].get("Sync Note"),
              out.strip().splitlines()[0], str(m["SO-3"]))

        log = (e.logs / "zz-test-shop-pipe.log").read_text()
        check("B30 the log holds no copied value", not any(x in log for x in ("Kim Lee", "Tan Hardware", "1200.5", "2400")),
              "counts and ids only", "a value leaked into the log")

    # B9 hand-imported rows become Synced, matched on Source Ref (no second row)
    with tempfile.TemporaryDirectory() as tmp:
        hand = {"rec900": {"Source Ref": "SO-1", "Customer": "Kim Lee Builders", "Amount": 1200.5,
                           "Order Date": "2026-11-03T00:00:00.000+08:00", "Status": ["Open"],
                           "Sync Status": ["Imported by hand"], "Last Synced": "2026-11-01T00:00:00.000+08:00"}}
        e = Env(tmp, schema, server, extra_rows=hand)
        e.drop("orders.csv", CSV1)
        code, out = e.run()
        m = e.by_ref()
        check("B9 a hand-imported row becomes Synced, no second row",
              code == 0 and len(m["SO-1"]) == 1 and m["SO-1"][0]["Sync Status"] == ["Synced"] and "1 changed" in out,
              out.strip().splitlines()[0], "%s | %s" % (out[-300:], m.get("SO-1")))

    # B10 bad values go to Error; the rest is copied; exit 6 with Next
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        e.drop("bad.csv", CSV1 + "SO-4,Lim,abc,06/11/2026,Open\nSO-5,Ong,10,07/11/2026,Refunded\n")
        code, out = e.run()
        m = e.by_ref()
        check("B10 bad values: Error rows with a plain Sync Note, the rest copied, exit 6 with Next",
              code == 6 and "Next:" in out and m["SO-4"][0]["Sync Status"] == ["Error"]
              and "'Amount' is not a number" in m["SO-4"][0]["Sync Note"]
              and "'Status' has a value that is not one of its options" in m["SO-5"][0]["Sync Note"]
              and "abc" not in m["SO-4"][0]["Sync Note"] and m["SO-1"][0]["Sync Status"] == ["Synced"],
              out.strip().splitlines()[0][:120], "exit %s: %s | %s" % (code, out[-300:], {k: v for k, v in m.items() if k in ("SO-4", "SO-5")}))
        e.drop("fixed.csv", CSV1 + "SO-4,Lim,40,06/11/2026,Open\nSO-5,Ong,10,07/11/2026,Paid\n")
        code, out = e.run()
        m = e.by_ref()
        check("B10 fixed at the source: the Error rows become Synced", code == 0 and m["SO-4"][0]["Sync Status"] == ["Synced"]
              and not m["SO-4"][0].get("Sync Note"), out.strip().splitlines()[0], str(m.get("SO-4")))

    # B11 XLSX with date cells
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        d = e.drop_root / "Drop exports here"
        make_xlsx(d / "orders.xlsx")
        code, out = e.run()
        m = e.by_ref()
        check("B11 XLSX: numbers and date cells", code == 0 and m.get("SO-7") and m["SO-7"][0]["Amount"] == 310.25
              and m["SO-7"][0]["Order Date"] == "2025-12-09T00:00:00.000+08:00", out.strip().splitlines()[0],
              "%s | %s" % (out[-300:], m.get("SO-7")))

    # B12 to B14 source problems
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        e.drop("dup.csv", CSV1 + "SO-1,Someone else,1,01/11/2026,Open\n")
        code, out = e.run()
        m = e.by_ref()
        check("B12 a Source Ref twice in the export: that record is not copied, exit 6",
              code == 6 and "SO-1" not in m and len(m) == 2 and "Next:" in out, out.strip().splitlines()[0][:120], out[-300:])
        e.drop("empty.csv", "Order No,Customer,Amount,Order Date,Status\n")
        before = copy.deepcopy(e.mirror())
        code, out = e.run()
        check("B13 an export with no records: exit 5, nothing marked", code == 5 and e.mirror() == before and "Next:" in out,
              out.strip().splitlines()[0], out[-300:])
        (e.drop_root / "Drop exports here" / "empty.csv").unlink()
        e.drop("short.csv", "Order No,Customer,Amount\nSO-9,A,1\n")
        code, out = e.run()
        check("B14 an export missing a mapped column: exit 5, nothing written", code == 5 and "'Order Date'" in out
              and e.mirror() == before, out.strip().splitlines()[0], out[-300:])
        for _ in range(2):
            e.run()
        check("B29 a file that fails three runs moves to Needs a look",
              (e.drop_root / "Needs a look" / "short.csv").exists(), "moved", str(list(e.drop_root.rglob("*"))))

    # B15 to B22 refusals, each on a fresh fake
    def refused(label, mutate, want_code, want_words, files=True):
        with tempfile.TemporaryDirectory() as tmp:
            e = Env(tmp, schema, server)
            if files:
                e.drop("orders.csv", CSV1)
            s = e.lark()
            mutate(s, e)
            e.set_lark(s)
            e.reset_calls()
            code, out = e.run()
            check(label, code == want_code and want_words in out and "Next:" in out and e.writes() == 0
                  and "Traceback" not in out and "fake-secret" not in out,
                  "exit %d: %s" % (code, out.strip().splitlines()[0][:110]),
                  "exit %s writes %d: %s" % (code, e.writes(), out[-400:]))

    info = lambda s: s["bases"]["basREG"]["tables"]["tblINFO"]["records"]["recI"]
    machine = lambda s: s["bases"]["basREG"]["tables"]["tblMREG"]["records"]["recM"]
    refused("B15 registry newer than this code: exit 4, update this side",
            lambda s, e: info(s).update({"Schema version": schema["schema_version"] + 1}), 4, "update this side")
    refused("B15 registry older than this code: exit 4, update the registry",
            lambda s, e: info(s).update({"Schema version": schema["schema_version"] - 1}), 4, "update the registry")
    refused("B16 a removed Pipe does not run", lambda s, e: machine(s).update(
        {"Removed on": "2026-11-14T00:00:00.000+08:00"}), 2, "was removed on 2026-11-14")
    refused("B17 no Machine Registry row: does not run",
            lambda s, e: machine(s).update({"Name": "someone else"}), 2, "has 0 rows named")
    refused("B18 Actions without creates: refused before any write",
            lambda s, e: machine(s).update({"Actions": "changes ZZ Orders"}), 2, "do not let this Pipe add rows")
    refused("B19 a Source table is never written",
            lambda s, e: s["bases"]["basREG"]["tables"]["tblTREG"]["records"]["recT"].update({"Role": ["Source"]}),
            2, "writes Mirror tables only")

    def bad_receipt(s, e):
        for f in s["bases"]["basHUB"]["tables"]["tblMIR"]["fields"]:
            if f["name"] == "Sync Status":
                f["options"] = [{"name": "Synced"}]
    refused("B20 receipt columns not as the schema: names stamp-mirror-table", bad_receipt, 2, "stamp-mirror-table")
    refused("B21 no time zone on the Data Hub", lambda s, e: s["bases"]["basHUB"].pop("time_zone"), 2, "time-zone")

    def no_secret(s, e):
        e.env["FAKE_SECRETS"] = "someone=else"
        tok = e.home / "pipe-token.json"
        if tok.exists():
            tok.unlink()
    refused("B22 no Keychain item: says how the owner types it, prints no secret", no_secret, 2,
            "security add-generic-password -U -s breakthrough-company-os -a pipe-zz-test-shop-pipe -w")
    def stale_account(s, e):
        cfg = json.loads((e.home / "config.json").read_text())
        cfg["auth"]["keychain_account"] = "pipe-zz-test-shop"
        (e.home / "config.json").write_text(json.dumps(cfg))
    refused("B22 a config whose Keychain item is not the rule's: refused, configure again", stale_account, 2,
            "run configure again")
    refused("B22 the app cannot see the Data Hub: exit 3 names share-to-app",
            lambda s, e: e.env.update(FAKE_LARK_DENY="basHUB"), 3, "share-to-app")

    # B23 protected paths, B24 lock, B25 unsettled file, B31 429, B32 status
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        doc = os.path.expanduser("~/Documents/zz-pipe-accept-never-created")
        code, out = e.pipe("configure", "--home", str(e.tmp / "home2"), "--name", NAME, "--registry-state", str(e.state),
                           "--table-id", "tblMIR", "--route", "manual-export", "--app-id", "cli_zzpipe",
                           "--source-ref", "Order No", "--column", "Customer=Customer", "--drop-root", doc)
        check("B23 configure refuses a drop folder inside ~/Documents", code == 2 and "inside" in out and not os.path.exists(doc),
              out.strip().splitlines()[0], out[-300:])
        cfg = json.loads((e.home / "config.json").read_text())
        cfg["files"]["drop"] = os.path.join(doc, "Drop exports here")
        (e.home / "config.json").write_text(json.dumps(cfg))
        code, out = e.run("--scheduled")
        check("B23 a scheduled run refuses a path inside ~/Documents before opening it",
              code == 2 and "schedule cannot open" in out and not os.path.exists(doc), out.strip().splitlines()[0], out[-300:])
        cfg["files"]["drop"] = str(e.drop_root / "Drop exports here")
        cfg["files"]["settle_seconds"] = 3600
        (e.home / "config.json").write_text(json.dumps(cfg))
        e.drop("fresh.csv", CSV1)
        code, out = e.run()
        check("B25 a file still being written is not read", code == 0 and "waiting for fresh.csv" in out and not e.mirror(),
              out.strip(), out[-300:])
        cfg["files"]["settle_seconds"] = 0
        (e.home / "config.json").write_text(json.dumps(cfg))
        with open(e.home / "run.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out = e.run()
        check("B24 a second run while one is busy: SKIPPED", code == 0 and out.startswith("SKIPPED:") and not e.mirror(),
              out.strip(), out[-300:])
        flag = e.tmp / "rate-once"
        e.env["FAKE_RATE_ONCE"] = str(flag)
        wrapper = e.tmp / "rate.py"
        wrapper.write_text(
            "import os,subprocess,sys,json\n"
            "f=os.environ['FAKE_RATE_ONCE']\n"
            "if sys.argv[1:3]==['base','+record-batch-create'] and not os.path.exists(f):\n"
            "    open(f,'w').write('1'); print(json.dumps({'ok':False,'error':{'code':99991400,'message':'request trigger frequency limit (429)'}})); sys.exit(1)\n"
            "sys.exit(subprocess.call([sys.executable,%r]+sys.argv[1:]))\n" % str(FAKE))
        cfg["lark_cmd"] = [sys.executable, str(wrapper)]
        (e.home / "config.json").write_text(json.dumps(cfg))
        code, out = e.run()
        check("B31 a 429 is retried and the run completes", code == 0 and flag.exists() and len(e.by_ref()) == 3,
              out.strip().splitlines()[0], out[-300:])
        code, out = e.pipe("status", "--home", str(e.home))
        check("B32 status reads the last run", code == 0 and "Last good run" in out, out.strip().splitlines()[0], out[-300:])

    # B28 the lark-base adapter (route api)
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server, route="api")
        s = e.lark()
        s["bases"]["basREG"]["tables"]["tblMREG"]["records"]["recM"]["Route"] = ["api"]
        src = s["bases"]["basSRC"]["tables"]["tblSRC"]["records"]
        src["recS1"] = {"Order No": "LB-1", "Customer": "Sister Co", "Amount": 77, "Status": ["Open"]}
        src["recS2"] = {"Order No": "LB-2", "Customer": "Sister Co", "Amount": 12.5, "Status": ["Paid"]}
        e.set_lark(s)
        cfg = json.loads((e.home / "config.json").read_text())
        mp = json.loads((e.home / "mapping.json").read_text())
        mp["columns"].pop("Order Date")
        (e.home / "mapping.json").write_text(json.dumps(mp))
        code, out = e.run()
        m = e.by_ref()
        check("B28 lark-base adapter (route api) copies another Base's table", code == 0 and m.get("LB-1")
              and m["LB-1"][0]["Amount"] == 77 and m["LB-2"][0]["Status"] == ["Paid"], out.strip().splitlines()[0], out[-300:])
        code, out = e.run()
        check("B28 a second read of the same table writes nothing", code == 0 and out.startswith("UP TO DATE:"),
              out.strip().splitlines()[0], out[-300:])
        check("B28 the source read uses the source app's own token", cfg["source"]["auth"]["keychain_account"]
              == "pipe-zz-test-shop-pipe-source", "a second Keychain item", str(cfg.get("source")))

    # B26, B27 prepare-schedule writes files only; the scheduled copy runs
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server)
        shim = e.tmp / "bin"
        shim.mkdir()
        marker = e.tmp / "launchctl-called"
        (shim / "launchctl").write_text("#!/bin/sh\ntouch %s\nexit 1\n" % marker)
        (shim / "launchctl").chmod(0o755)
        e.env["PATH"] = "%s:%s" % (shim, e.env["PATH"])
        # A real install's lark-cli lives outside ~/Documents; so does this copy of the fake.
        shutil.copy2(FAKE, e.tmp / "fake-lark-cli.py")
        cfg = json.loads((e.home / "config.json").read_text())
        cfg["lark_cmd"] = [sys.executable, str(e.tmp / "fake-lark-cli.py")]
        (e.home / "config.json").write_text(json.dumps(cfg))
        code, out = e.pipe("prepare-schedule", "--home", str(e.home), "--python", sys.executable)
        plists = list(e.home.glob("*.plist"))
        import plistlib
        p = plistlib.loads(plists[0].read_bytes()) if plists else {}
        check("B26 prepare-schedule writes a plist and loads nothing",
              code == 0 and not marker.exists() and p.get("Label") == "com.breakthrough-company-os.pipe.zz-test-shop-pipe"
              and p["ProgramArguments"][1] == str(e.home / "code" / "pipe.py") and p.get("WatchPaths")
              and p.get("StartInterval") == 3600 and "launchctl bootstrap" in out
              and all((e.home / "code" / f).exists() for f in ("pipe.py", "adapters.py", "xlsx_reader.py", "registry-schema.json")),
              "plist, code copy, printed lines, launchctl never called", "exit %s: %s | %s" % (code, out[-300:], p))
        check("B26 the plist's own paths are outside ~/Documents",
              not any("/Documents/" in str(x) for x in [p.get("WorkingDirectory"), p.get("StandardOutPath")] + p.get("ProgramArguments", [])),
              "clean", str(p))
        e.drop("orders.csv", CSV1)
        code, out = e.pipe("run", "--home", str(e.home), "--scheduled", script=e.home / "code" / "pipe.py")
        check("B27 the scheduled copy runs", code == 0 and out.startswith("COPIED:"), out.strip().splitlines()[0], out[-300:])


# [part S]

def sweep_case(schema, server, name, prepare, final_csv):
    """prepare(env) brings a fresh env to the state before the run under test;
    final_csv is the file that run reads."""
    with tempfile.TemporaryDirectory() as tmp:
        e = Env(tmp, schema, server, lark_bin=NTH)
        prepare(e)
        e.drop("under-test.csv", final_csv)
        Path(e.env["NTH_COUNTER"]).write_text("0")
        code, out = e.run()
        n = int(Path(e.env["NTH_COUNTER"]).read_text())
        clean = strip_synced(e.mirror())
    if code != 0:
        fail("S %s clean run" % name, out[-300:])
        return
    ok("S %s clean run" % name, "%d lark-cli calls" % n)
    for mode in ("blip", "outage", "lost"):
        bad = []
        for at in range(1, n + 1):
            with tempfile.TemporaryDirectory() as tmp:
                e = Env(tmp, schema, server, lark_bin=NTH)
                prepare(e)
                e.drop("under-test.csv", final_csv)
                Path(e.env["NTH_COUNTER"]).write_text("0")
                e.env.update(NTH_MODE=mode, NTH_AT=str(at))
                c1, o1 = e.run()
                e.env.update(NTH_MODE="none")
                c2, o2 = e.run()
                where = "%s N=%d" % (mode, at)
                if "Traceback" in o1 + o2:
                    bad.append("%s crashed: %s" % (where, (o1 + o2)[-200:]))
                if c1 != 0 and "Next:" not in o1:
                    bad.append("%s stopped (exit %s) with no Next line: %s" % (where, c1, o1[-150:]))
                if c2 != 0:
                    bad.append("%s rerun exit %s: %s" % (where, c2, o2[-200:]))
                now = strip_synced(e.mirror())
                if now != clean:
                    dup = [k for k, v in now.items() if len(v) > 1]
                    bad.append("%s Mirror differs from a run with no fault%s" % (where, " (duplicates %s)" % dup if dup else ""))
                left = list((e.drop_root / "Drop exports here").iterdir())
                if left:
                    bad.append("%s file still in the drop folder after the rerun" % where)
        check("S %s %s at every call position" % (name, mode), not bad, "%d positions" % n,
              "%d problems: %s" % (len(bad), " | ".join(bad[:3])))


def part_s(schema, server):
    sweep_case(schema, server, "first copy", lambda e: None, CSV1)

    def seeded(e):
        e.env.update(NTH_MODE="none")
        e.drop("seed.csv", CSV1)
        code, out = e.run()
        assert code == 0, out
    sweep_case(schema, server, "change copy", seeded, CSV_SHORT.replace("1200.50", "1300"))


# [part L]

def lark_user(profile, args):
    p = subprocess.run(["lark-cli"] + args + ["--profile", profile, "--as", "user"], capture_output=True, text=True)
    text = p.stdout or p.stderr
    env = json.loads(text[text.find("{"):]) if "{" in text else {}
    if not env.get("ok"):
        raise RuntimeError("%s: %s" % (" ".join(args[:2]), json.dumps(env.get("error"))[:300]))
    return env.get("data") or {}


def mirror_as_founder(profile, hub, table):
    rows, offset = {}, 0
    while True:
        d = lark_user(profile, ["base", "+record-list", "--base-token", hub, "--table-id", table,
                                "--limit", "200", "--offset", str(offset), "--format", "json"])
        for rid, raw in zip(d.get("record_id_list") or [], d.get("data") or []):
            rows[rid] = dict(zip(d["fields"], raw))
        if not d.get("has_more") or not d.get("data"):
            return rows
        offset += len(d["data"])


def part_l(a):
    if a.profile in (None, "", "default") or a.profile.startswith("cli_a943"):
        fail("L profile", "Part L runs only with a named test profile, never the default")
        return
    st = json.loads(Path(a.registry_state).read_text())
    hub = st["data_hub_base"]["token"]
    home = Path(tempfile.mkdtemp(prefix="pipe-live-", dir=os.path.expanduser("~/Library/Caches")))
    drop_root = home / "pipes"
    lark_bin = shutil.which("lark-cli")
    node = shutil.which("node")
    p = subprocess.run([sys.executable, str(PIPE), "configure", "--home", str(home / "home"), "--name", a.name,
                        "--software", "ZZ Test Shop", "--registry-state", a.registry_state, "--table-id", a.table_id,
                        "--route", "manual-export", "--app-id", a.app_id, "--source-ref", "Order No",
                        "--column", "Customer=Customer", "--column", "Amount=Amount",
                        "--column", "Order Date=Order Date", "--column", "Status=Status",
                        "--date-format", "Order Date=%d/%m/%Y", "--drop-root", str(drop_root),
                        "--settle-seconds", "0", "--lark-bin", lark_bin, "--node-bin", node,
                        "--log-dir", str(home / "logs")], capture_output=True, text=True)
    check("L1 configure", p.returncode == 0, p.stdout.strip(), p.stdout + p.stderr)
    run = lambda: subprocess.run([sys.executable, str(PIPE), "run", "--home", str(home / "home")],
                                 capture_output=True, text=True)
    (drop_root / "Drop exports here" / "zz-live-1.csv").write_text(CSV1)
    r1 = run()
    check("L2 a manual-export Pipe copies the test CSV", r1.returncode == 0 and r1.stdout.startswith("COPIED:"),
          r1.stdout.strip(), r1.stdout + r1.stderr)
    rows = mirror_as_founder(a.profile, hub, a.table_id)
    refs = {}
    for rid, r in rows.items():
        refs.setdefault(str(r.get("Source Ref")), []).append(r)
    check("L3 the Chief reads the copy back with their own identity",
          all(len(refs.get(k, [])) == 1 for k in ("SO-1", "SO-2", "SO-3"))
          and refs["SO-2"][0].get("Amount") in (2400, 2400.0) and str(refs["SO-2"][0].get("Order Date", "")).startswith("2026-11-04"),
          "SO-1..3 once each, SO-2 2400 on 2026-11-04", json.dumps(refs, ensure_ascii=False)[:500])
    (drop_root / "Drop exports here" / "zz-live-2.csv").write_text(CSV1_REORDERED)
    r2 = run()
    rows2 = mirror_as_founder(a.profile, hub, a.table_id)
    check("L4 a second run with the same records changes nothing", r2.returncode == 0 and r2.stdout.startswith("UP TO DATE:")
          and rows2 == rows, r2.stdout.strip(), r2.stdout + r2.stderr)
    machine = st["tables"]["machine"]
    mrows = mirror_as_founder(a.profile, st["registry_base"]["token"], machine)
    mine = [r for r in mrows.values() if str(r.get("Name")).strip() == a.name]
    check("L5 the Machine Registry row reads back", len(mine) == 1 and not mine[0].get("Removed on")
          and "manual-export" in json.dumps(mine[0]), json.dumps(mine[0], ensure_ascii=False)[:300] if mine else "",
          str(mine))
    print("live working folder (kept for the record): %s" % home)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--msb", help="a my-second-brain checkout: the schema copy must equal its source")
    ap.add_argument("--skip-sweep", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--registry-state")
    ap.add_argument("--table-id")
    ap.add_argument("--name")
    ap.add_argument("--app-id")
    ap.add_argument("--profile")
    a = ap.parse_args()
    schema = json.loads(SCHEMA.read_text())
    server = TokenServer()
    part_a(a.msb)
    part_b(schema, server)
    if not a.skip_sweep:
        part_s(schema, server)
    if a.live:
        part_l(a)
    for n, d in passes:
        print("PASS - %s%s" % (n, (": " + d) if d else ""))
    for n, d in failures:
        print("FAIL - %s: %s" % (n, d))
    total = len(passes) + len(failures)
    print("\n%d checks, %d passed, %d failed%s" % (total, len(passes), len(failures),
                                                  "" if a.live else " (Part L not run: no --live)"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
