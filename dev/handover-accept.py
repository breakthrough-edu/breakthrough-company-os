#!/usr/bin/env python3
"""Acceptance of the leaving and Super Admin scripts (build step 22), offline, against fakes only.

    python3 dev/handover-accept.py [--msb <path to your my-second-brain checkout>]

Fakes: the Auditor's lark-cli (dev/fixtures/auditor/fake-lark-cli.py: the registry and the wiki as the
Auditor app sees them, read only), the Keychain (dev/fixtures/watcher/fake-security.sh), a throwaway HOME
and throwaway local and off-machine folders. Page XML is made by my-second-brain's own wiki-sync
converter (read from --msb, read only). Nothing here touches a real Lark, a real Keychain item or
~/Library.

Parts
    G  what handover.py takes from other scripts; the files keep the writing rules
    L  leave: every key to reset and why, the console steps in order, round D by hand, nothing written
    E  export: the subtree twice, fingerprints, both copies read back, never overwritten, refusals
    N  logins: the leaver's stored logins listed and removed through each machine's own verb, nobody else's
    S  super-admin: the tick, the grants, every gate app, the company computer's own apps from the kit
    K  leave --name: the kind (staff, Lead, Super Admin) from live rows, read as the Chief's own login when no
       Auditor is installed; the Confirmer rule; seats; staff reset no Secret
    V  verify --name: exit 1 on each miss, 0 when clean
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "breakthrough-company-os")
SCRIPTS = os.path.join(SKILL, "scripts")
HO = os.path.join(SCRIPTS, "handover")
AUD = os.path.join(SCRIPTS, "auditor")
FIX = os.path.join(ROOT, "dev", "fixtures", "auditor")
SEC = os.path.join(ROOT, "dev", "fixtures", "watcher", "fake-security.sh")
FOUNDER_FAKE = os.path.join(ROOT, "dev", "fixtures", "handover", "fake-lark-cli-founder.py")
NODE = shutil.which("node") or "/usr/local/bin/node"
SCHEMA = os.path.join(SCRIPTS, "pipe", "registry-schema.json")

APP = "cli_auditorapp1"
ACCOUNT = "auditor-auditor"
SECRET = "ASECRET-step22-never-printed"
RESULTS = []


def check(cid, what, cond, detail=""):
    RESULTS.append((cid, what, bool(cond)))
    print("%s %s %s%s" % ("PASS" if cond else "FAIL", cid, what, "" if cond else ": %s" % str(detail)[:700]))
    sys.stdout.flush()
    return bool(cond)


def jload(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def jsave(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(data, fh, ensure_ascii=False)


def lines(path):
    try:
        with open(path) as fh:
            return [json.loads(x) for x in fh if x.strip()]
    except OSError:
        return []


def converter(msb):
    sys.path.insert(0, os.path.join(msb, "my-second-brain", "scripts", "wiki-sync"))
    from wikisync.convert import convert_note  # noqa: E402
    return convert_note


class Env:
    """One throwaway company computer with the Auditor configured, and a leaver called Lee."""

    def __init__(self, convert):
        self.convert = convert
        self.tmp = tempfile.mkdtemp(prefix="h-")
        self.home_dir = os.path.join(self.tmp, "home")
        self.aud_home = os.path.join(self.home_dir, "Library", "Application Support", "breakthrough-company-os", "auditor")
        self.bin = os.path.join(self.tmp, "bin")
        self.lark_dir = os.path.join(self.tmp, "lark")
        self.lark_cfg = tempfile.mkdtemp(prefix="hl", dir="/tmp")
        self.state_file = os.path.join(self.tmp, "registry-state.json")
        self.token_file = os.path.join(self.tmp, "token.json")
        self.local = os.path.join(self.tmp, "backup-local")
        self.off = os.path.join(self.tmp, "backup-offsite")
        for d in (self.home_dir, self.bin, self.lark_dir, self.local, self.off):
            os.makedirs(d, exist_ok=True)
        for name, target in (("lark-cli", os.path.join(FIX, "fake-lark-cli.py")), ("security", SEC)):
            os.symlink(target, os.path.join(self.bin, name))
        os.symlink(NODE, os.path.join(self.bin, "node"))
        os.symlink(sys.executable, os.path.join(self.bin, "python3"))
        os.symlink(FOUNDER_FAKE, os.path.join(self.bin, "lark-cli-founder"))
        jsave(self.token_file, {"code": 0, "tenant_access_token": "t-auditor-1", "expire": 7200})
        jsave(self.state_file, {"complete": True, "company": "ZZ-TEST", "registry_base": {"token": "reg"}, "data_hub_base": {"token": "hub"},
                                "operations_base": {"token": "ops"}, "operations_tables": {"requests": "tblReq", "health": "tblHealth"},
                                "tables": {"info": "tblInfo", "machine": "tblMach", "table": "tblTab", "brain": "tblBrain", "staff": "tblStaff"}})
        self.fp = {}
        self.seed()

    def page(self, token, title, body, author="Lee"):
        fp = hashlib.sha256((title + body).encode()).hexdigest()[:12]
        self.fp[token] = fp
        xml, _ = self.convert("---\nowner: %s\nlast_verified: 2026-10-01\n---\n# %s\n\n%s\n" % (author, title, body), title, author, fp,
                              today="2026-11-01")
        return xml

    def seed(self):
        ms = lambda y, m, d: int(__import__("datetime").datetime(y, m, d).timestamp() * 1000)  # noqa: E731
        loc = lambda mach, acc: "%s, login Keychain item breakthrough-company-os / %s" % (mach, acc)  # noqa: E731
        reg = {
            "tblInfo": {"name": "Registry Info", "records": {"recI": {"Schema version": json.load(open(SCHEMA))["schema_version"], "Data Hub base": "hub"}}},
            "tblMach": {"name": "Machine Registry", "records": {
                "recM1": {"Name": "Auditor", "Kind": "Auditor", "Machine": "Office Mini", "Key account": "Fay",
                          "Key location": loc("Office Mini", "auditor-auditor")},
                "recM2": {"Name": "Xero pipe", "Kind": "Pipe", "Machine": "Office Mini", "Key account": "Fay", "Source": "Xero",
                          "Key location": loc("Office Mini", "pipe-xero-pipe") + "; the source app's: breakthrough-company-os / pipe-xero-pipe-source"},
                "recM3": {"Name": "Lee's Remote Port", "Kind": "Remote Port", "Machine": "Lee's MacBook", "Key account": "Lee",
                          "Key location": loc("Lee's MacBook", "remote-port-lee-s-remote-port")},
                "recM4": {"Name": "Orders watcher", "Kind": "Watcher", "Machine": "Office Mini", "Key account": "Fay",
                          "Confirmer": [{"id": "ou_lee"}], "Built by": [{"id": "ou_f"}], "Secret seen by": [{"id": "ou_f"}, {"id": "ou_lee"}],
                          "Key location": loc("Office Mini", "watcher-office-mini")},
                "recM5": {"Name": "Sales gate", "Kind": "Gate bot", "Machine": "Office Mini", "Key account": "Fay",
                          "Key location": loc("Office Mini", "gate-bot-sales-gate")},
                "recM6": {"Name": "Old Lee pipe", "Kind": "Pipe", "Machine": "Office Mini", "Key account": "Lee", "Removed on": ms(2026, 9, 1),
                          "Key location": loc("Office Mini", "pipe-old-lee-pipe")},
                "recM7": {"Name": "Hal's Remote Port", "Kind": "Remote Port", "Machine": "Hal's Mac", "Key account": "Hal",
                          "Key location": loc("Hal's Mac", "remote-port-hal-s-remote-port")}}},
            "tblTab": {"name": "Table Registry", "records": {}},
            "tblStaff": {"name": "Staff Roster", "records": {
                "recS1": {"Name": "Fay", "Person": [{"id": "ou_f"}], "Role": "Chief", "Status": "Active", "Super Admin": True},
                "recS2": {"Name": "Hal", "Person": [{"id": "ou_hal"}], "Role": "HOD", "Status": "Active"},
                "recS3": {"Name": "Lee", "Person": [{"id": "ou_lee"}], "Role": "Lead", "Status": "Active"},
                "recS4": {"Name": "Sam", "Person": [{"id": "ou_sam"}], "Union ID": "on_zzsam", "Role": "Staff", "Status": "Active"}}},
            "tblBrain": {"name": "Brain Registry", "records": {
                "recB1": {"Brain": "Fay", "Person": [{"id": "ou_f"}], "Role": "Founder", "Subtree root": "https://example.larksuite.com/wiki/rootF", "Status": "Active"},
                "recB2": {"Brain": "Hal", "Person": [{"id": "ou_hal"}], "Role": "Lead", "Subtree root": "https://example.larksuite.com/wiki/rootH", "Status": "Active"},
                "recB3": {"Brain": "Lee", "Person": [{"id": "ou_lee"}], "Role": "HOD", "Subtree root": "https://example.larksuite.com/wiki/rootL",
                          "Status": "Left", "Left on": ms(2026, 11, 19), "Caretaker": [{"id": "ou_f"}], "Successor due": ms(2026, 12, 19),
                          "Person app": "cli_leeownapp1"}}},
        }
        P = self.page
        nodes = {
            "rootF": {"space": "spF", "parent": "", "title": "Fay's brain", "owner": "ou_f", "sharing": "closed", "content": "<p></p>", "shared": True},
            "rootH": {"space": "spH", "parent": "", "title": "Hal's brain", "owner": "ou_f", "sharing": "closed", "content": "<p></p>"},
            "rootL": {"space": "spL", "parent": "", "title": "Lee's brain", "owner": "ou_f", "sharing": "closed", "content": "<p></p>", "shared": True},
            "lW": {"space": "spL", "parent": "rootL", "title": "Whole company", "owner": "ou_f", "sharing": "closed", "content": "<p></p>"},
            "lM": {"space": "spL", "parent": "rootL", "title": "Management only", "owner": "ou_f", "sharing": "closed", "content": "<p></p>"},
            "lSop": {"space": "spL", "parent": "lW", "title": "SOP", "owner": "ou_f", "sharing": "closed", "content": "<p></p>"},
            "pL1": {"space": "spL", "parent": "lSop", "title": "Quote SOP", "owner": "ou_f", "sharing": "closed", "content": P("pL1", "Quote SOP", "1. Ask.\n2. Price.")},
            "pL2": {"space": "spL", "parent": "pL1", "title": "Rush quotes", "owner": "ou_f", "sharing": "closed", "content": P("pL2", "Rush quotes", "Rush.")},
            "pL3": {"space": "spL", "parent": "lM", "title": "Pricing method", "owner": "ou_f", "sharing": "closed", "content": P("pL3", "Pricing method", "Margin first.")},
            "pL4": {"space": "spL", "parent": "lW", "title": "Archived · Old flow", "owner": "ou_f", "sharing": "closed", "content": P("pL4", "Old flow", "gone")},
            "pL5": {"space": "spL", "parent": "lW", "title": "Hand made page", "owner": "ou_lee", "sharing": "closed", "content": "<p>written in Lark by hand</p>"},
        }
        jsave(self.world_path, {"bases": {"reg": reg, "ops": {"tblReq": {"name": "Requests", "records": {}}}}, "readable_bases": ["reg", "ops"],
                                "writable_bases": ["ops"], "nodes": nodes, "spaces": {}})

    @property
    def world_path(self):
        return os.path.join(self.lark_dir, "world.json")

    def world(self):
        return jload(self.world_path, {})

    def edit(self, fn):
        w = self.world()
        fn(w)
        jsave(self.world_path, w)

    def env(self, **extra):
        e = {"HOME": self.home_dir, "PATH": "%s:/usr/bin:/bin" % self.bin, "USER": "tester", "LOGNAME": "tester", "SHELL": "/bin/zsh",
             "LANG": "en_US.UTF-8", "FAKE_LARK_DIR": self.lark_dir, "FAKE_SECRETS": "%s=%s" % (ACCOUNT, SECRET),
             "FAKE_SECURITY_LOG": os.path.join(self.tmp, "security.log"), "CI": "1"}
        e.update(extra)
        return e

    def run(self, script, *args, **extra):
        p = subprocess.run([sys.executable, script] + list(args), capture_output=True, text=True, env=self.env(**extra),
                           timeout=300, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout + p.stderr

    def h(self, *args, **extra):
        return self.run(os.path.join(HO, "handover.py"), *args, **extra)

    def configure_auditor(self):
        return self.run(os.path.join(AUD, "auditor.py"), "configure", "--home", self.aud_home, "--machine", "Office Mini", "--app-id", APP,
                        "--registry-state", self.state_file, "--base-url", "https://example.larksuite.com", "--lang", "en",
                        "--node-bin", os.path.join(self.bin, "node"), "--lark-bin", os.path.join(self.bin, "lark-cli"),
                        "--claude-bin", os.path.join(self.bin, "python3"), "--python-bin", sys.executable,
                        "--security-bin", os.path.join(self.bin, "security"), "--token-url", "file://" + self.token_file,
                        "--log-dir", os.path.join(self.tmp, "logs"), "--lark-config-dir", self.lark_cfg,
                        "--test-env", json.dumps({"FAKE_LARK_DIR": self.lark_dir}), "--no-model-checks")

    def writes(self):
        return lines(os.path.join(self.lark_dir, "writes.jsonl"))

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.lark_cfg, ignore_errors=True)


# [G]

DASH = re.compile(r"\u2014|\u2013| - |(?<![-\w])--(?![-\w])")


def part_g(e):
    sys.path.insert(0, HO)
    p = subprocess.run([sys.executable, "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location('h',sys.argv[1]);"
                        "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(len(m.FROM_AUDITOR)+len(m.FROM_REMOTE_PORT)+len(m.FROM_RULES))",
                        os.path.join(HO, "handover.py")], capture_output=True, text=True, env=e.env())
    check("G1", "handover.py loads, and every name it takes from remote_port.py, auditor.py and registry_rules.py is there",
          p.returncode == 0 and p.stdout.strip().isdigit(), p.stdout + p.stderr)
    rc, out = e.h("--help")
    check("G2", "the five verbs: leave, verify, export, logins, super-admin",
          rc == 0 and all(v in out for v in ("leave", "verify", "export", "logins", "super-admin")), out)
    leaving_skill = os.path.join(ROOT, "breakthrough-someone-leaves", "SKILL.md")
    files = [os.path.join(HO, f) for f in ("handover.py", "export.mjs", "README.md")] + \
        [os.path.join(SKILL, "references", "someone-leaves.md"), leaving_skill, os.path.abspath(__file__)]
    long_lines = [(f, i) for f in files for i, l in enumerate(open(f), 1) if len(l) > 1900]
    check("G3", "every line of this step's files is under 1900 characters (an AI reads them)", not long_lines, long_lines)
    prose = []
    for f in (os.path.join(HO, "README.md"), os.path.join(SKILL, "references", "someone-leaves.md"), leaving_skill,
              os.path.join(SKILL, "references", "super-admin.md")):
        inside = False
        for i, l in enumerate(open(f), 1):
            if l.startswith("```"):
                inside = not inside
                continue
            if not inside and DASH.search(re.sub(r"`[^`]*`", "", re.sub(r"^\s*([-*]|\d+\.) ", "", l))):
                prose.append((os.path.basename(f), i))
    check("G4", "the prose has no em dash, no double dash, no spaced hyphen", not prose, prose)
    ref = open(os.path.join(SKILL, "references", "someone-leaves.md")).read()
    blocks = re.findall(r"```(?:bash)?\n(.*?)```", ref, re.S)
    bad = [b for b in blocks if re.search(r"\brm\b|rm -|--delete|delete-generic|DROP|reset --hard", b)]
    check("G5", "the reference has no destructive command in a code block (deleting is said in words)", not bad, bad)


# [L]

def part_l(e):
    rc, out = e.configure_auditor()
    check("L0", "the Auditor is configured in the throwaway home (the identity the scripts read as)", rc == 0, out)
    before = len(e.writes())
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", e.aud_home, "--json")
    p = json.loads(out) if rc == 0 and out.strip().startswith("{") else {}
    k = {x["app"]: x for x in p.get("keys", [])}
    check("L1", "leave reads Lee's Brain Registry row as the Auditor app: Left, the successor date, the subtree root",
          p.get("status") == "Left" and p.get("successor_due") == "2026-12-19" and p.get("subtree_root", "").endswith("rootL") and p.get("person") == "ou_lee", out)
    rp_ = k.get("Lee's Remote Port", {})
    check("L2", "their Remote Port (key on their account): must reset, then disable", rp_.get("level") == "must" and rp_.get("disable") is True, rp_)
    pa = [x for x in p.get("keys", []) if x["kind"] == "Person app"]
    check("L3", "their Person app from the Brain Registry (U25): must reset, then disable, App ID named",
          len(pa) == 1 and pa[0]["level"] == "must" and pa[0]["disable"] and pa[0].get("app_id") == "cli_leeownapp1", pa)
    wa = k.get("Orders watcher", {})
    check("L4", "a Watcher whose Secret seen by names them: must reset, never disabled; their Confirmer seat is listed apart (a seat is no reason to reset)",
          wa.get("level") == "must" and wa.get("disable") is False and "Secret seen by" in " ".join(wa.get("why", []))
          and "confirm" not in " ".join(wa.get("why", [])) and {"registry": "Machine Registry", "row": "Orders watcher", "kind": "Watcher", "seat": "Confirmer"} in p.get("seats", []),
          (wa, p.get("seats")))
    check("L5", "a gate app whose key is not theirs is listed IF SEEN (reset when they saw its Secret)",
          k.get("Xero pipe", {}).get("level") == "if-seen" and k.get("Sales gate", {}).get("level") == "if-seen", k)
    check("L6", "a removed machine and somebody else's Remote Port are not listed", "Old Lee pipe" not in k and "Hal's Remote Port" not in k, list(k))
    check("L7", "each key comes with where its new Secret is typed (the Key location's item)",
          any("remote-port-lee-s-remote-port" in i for i in rp_.get("install", [])), rp_)
    check("L8", "leave writes nothing to Lark", len(e.writes()) == before, e.writes()[before:])
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", e.aud_home, "--company-computer", "Office Mini")
    i1, i2, i3 = out.find("Step 1, transfer"), out.find("Step 2, reset"), out.find("Step 3, disable")
    check("L9", "the Chief-only console steps print in order: transfer the owner, reset the Secret, then disable",
          rc == 0 and 0 < i1 < i2 < i3, out[-1500:])
    check("L10", "on the company computer the new Secret goes in through the fixed install-key script",
          "sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed install-key --service breakthrough-company-os --account watcher-office-mini" in out, out[-1500:])
    check("L11", "round D (deactivating the account) is spelled out step by step, with what to write down",
          "E. Deactivating their Lark account" in out and "Deactivate" in out and "write down" in out and out.count("\n  ") > 10, out[-1200:])
    check("L12", "A comes first: edit taken back in Lark before anything; mark-left already done for a Left row",
          out.find("take back their edit right") < out.find("B. On the company computer") and "Done on 2026-11-19" in out, out[:1200])
    check("L13", "no Secret is printed", SECRET not in out)
    e.edit(lambda w: w["bases"]["reg"]["tblBrain"]["records"]["recB3"].update({"Status": "Active", "Left on": None}))
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", e.aud_home)
    check("L14", "for a row still Active, leave prints the mark-left command with --edit-taken-back",
          rc == 0 and 'org.py mark-left --state <state> --brain "Lee" --edit-taken-back' in out, out[:1500])
    e.edit(lambda w: w["bases"]["reg"]["tblStaff"]["records"]["recS3"].update({"Super Admin": True}))
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", e.aud_home, "--json")
    k = {x["app"]: x for x in json.loads(out).get("keys", [])} if rc == 0 else {}
    check("L15", "a leaving Super Admin: every gate app is a must, its owner transferred (S8); the change runs first",
          all(k.get(a, {}).get("level") == "must" and k.get(a, {}).get("transfer") for a in ("Xero pipe", "Sales gate", "Auditor", "Orders watcher")), k)
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", e.aud_home)
    check("L16", "the printed plan tells a leaving Super Admin to run super-admin first", "super-admin --from \"Lee\"" in out, out[:600])
    e.edit(lambda w: (w["bases"]["reg"]["tblStaff"]["records"]["recS3"].update({"Super Admin": False}),
                      w["bases"]["reg"]["tblBrain"]["records"]["recB3"].update({"Status": "Left", "Left on": 1795046400000})))
    rc, out = e.h("leave", "--brain", "Fay", "--auditor-home", e.aud_home)
    check("L17", "the Chief's brain is refused", rc == 2 and "A Chief does not leave this way" in out, out)
    rc, out = e.h("leave", "--brain", "Nobody", "--auditor-home", e.aud_home)
    check("L18", "a brain the registry does not hold is refused, with a Next line", rc == 2 and "Next:" in out, out)
    rc, out = e.h("leave", "--brain", "Lee", "--auditor-home", os.path.join(e.tmp, "no-auditor"))
    check("L19", "with no Auditor here and no Chief login given, leave stops and names both ways to read the registry",
          rc == 2 and "--profile" in out and "--registry-state" in out and "Next:" in out, out)
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", os.path.join(e.tmp, "no-auditor"), "--local", e.local, "--offsite", e.off)
    check("L20", "export still needs the Auditor (it reads the subtree): without one it says to install it first",
          rc == 2 and "add-the-auditor.md" in out, out)


# [K]

def founder(e, *args):
    """handover.py as the Chief's own login (no Auditor here), through the Chief fake."""
    return e.h(*(list(args) + ["--auditor-home", os.path.join(e.tmp, "no-auditor"), "--profile", "zz-founder",
                               "--registry-state", e.state_file, "--lark-bin", os.path.join(e.bin, "lark-cli-founder")]))


def part_k(e):
    e.edit(lambda w: (w["bases"]["reg"]["tblMach"]["records"].update({
        "recM8": {"Name": "Intake watcher", "Kind": "Watcher", "Machine": "Office Mini", "Key account": "Fay", "Confirmer": [{"id": "ou_sam"}],
                  "Built by": [{"id": "ou_f"}], "Secret seen by": [{"id": "ou_f"}],
                  "Key location": "Office Mini, login Keychain item breakthrough-company-os / watcher-intake"}}),
        w["bases"]["reg"]["tblTab"]["records"].update({
            "recT1": {"Table": "Payments", "Table ID": "tblPay", "Approver": [{"id": "ou_lee"}], "Backup approver": [{"id": "ou_f"}],
                      "Data Owner": [{"id": "ou_hal"}], "Backup": True},
            "recT2": {"Table": "Leads", "Table ID": "tblLeads", "Data Owner": [{"id": "ou_sam"}]}})))
    n_user = len(lines(os.path.join(e.lark_dir, "user-calls.jsonl")))
    rc, out = founder(e, "leave", "--name", "Sam", "--json")
    p = json.loads(out) if rc == 0 and out.strip().startswith("{") else {}
    uc = lines(os.path.join(e.lark_dir, "user-calls.jsonl"))[n_user:]
    check("K1", "with no Auditor installed, leave --name reads the registry as the Chief's own login (--as user, their profile), "
          "the Staff Roster row first, no brain needed: kind staff",
          p.get("kind") == "staff" and p.get("brain") == "" and p.get("person") == "ou_sam" and p.get("read_as") == "the Chief's own login"
          and uc and all("--profile" in c["argv"] and "zz-founder" in c["argv"] for c in uc), (out[-600:], uc[:2]))
    check("K2", "a staff member who only confirms resets no Secret (Built by and Secret seen by name someone else); the Confirmer and "
          "Data Owner seats are listed to hand on",
          p.get("keys") == [] and {"registry": "Machine Registry", "row": "Intake watcher", "kind": "Watcher", "seat": "Confirmer"} in p.get("seats", [])
          and {"registry": "Table Registry", "row": "Leads", "kind": "table", "seat": "Data Owner"} in p.get("seats", []), p)
    rc, out = founder(e, "leave", "--name", "Sam")
    check("K3", "the staff list has no subtree, export, Person app or hand-over; it says no Secret is reset, names the seat and the "
          "knowledge map, and asks the Chief to disable apps Admin Console shows they created",
          rc == 0 and "kind staff" in out and "no Secret is reset" in out and "take back their edit right" not in out and "export" not in out
          and "Person app" not in out and "F. Then the hand-over" not in out and "Their Duty Confirmer of Intake watcher" in out
          and "breakthrough-knowledge-map" in out and "creator of" in out and 'verify --name "Sam"' in out, out[-2500:])
    e.edit(lambda w: w["bases"]["reg"]["tblMach"]["records"]["recM8"].update({"Secret seen by": [{"id": "ou_f"}, {"id": "ou_sam"}]}))
    rc, out = founder(e, "leave", "--name", "Sam", "--json")
    k = {x["app"]: x for x in (json.loads(out) if rc == 0 else {}).get("keys", [])}
    check("K4", "the Confirmer's Watcher is reset only when Secret seen by names them: then MUST, with that reason, never disabled",
          list(k) == ["Intake watcher"] and k["Intake watcher"]["level"] == "must" and "Secret seen by" in k["Intake watcher"]["why"][0]
          and k["Intake watcher"]["disable"] is False, k)
    e.edit(lambda w: w["bases"]["reg"]["tblMach"]["records"]["recM8"].update({"Secret seen by": [{"id": "ou_f"}]}))
    rc, out = e.h("leave", "--name", "Lee", "--auditor-home", e.aud_home, "--json")
    p = json.loads(out) if rc == 0 else {}
    k = {x["app"]: x for x in p.get("keys", [])}
    check("K5", "leave --name finds a Lead's brain through the roster's Person: kind Lead, the Person app listed, the Table Registry's "
          "Approver seat; a machine whose Built by and Secret seen by name others is not listed",
          p.get("kind") == "Lead" and p.get("brain") == "Lee" and any(x["kind"] == "Person app" for x in p.get("keys", []))
          and {"registry": "Table Registry", "row": "Payments", "kind": "table", "seat": "Approver"} in p.get("seats", [])
          and "Intake watcher" not in k, (p.get("kind"), p.get("seats"), list(k)))
    rc, out = e.h("leave", "--name", "Lee", "--auditor-home", e.aud_home)
    check("K6", "the Lead list keeps the subtree, the export, the Person app and the hand-over", rc == 0 and "kind Lead" in out
          and "take back their edit right" in out and "handover.py export --brain \"Lee\"" in out and "F. Then the hand-over" in out, out[:1500])
    e.edit(lambda w: (w["bases"]["reg"]["tblStaff"]["records"]["recS2"].update({"Super Admin": True}),
                      w["bases"]["reg"]["tblStaff"]["records"]["recS1"].update({"Super Admin": False})))
    rc, out = founder(e, "leave", "--name", "Hal", "--json")
    p = json.loads(out) if rc == 0 else {}
    k = {x["app"]: x for x in p.get("keys", [])}
    check("K7", "the roster's Super Admin tick makes the kind Super Admin: every live gate app a MUST with its owner transferred",
          p.get("kind") == "Super Admin" and all(k.get(a, {}).get("level") == "must" and k[a]["transfer"]
                                                 for a in ("Auditor", "Xero pipe", "Orders watcher", "Intake watcher", "Sales gate")), (p.get("kind"), k))
    e.edit(lambda w: (w["bases"]["reg"]["tblStaff"]["records"]["recS2"].update({"Super Admin": False}),
                      w["bases"]["reg"]["tblStaff"]["records"]["recS1"].update({"Super Admin": True})))
    rc, out = founder(e, "leave", "--name", "Fay")
    check("K8", "the Chief is refused by name too", rc == 2 and "A Chief does not leave this way" in out, out)
    rc, out = founder(e, "leave", "--name", "Nobody")
    check("K9", "a name the Staff Roster does not hold is refused, with a Next line", rc == 2 and "Next:" in out, out)
    check("K10", "leave read as the Chief writes nothing to Lark", not e.writes(), e.writes())


# [V]

def part_v(e):
    root = os.path.join(e.tmp, "k-machines")
    gh = gate_home(root, {"p3333333333": {"open_id": "ou_sam_g", "login_open_id": "ou_sam_g", "union_id": "on_zzsam"},
                          "p4444444444": {"open_id": "ou_f_g", "union_id": "on_zzfay", "name": "Fay"}})
    rc, out = founder(e, "verify", "--name", "Sam", "--root", root)
    check("V1", "verify on a leaving that is not done exits 1 and names each miss: the roster not Left, each seat, their stored login "
          "(found by the Union ID the Gate bot keeps, no name needed)",
          rc == 1 and "MISSING: the Staff Roster says Active" in out and "Confirmer of Intake watcher" in out and "Data Owner of Leads" in out
          and "1 stored login of theirs" in out and "NOT DONE: 4 things" in out and "BY HAND" in out, out)
    rc, out = e.h("logins", "--union-id", "on_zzsam", "--root", root, "--delete")
    e.edit(lambda w: (w["bases"]["reg"]["tblStaff"]["records"]["recS4"].update({"Status": "Left"}),
                      w["bases"]["reg"]["tblMach"]["records"]["recM8"].update({"Confirmer": [{"id": "ou_f"}]}),
                      w["bases"]["reg"]["tblTab"]["records"]["recT2"].update({"Data Owner": [{"id": "ou_f"}]})))
    rc2, out2 = founder(e, "verify", "--name", "Sam", "--root", root)
    check("V2", "once the parts are done (the login removed by Union ID, the roster Left, the seats handed on) verify exits 0, and "
          "nobody else's login was touched",
          rc == 0 and rc2 == 0 and "VERIFIED" in out2 and "MISSING" not in out2 and os.path.isdir(os.path.join(gh, "logins", "p4444444444"))
          and not os.path.exists(os.path.join(gh, "logins", "p3333333333")), out + out2)
    check("V3", "verify writes nothing to Lark", not e.writes(), e.writes())
    e.edit(lambda w: (w["bases"]["reg"]["tblMach"]["records"].pop("recM8"), w["bases"]["reg"]["tblTab"].update({"records": {}}),
                      w["bases"]["reg"]["tblStaff"]["records"]["recS4"].update({"Status": "Active"})))


# [E]

def part_e(e):
    before = len(e.writes())
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.off)
    check("E1", "export reads Lee's subtree as the Auditor app and writes it twice", rc == 0 and "EXPORTED" in out, out)
    got = sorted(os.listdir(os.path.join(e.local, "leavers"))) if os.path.isdir(os.path.join(e.local, "leavers")) else []
    first = got[0] if got else ""
    ml, mo = jload(os.path.join(e.local, "leavers", first, "manifest.json"), {}), jload(os.path.join(e.off, "leavers", first, "manifest.json"), {})
    check("E2", "the local and the off-machine copies hold the same manifest", ml and ml == mo, (got, first))
    by = {n["token"]: n for n in ml.get("nodes", [])}
    check("E3", "every node is in it, root first, with its kind",
          ml.get("nodes", [{}])[0].get("token") == "rootL" and by.get("rootL", {}).get("kind") == "root" and by.get("lW", {}).get("kind") == "folder"
          and by.get("pL1", {}).get("kind") == "page" and by.get("pL4", {}).get("kind") == "archived" and by.get("pL5", {}).get("kind") == "other", by)
    check("E4", "each page's fingerprint is the one wiki-sync wrote (R1: frozen as it stood)",
          all(by.get(t, {}).get("fingerprint") == e.fp[t] for t in ("pL1", "pL2", "pL3")), {t: by.get(t, {}).get("fingerprint") for t in e.fp})
    w = e.world()
    same = all(open(os.path.join(root, "leavers", first, by[t]["file"]), encoding="utf-8").read() == w["nodes"][t]["content"]
               and by[t]["sha256"] == hashlib.sha256(w["nodes"][t]["content"].encode()).hexdigest()
               for root in (e.local, e.off) for t in ("pL1", "pL2", "pL3", "pL5"))
    check("E5", "each page's text is kept as Lark gave it, in both copies, with its sha256", same)
    check("E6", "the manifest names the brain, the person, Left, the root, complete, and the page author",
          ml.get("brain") == "Lee" and ml.get("person") == "ou_lee" and ml.get("status") == "Left" and ml.get("subtree_root") == "rootL"
          and ml.get("complete") is True and by.get("pL1", {}).get("author") == "Lee" and by.get("pL1", {}).get("url", "").endswith("/wiki/pL1"), ml)
    check("E7", "export writes nothing to Lark", len(e.writes()) == before, e.writes()[before:])
    check("E8", "no partial folder is left behind, and no Secret is in the copies",
          not [x for x in os.listdir(os.path.join(e.local, "leavers")) if x.endswith(".partial")]
          and SECRET not in json.dumps(ml) and SECRET not in out)
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.off)
    again = sorted(x for x in os.listdir(os.path.join(e.local, "leavers")) if not x.startswith("."))
    check("E9", "running it again writes a new dated folder; the first is untouched (never overwritten)",
          rc == 0 and len(again) == 2 and first in again and jload(os.path.join(e.local, "leavers", first, "manifest.json")) == ml, again)
    bcfg = os.path.join(e.tmp, "backup-config.json")
    jsave(bcfg, {"local": e.local, "offsite": e.off})
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--backup-config", bcfg)
    check("E10", "--backup-config takes the backup's own two folders", rc == 0 and e.off in out, out)
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", os.path.join(e.tmp, "not-mounted"))
    check("E11", "an off-machine folder that is not there stops it before any read", rc == 2 and "not there" in out, out)
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.local)
    check("E12", "the same folder twice is refused", rc == 2 and "separate" in out, out)
    e.edit(lambda w: w["nodes"]["pL3"].update({"deny_fetch": True}))
    n_before = len(os.listdir(os.path.join(e.local, "leavers")))
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.off)
    newest = sorted(x for x in os.listdir(os.path.join(e.local, "leavers")) if not x.startswith("."))[-1]
    m = jload(os.path.join(e.off, "leavers", newest, "manifest.json"), {})
    check("E13", "a page the app cannot read: exit 1, INCOMPLETE, both copies kept and saying which page",
          rc == 1 and "INCOMPLETE" in out and m.get("complete") is False and m.get("unread") == ["pL3"]
          and len(os.listdir(os.path.join(e.local, "leavers"))) == n_before + 1, out)
    e.edit(lambda w: (w["nodes"]["pL3"].pop("deny_fetch", None), w["nodes"]["rootL"].update({"shared": False})))
    rc, out = e.h("export", "--brain", "Lee", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.off)
    check("E14", "a root not shared with the Auditor: it stops, keeps no export, and says to share-app --on root",
          rc == 3 and "share-app" in out and "--on root" in out, out)
    e.edit(lambda w: w["nodes"]["rootL"].update({"shared": True}))
    rc, out = e.h("export", "--brain", "Fay", "--auditor-home", e.aud_home, "--local", e.local, "--offsite", e.off)
    check("E15", "the Chief's brain is never exported as a leaver's", rc == 2, out)
    rc, out = e.h("verify", "--name", "Lee", "--auditor-home", e.aud_home, "--backup-config", bcfg, "--root", os.path.join(e.tmp, "none"))
    check("E16", "verify for a Lead reads the Brain Registry row (Left, caretaker, successor date) and finds that the newest export "
          "is incomplete in both copies (exit 1, MISSING)",
          rc == 1 and "OK: the Brain Registry row is Left" in out and "MISSING: no complete export in the local folder and the off-machine folder" in out, out)


# [N]

def watcher_home(root, people, watchers):
    h = os.path.join(root, "watcher")
    jsave(os.path.join(h, "config.json"), {"name": "w", "keychain_service": "breakthrough-company-os", "keychain_account": "watcher-office-mini",
                                           "people": people, "watchers": watchers, "lark_config_dir": os.path.join(root, "nolark")})
    for s in people:
        d = os.path.join(h, "logins", s)
        os.makedirs(d)
        open(os.path.join(d, ".breakthrough-w-login"), "w").write("mark\n")
        open(os.path.join(d, "config.json"), "w").write("{}")
    return h


def gate_home(root, people):
    h = os.path.join(root, "gate-sales")
    jsave(os.path.join(h, "config.json"), {"name": "Sales gate"})
    jsave(os.path.join(h, "state", "people.json"), {"people": people})
    for s in people:
        d = os.path.join(h, "logins", s)
        os.makedirs(d)
        open(os.path.join(d, ".breakthrough-gate-login"), "w").write("mark\n")
    os.makedirs(os.path.join(h, "logins", "unmarked"))
    return h


def part_n(e):
    root = os.path.join(e.tmp, "machines")
    wh = watcher_home(root, {"lee": {"name": "Lee", "open_id": "ou_lee_w", "login_open_id": "ou_lee_wl", "paired_at": "2026-10-01T09:00:00"},
                             "fay": {"name": "Fay", "open_id": "ou_f_w", "paired_at": "2026-10-01T09:00:00"}},
                       [{"name": "Orders watcher", "confirmer": "lee"}])
    gh = gate_home(root, {"p1111111111": {"open_id": "ou_lee_g", "login_open_id": "ou_lee_g"}, "p2222222222": {"open_id": "ou_f_g"}})
    rc, out = e.h("logins", "--name", "Lee", "--root", root)
    check("N1", "logins lists every stored login on this computer (Watcher and Gate bot), Lee's marked by name, nothing removed",
          rc == 0 and out.count("authorized") == 4 and out.count("<- theirs") == 1 and "Nothing was removed" in out
          and os.path.isdir(os.path.join(wh, "logins", "lee")), out)
    check("N2", "a folder without a machine's mark is not a login and is not listed", "unmarked" not in out, out)
    rc, out = e.h("logins", "--name", "Lee", "--open-id", "ou_lee_g", "--root", root)
    check("N3", "a Gate bot keeps no name: the leaver's login there is found by the open_id that bot knows", out.count("<- theirs") == 2, out)
    rc, out = e.h("logins", "--name", "Lee", "--root", root, "--home", wh, "--delete")
    check("N4", "a Watcher they still confirm for refuses through its own verb: exit 1, the login stays, the next step said",
          rc == 1 and os.path.isdir(os.path.join(wh, "logins", "lee")) and "still confirms" in out and "confirmer" in out.lower(), out)
    cfg = jload(os.path.join(wh, "config.json"))
    cfg["watchers"] = [{"name": "Orders watcher", "confirmer": "fay"}]
    jsave(os.path.join(wh, "config.json"), cfg)
    rc, out = e.h("logins", "--name", "Lee", "--root", root, "--delete")
    cfg = jload(os.path.join(wh, "config.json"))
    check("N5", "--delete removes Lee's Watcher login through watcher.py remove --person: the folder and the record gone, named",
          rc == 0 and not os.path.exists(os.path.join(wh, "logins", "lee")) and "lee" not in cfg.get("people", {}) and "REMOVED" in out and "lee" in out, out)
    check("N6", "Fay's logins are untouched", os.path.isdir(os.path.join(wh, "logins", "fay")) and "fay" in cfg.get("people", {})
          and os.path.isdir(os.path.join(gh, "logins", "p2222222222")))
    copy = os.path.join(e.tmp, "skill-copy")
    shutil.copytree(SCRIPTS, os.path.join(copy, "scripts"), ignore=shutil.ignore_patterns("gate-bot"))
    p = subprocess.run([sys.executable, os.path.join(copy, "scripts", "handover", "handover.py"), "logins", "--open-id", "ou_lee_g",
                        "--root", root, "--delete"], capture_output=True, text=True, env=e.env())
    check("N7", "a copy of the skill with no gate_bot.py: the Gate bot login is refused, named, and stays (never deleted by this script)",
          p.returncode == 1 and "gate_bot.py" in p.stdout and os.path.isdir(os.path.join(gh, "logins", "p1111111111")), p.stdout + p.stderr)
    rc, out = e.h("logins", "--open-id", "ou_lee_g", "--root", root, "--delete")
    people = (jload(os.path.join(gh, "state", "people.json"), {}) or {}).get("people", {})
    check("N8", "a Gate bot login goes through the real gate_bot.py logins --remove: the folder and the record gone, Fay's kept",
          rc == 0 and "REMOVED" in out and not os.path.exists(os.path.join(gh, "logins", "p1111111111"))
          and "p1111111111" not in people and "p2222222222" in people and os.path.isdir(os.path.join(gh, "logins", "p2222222222")), out)
    rc, out = e.h("logins", "--root", root)
    check("N9", "logins without saying whose is refused", rc == 2, out)
    rc, out = e.h("logins", "--name", "Nobody", "--root", root, "--delete")
    check("N10", "nobody's login matched: nothing removed, exit 0, said", rc == 0 and "No stored login" in out
          and os.path.isdir(os.path.join(wh, "logins", "fay")), out)


# [S]

def part_s(e):
    rc, out = e.h("super-admin", "--from", "Fay", "--to", "Hal", "--auditor-home", e.aud_home, "--json")
    p = json.loads(out) if rc == 0 else {}
    apps = {a["app"] for a in p.get("apps", [])}
    check("S1", "every live gate app is listed for owner and Secret (S8); Remote Ports and removed machines are not",
          apps == {"Auditor", "Xero pipe", "Orders watcher", "Sales gate"}, apps)
    rc, out = e.h("super-admin", "--from", "Fay", "--to", "Hal", "--auditor-home", e.aud_home)
    o = [out.find(x) for x in ("1. The tick", "2. The two grants", "3. Every gate app", "4. The company computer's doors")]
    check("S2", "the change prints in order: the tick, the two grants (S5), every gate app, the company computer's doors",
          rc == 0 and -1 not in o and o == sorted(o) and "--super-admin" in out and "Disable none of them" in out, out[:2000])
    check("S2r", "Hal's roster row still holds the old HOD: read as a Lead, and the tick line writes --role Lead, never HOD",
          rc == 0 and "--role Lead " in out and "--role HOD" not in out, out[:1200])
    rc, out = e.h("super-admin", "--from", "Hal", "--to", "Fay", "--auditor-home", e.aud_home)
    check("S3", "--from must be the person ticked now", rc == 2 and "ticks Fay" in out, out)
    rc, out = e.h("super-admin", "--from", "Fay", "--to", "Sam", "--auditor-home", e.aud_home)
    check("S4", "a Staff member cannot be named Super Admin (S5: the Chief or a Lead)", rc == 2 and "Lead" in out, out)
    kit = os.path.join(e.tmp, "kit")
    rootdir = os.path.join(e.tmp, "ccroot")
    stand = os.path.join(e.tmp, "standins")
    os.makedirs(stand)
    cc = os.path.join(SCRIPTS, "company-computer", "company_computer.py")
    rc1, o1 = e.run(cc, "init", "--kit", kit, "--computer", "Office Mini", "--cos-checkout", "/x/cos", "--msb-checkout", "/x/msb",
                    "--claude-bin", "/x/claude", "--node-bin", "/x/node", "--lark-bin", "/x/lark", "--root", rootdir, "--bin-dir", stand,
                    "--lark-plan", "paid")  # round 8b (B10): the plan is required
    rc2, o2 = e.run(cc, "set-heartbeat", "--kit", kit, "--app-id", "cli_heartapp1", "--base", "ops", "--table", "tblHealth")
    rc, out = e.h("super-admin", "--from", "Fay", "--to", "Hal", "--auditor-home", e.aud_home, "--kit", kit)
    check("S5", "with the kit, the company computer's own apps are listed too, their new Secret through the kit's install-key",
          rc1 == 0 and rc2 == 0 and rc == 0 and "heartbeat app" in out and rootdir + "/Library/BreakthroughCompanyOS/fixed/bcos-fixed install-key" in out,
          "%s %s %s" % (o1[-300:], o2[-300:], out[-1500:]))
    check("S6", "super-admin writes nothing to Lark and prints no Secret", not [x for x in e.writes()] and SECRET not in out, e.writes())
    # Round 7, R27: the kit's key list reads each machine's config as the bot user; one it cannot read stops
    # super-admin with the kit's own FAILED and Next lines (here no stand-in can read it), never a traceback, never a key left out.
    mj = os.path.join(kit, "machine.json")
    lay = json.load(open(mj))
    lay["machines"] = [{"name": "ZZ lark watcher", "kind": "watcher", "label": "com.breakthrough-company-os.watcher",
                        "home": os.path.join(rootdir, "Users", "_bcosbot", "machines", "watcher")}]
    json.dump(lay, open(mj, "w"))
    rc, out = e.h("super-admin", "--from", "Fay", "--to", "Hal", "--auditor-home", e.aud_home, "--kit", kit)
    check("S7", "a kit machine whose config cannot be read as the bot user stops super-admin with FAILED and Next, naming the path",
          rc == 2 and "could not be read as the bot user" in out and "machines/watcher/config.json" in out and "Next:" in out
          and "Traceback" not in out, out[-600:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--msb", default=os.path.join(os.path.dirname(ROOT), "my-second-brain"))
    args = ap.parse_args()
    e = Env(converter(args.msb))
    try:
        part_g(e)
        part_l(e)
        part_k(e)
        part_v(e)
        part_e(e)
        part_n(e)
        part_s(e)
    finally:
        e.cleanup()
    failed = [r for r in RESULTS if not r[2]]
    print("%d checks, %d passed, %d failed" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
