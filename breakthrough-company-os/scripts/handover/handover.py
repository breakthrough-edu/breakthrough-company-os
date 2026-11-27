#!/usr/bin/env python3
"""handover.py: someone leaves, or the Super Admin changes.

It reads the company's registry as the Chief's own lark-cli login (--profile and --registry-state), or,
with none given, as the Auditor's own app where the Auditor is installed. Only export needs the Auditor:
it reads the leaver's wiki subtree, which only the Auditor's app holds. It changes nothing in Lark, ever.
The only thing it deletes is the leaving person's stored logins on the computer it runs on, and only
through each machine's own remover, and it names each one.

    python3 handover.py leave       --name "<Name>" [--brain "<Brain>"] [--profile <p> --registry-state <file> | --auditor-home <home>] [--kit <folder>] [--json]
    python3 handover.py verify      --name "<Name>" [the same readers] [--backup-config <file>] [--root <folder>] [--home <home>]
    python3 handover.py export      --brain "<Brain>" (--local <folder> --offsite <folder> | --backup-config <file>)
    python3 handover.py logins      --name "<Name>" [--union-id on_...] [--open-id ou_...] [--slug <id>] [--root <folder>] [--home <home>] [--delete]
    python3 handover.py super-admin --from "<Name>" --to "<Name>" [the same readers] [--kit <folder>] [--json]

leave        The Staff Roster row first, the Brain Registry row when they have one, and the kind: staff,
             Lead (a Brain Registry row) or Super Admin (the roster's tick). Then the leaving day's list for
             that kind, in order: what the Chief does in Lark first, their Duties to hand on, the export
             (Lead), the logins, every key to reset and why (Key account, Built by, Secret seen by, the tick,
             the Person app), the Chief-only console steps (transfer the app owner, reset the Secret,
             then disable), and deactivating the account, by hand. Prints only.
verify       The same read, after the parts are done: exit 1 names each thing still missing.
export       The leaver's subtree, read as the Auditor app, written twice (the local folder and the
             off-machine folder, the backup's two), each page's text and fingerprint in a manifest,
             both copies read back. Never overwrites: a new dated folder each run.
logins       Every person's stored Lark login on this computer (Watchers, Gate bots), the leaver's
             marked; with --delete, the leaver's removed through each machine's own verb.
super-admin  The Super Admin change, in order: the tick, the two grants, every gate app's
             owner and Secret, the company computer's doors. Prints only.

EXIT 0 done · 1 a problem it names (an incomplete export, a copy that did not read back, a remover
that refused, a verify miss) · 2 usage or configuration · 3 Lark refused or did not answer. Every
FAILED line has a Next: line.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)


def _load(name, *candidates):
    for c in candidates:
        p = os.path.normpath(os.path.join(HERE, c))
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    sys.stdout.write("FAILED: %s is missing next to handover.py.\nNext: install breakthrough-company-os again.\n" % name)
    sys.exit(2)


rp = _load("remote_port", "../remote-port/remote_port.py")
rules = _load("registry_rules", "../shared/registry_rules.py")
aud = _load("auditor", "../auditor/auditor.py")

# Every name taken from another script, in one place: dev/handover-accept.py fails when one is gone.
FROM_REMOTE_PORT = ("Stop", "read_json", "write_json", "load_schema", "parse")
FROM_AUDITOR = ("load_config", "app_runner", "LarkRefused", "default_home")
FROM_RULES = ("read_table", "text_of", "first", "check_info", "person_of", "_ticked", "registry_from_state", "role_name")
_lost = ["remote_port." + n for n in FROM_REMOTE_PORT if not hasattr(rp, n)] + \
        ["auditor." + n for n in FROM_AUDITOR if not hasattr(aud, n)] + \
        ["registry_rules." + n for n in FROM_RULES if not hasattr(rules, n)]
if _lost:
    sys.stderr.write("FAILED: handover.py takes names that are no longer defined (%s).\n"
                     "Next: rename them in handover.py too (FROM_* and their uses).\n" % ", ".join(_lost))
    sys.exit(2)

Stop = rp.Stop
EXIT_OK, EXIT_PROBLEM, EXIT_CONFIG, EXIT_LARK = 0, 1, 2, 3
GATE_KINDS = ("Pipe", "Watcher", "Gate bot", "Support bot", "Auditor")
FIXED_DEFAULT = "/Library/BreakthroughCompanyOS/fixed"
KEY_ITEM = re.compile(r"item\s+([^\s/;,]+)\s*/\s*([^\s;,]+)|:\s*([^\s/;,]+)\s*/\s*([^\s;,]+)")
ARCHIVED_PREFIX = "Archived · "
EXPORT_VERSION = 1
# Who keeps people's own Lark logins on a computer, and the verb that removes one (never this file).
LOGIN_HOLDERS = (
    {"kind": "Watcher", "mark": ".breakthrough-w-login", "people": ("config.json",), "script": ("watcher", "watcher.py"),
     "args": lambda home, slug: ["remove", "--home", home, "--person", slug]},
    {"kind": "Gate bot", "mark": ".breakthrough-gate-login", "people": ("state", "people.json"), "script": ("gate-bot", "gate_bot.py"),
     "args": lambda home, slug: ["logins", "--home", home, "--remove", slug]},
)


# [small things]

def is_stop(exc):
    return all(hasattr(exc, a) for a in ("code", "line", "nxt"))


def norm(s):
    return unicodedata.normalize("NFC", " ".join(str(s or "").split())).casefold()


def name_in(name, text):
    """True when the person's name stands in the text as a word of its own (Key account is free text)."""
    n = norm(name)
    return bool(n) and re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), norm(text)) is not None


def cell(row, key):
    return (row.get("fields", row) if isinstance(row, dict) else {}).get(key)


def text(row, key):
    return rules.text_of(cell(row, key)).strip()


def sel(row, key):
    return rules.text_of(rules.first(cell(row, key))).strip()


def role(row):
    """The Role cell as its name today (an old Founder reads as Chief, HOD as Lead)."""
    return rules.role_name(cell(row, "Role"))


def ids(row, key):
    v = cell(row, key)
    vals = v if isinstance(v, list) else [v]
    return [x.get("id") or x.get("open_id") for x in vals if isinstance(x, dict) and (x.get("id") or x.get("open_id"))]


def day(v):
    v = rules.first(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return datetime.datetime.fromtimestamp(v / 1000 if v > 10 ** 11 else v).date().isoformat()
    s = rules.text_of(v).strip()
    return s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", s) else ""


def token_of(url):
    m = re.search(r"/wiki/([A-Za-z0-9]+)", url or "")
    return m.group(1) if m else ((url or "").strip() if re.match(r"^[A-Za-z0-9]+$", (url or "").strip()) else "")


def slug(name):
    n = norm(name)
    s = re.sub(r"[^a-z0-9]+", "-", n).strip("-") or "brain"
    if re.search(r"[^\x00-\x7f]", n):
        s += "-" + hashlib.sha256(n.encode("utf-8")).hexdigest()[:6]
    return s


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def key_items(location):
    out = []
    for m in KEY_ITEM.finditer(location or ""):
        svc, acc = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if (svc, acc) not in out:
            out.append((svc, acc))
    return out


# [the registry: the Chief's own login, or the Auditor's app]

def auditor_cfg(args):
    home = os.path.abspath(os.path.expanduser(args.auditor_home or aud.default_home()))
    try:
        return aud.load_config(home)
    except Exception as exc:  # the Auditor's own Stop (its own copy of remote_port's class)
        if not is_stop(exc):
            raise
        raise Stop(EXIT_CONFIG, exc.line + " The export reads the subtree as the Auditor's app.",
                   "run it where the Auditor is installed (the company computer, as the bot user), or give "
                   "--auditor-home; with no Auditor yet, install it first (add-the-auditor.md).")


def founder_source(args):
    """The registry read with the Chief's own lark-cli login (user identity), from their registry state file."""
    if not args.registry_state:
        raise Stop(EXIT_CONFIG, "FAILED: --profile reads the registry as the Chief's own login and needs --registry-state too.", None)
    st = rp.read_json(os.path.abspath(os.path.expanduser(args.registry_state)))
    reg = rules.registry_from_state(st)
    if not st or not reg["base"]:
        raise Stop(EXIT_CONFIG, "FAILED: %s is not a registry state file." % args.registry_state,
                   "give the Chief's own registry state file (the one their Session uses).")
    lark_bin = args.lark_bin or shutil.which("lark-cli") or "lark-cli"

    def run(a):
        try:
            p = subprocess.run([lark_bin] + list(a) + ["--as", "user", "--profile", args.profile], capture_output=True, text=True,
                               timeout=120, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Stop(EXIT_LARK, "FAILED: lark-cli did not answer.", "run this again once Lark answers; it changes nothing.")
        except OSError as exc:
            raise Stop(EXIT_CONFIG, "FAILED: lark-cli could not be started (%s)." % exc.__class__.__name__,
                       "give --lark-bin with the path `command -v lark-cli` prints.")
        obj = rp.parse(p.stdout) or rp.parse(p.stderr)
        if p.returncode != 0 or not obj or obj.get("ok") is False:
            code = ((obj or {}).get("error") or {}).get("code") or "exit %s" % p.returncode
            raise Stop(EXIT_LARK, "FAILED: Lark refused the Chief's login %s (%s)." % (args.profile, code),
                       "lark-cli auth status --profile %s; if the login expired, log in again from the Chief's Session." % args.profile)
        return obj
    return {"who": "the Chief's own login", "run": run, "cfg": None, "schema_path": None, "base": reg["base"],
            "tables": reg["tables"], "data_hub": reg["data_hub"]}


def registry_source(args):
    """leave, verify and super-admin read the registry as the Chief's own login (--profile) or, with none given,
    as the Auditor's app where it is installed. Only export needs the Auditor: it reads the subtree."""
    if getattr(args, "profile", None):
        return founder_source(args)
    home = os.path.abspath(os.path.expanduser(args.auditor_home or aud.default_home()))
    if not os.path.exists(os.path.join(home, "config.json")):
        raise Stop(EXIT_CONFIG, "FAILED: no Auditor is installed in %s, and no Chief login was given." % home,
                   "give --profile <the Chief's lark-cli profile> --registry-state <the Chief's registry state file>, "
                   "or run it where the Auditor runs (--auditor-home).")
    return auditor_source(args)


def auditor_source(args):
    cfg = auditor_cfg(args)
    reg = cfg["registry"]
    return {"who": "the Auditor app", "run": None, "cfg": cfg, "schema_path": cfg.get("schema_path"), "base": reg["base"],
            "data_hub": cfg.get("data_hub"),
            "tables": {"info": reg["info_table"], "machine": reg["machine_table"], "table": reg.get("table_table"),
                       "brain": reg.get("brain_table"), "staff": reg.get("staff_table")}}


def read_company(src):
    schema = rp.load_schema(src.get("schema_path"))
    t = src["tables"]
    try:
        run = src["run"] or aud.app_runner(src["cfg"])
        info = rules.read_table(run, src["base"], t["info"])
        problem = rules.check_info(info, schema, src.get("data_hub"), who=src["who"])
        if problem:
            raise Stop(problem.get("exit", EXIT_CONFIG), "FAILED: %s." % problem["why"], problem["next"])
        if not t.get("brain") or not t.get("staff"):
            raise Stop(EXIT_CONFIG, "FAILED: the registry has no Brain Registry or no Staff Roster.",
                       "the Chief runs registry.py add-registry brain and staff from their Session.")
        return {"brain": rules.read_table(run, src["base"], t["brain"]),
                "staff": rules.read_table(run, src["base"], t["staff"]),
                "machine": rules.read_table(run, src["base"], t["machine"]),
                "table": rules.read_table(run, src["base"], t["table"]) if t.get("table") else []}
    except aud.LarkRefused as exc:
        raise Stop(EXIT_LARK, "FAILED: Lark refused the Auditor app (%s)." % exc,
                   "run auditor.py check: it says which share or key is missing.")


def one_brain(company, name):
    rows = [r for r in company["brain"] if norm(text(r, "Brain")) == norm(name)]
    if len(rows) != 1:
        raise Stop(EXIT_CONFIG, "FAILED: the Brain Registry has %d rows named '%s'; exactly one is needed." % (len(rows), name),
                   "give --brain exactly as the Brain column says.")
    if role(rows[0]) == "Chief":
        raise Stop(EXIT_CONFIG, "FAILED: '%s' is the Chief's brain. A Chief does not leave this way." % name, None)
    return rows[0]


def staff_row(company, pid, name=None):
    rows = [r for r in company["staff"] if pid and pid in ids(r, "Person")]
    if not rows and name:
        rows = [r for r in company["staff"] if norm(text(r, "Name")) == norm(name)]
    return rows[0] if rows else None


def install_line(machine, service, account, computer, fixed):
    if computer and norm(machine).startswith(norm(computer)):
        return "on %s: sudo %s/bcos-fixed install-key --service %s --account %s" % (computer, fixed, service, account)
    return "on %s, in Terminal: security add-generic-password -U -s %s -a %s -w" % (machine or "that computer", service, account)


def kit_info(args):
    """(computer name, fixed folder, extra keys) from the company computer's kit, when one is given."""
    if not getattr(args, "kit", None):
        return getattr(args, "company_computer", None), FIXED_DEFAULT, []
    cc = _load("company_computer", "../company-computer/company_computer.py")
    try:
        lay = cc.kit_layout(os.path.abspath(args.kit))
    except Exception as exc:  # the kit's own Stop carries its words
        raise Stop(EXIT_CONFIG, "FAILED: %s" % getattr(exc, "line", exc), "give --kit the company computer's kit folder.")
    try:
        # key_list reads each machine's config as the bot user, and stops (naming the path)
        # on one it cannot read rather than leave a key out; its words and Next line are passed on.
        keys = cc.key_list(lay)
    except Exception as exc:
        line = getattr(exc, "line", None)
        if line is None:
            raise
        raise Stop(EXIT_CONFIG, line if line.startswith("FAILED") else "FAILED: %s" % line, getattr(exc, "nxt", None))
    extra = [{"service": s, "account": a, "what": w} for s, a, w in keys]
    return lay.get("computer") or args.company_computer, lay["paths"]["fixed"], extra


# [leave]

def leaver(company, args):
    """(Staff Roster row, Brain Registry row or None): the roster first (--name), the brain when they have one."""
    srow = brain = None
    if args.name:
        rows = [r for r in company["staff"] if norm(text(r, "Name")) == norm(args.name)]
        if len(rows) != 1:
            raise Stop(EXIT_CONFIG, "FAILED: the Staff Roster has %d rows named '%s'; exactly one is needed." % (len(rows), args.name),
                       "give --name exactly as the Name column says.")
        srow = rows[0]
        if role(srow) == "Chief":
            raise Stop(EXIT_CONFIG, "FAILED: '%s' is the Chief. A Chief does not leave this way." % args.name, None)
    if args.brain:
        brain = one_brain(company, args.brain)
    elif srow:
        pid = rules.person_of(srow)
        rows = [r for r in company["brain"] if role(r) != "Chief"
                and ((pid and pid in ids(r, "Person")) or norm(text(r, "Brain")) == norm(text(srow, "Name")))]
        if len(rows) > 1:
            raise Stop(EXIT_CONFIG, "FAILED: the Brain Registry has %d rows for '%s'." % (len(rows), args.name),
                       "give --brain exactly as the Brain column says.")
        brain = rows[0] if rows else None
    if not srow:
        srow = staff_row(company, rules.person_of(brain), text(brain, "Brain"))
    return srow, brain


def kind_of_leaver(srow, brain):
    """Super Admin (the roster's tick), Lead (a Brain Registry row), or staff."""
    if srow and rules._ticked(cell(srow, "Super Admin")):
        return "Super Admin"
    return "Lead" if brain else "staff"


def seats_of(company, person):
    """Every live Duty that names them: a machine they confirm for, a table they approve or own."""
    out = []
    if not person:
        return out
    for r in company["machine"]:
        if day(cell(r, "Removed on")):
            continue
        for seat in ("Confirmer", "Backup confirmer"):
            if person in ids(r, seat):
                out.append({"registry": "Machine Registry", "row": text(r, "Name"), "kind": sel(r, "Kind"), "seat": seat})
    for r in company.get("table") or []:
        for seat in ("Approver", "Backup approver", "Data Owner"):
            if person in ids(r, seat):
                out.append({"registry": "Table Registry", "row": text(r, "Table"), "kind": "table", "seat": seat})
    return out


def leaver_keys(company, brain, person, name, kind, computer, fixed):
    """Every key the leaving day resets, and why: their account, Built by, Secret seen by, the Super Admin tick,
    their Person app. Being a Confirmer is a Duty, not a reason: their login lives on the company computer and
    is deleted there. Staff never saw a Secret, so a staff member with none of these resets nothing."""
    out = []
    for r in company["machine"]:
        if day(cell(r, "Removed on")):
            continue
        mkind, app = sel(r, "Kind"), text(r, "Name")
        account, location, machine = text(r, "Key account"), text(r, "Key location"), text(r, "Machine")
        built = bool(person) and person in ids(r, "Built by")
        seen = bool(person) and person in ids(r, "Secret seen by")
        why, disable, transfer = [], False, False
        if name_in(name, account):
            why.append("its key hangs on their account (Key account: %s)" % account)
            disable = mkind == "Remote Port"
        if built:
            why.append("they built it (Built by), so they saw its Secret")
            transfer = True
        elif seen:
            why.append("they typed or saw its Secret (Secret seen by)")
        if kind == "Super Admin" and mkind in GATE_KINDS:
            why.append("they were the Super Admin: they built or saw every gate app's Secret")
            transfer = True
        # Machines registered before Built by and Secret seen by existed have both cells empty: nobody can say.
        unknown = kind != "staff" and mkind in GATE_KINDS and not ids(r, "Built by") and not ids(r, "Secret seen by")
        if not why and not unknown:
            continue
        items = key_items(location)
        entry = {"app": app, "kind": mkind, "machine": machine, "level": "must" if why else "if-seen",
                 "why": why or ["Built by and Secret seen by are empty for this app: reset it only if they ever saw its Secret "
                                "(they typed it, or held developer or administrator on the app; operations cannot see it)"],
                 "transfer": transfer or (bool(why) and mkind in GATE_KINDS), "disable": disable,
                 "install": [install_line(machine, s, a, computer, fixed) for s, a in items]}
        if mkind == "Pipe" and len(items) > 1 and why:
            entry["source"] = "its source system's key (%s) is changed in %s too" % ("%s / %s" % items[1], text(r, "Source") or "the source system")
        out.append(entry)
    if brain:
        app_id = text(brain, "Person app")
        out.append({"app": "%s's own Lark app (Person app %s)" % (text(brain, "Brain"), app_id or "not recorded"),
                    "kind": "Person app", "machine": "", "level": "must", "transfer": False, "disable": True,
                    "why": ["their person-use app: its Secret lives on their own computer"], "install": [],
                    "app_id": app_id})
    return out


def leave_plan(args):
    if not (args.name or args.brain):
        raise Stop(EXIT_CONFIG, "FAILED: say who is leaving: --name, as the Staff Roster's Name column says it.", None)
    src = registry_source(args)
    computer, fixed, kit_keys = kit_info(args)
    company = read_company(src)
    srow, brain = leaver(company, args)
    person = rules.person_of(srow) or rules.person_of(brain)
    name = text(srow, "Name") if srow else text(brain, "Brain")
    kind = kind_of_leaver(srow, brain)
    super_admin = kind == "Super Admin"
    keys = leaver_keys(company, brain, person, name, kind, computer, fixed)
    if super_admin:
        for k in kit_keys:
            keys.append({"app": k["what"], "kind": "company computer", "machine": computer or "the company computer", "level": "must",
                         "why": ["they were the Super Admin"], "transfer": False, "disable": False,
                         "install": [install_line(computer, k["service"], k["account"], computer, fixed)]})
    return {"kind": kind, "name": name, "person": person, "union_id": text(srow, "Union ID") if srow else "",
            "brain": text(brain, "Brain") if brain else "", "status": (sel(brain, "Status") or "Active") if brain else "",
            "left_on": day(cell(brain, "Left on")) if brain else "", "caretaker": ids(brain, "Caretaker") if brain else [],
            "successor_due": day(cell(brain, "Successor due")) if brain else "",
            "subtree_root": text(brain, "Subtree root") if brain else "", "super_admin": super_admin,
            "staff_status": sel(srow, "Status") if srow else "", "keys": keys, "seats": seats_of(company, person),
            "read_as": src["who"], "read_at": datetime.date.today().isoformat()}


def print_leave(p):
    w = sys.stdout.write
    hod = bool(p["brain"])
    if hod:
        state = "Brain Registry says %s%s" % (p["status"], ", Left on %s, a successor due %s" % (p["left_on"], p["successor_due"] or "?")
                                              if p["status"] == "Left" else "")
    else:
        state = "no Brain Registry row; Staff Roster says %s" % (p["staff_status"] or "nothing")
    w("LEAVING: %s%s, kind %s. %s. Read as %s on %s; nothing was changed.\n" % (
        p["name"], " (brain %s)" % p["brain"] if hod and p["brain"] != p["name"] else "", p["kind"], state, p["read_as"], p["read_at"]))
    if p["super_admin"]:
        w("They are the Super Admin: run the Super Admin change first (handover.py super-admin --from \"%s\" --to \"<the Chief>\"); "
          "people-remove refuses the Super Admin.\n" % p["name"])
    w("\nA. The Chief, the day it is known, before anything else:\n")
    a = []
    if hod:
        a.append("In Lark, take back their edit right on their subtree root %s: the root page, Share, their name, remove. "
                 "A registry mark stops nothing their own computer pushes; Lark's refusal does." % (p["subtree_root"] or "(none recorded)"))
        if p["status"] == "Left":
            a.append("Done on %s: their Brain Registry row is Left (caretaker and successor date set)." % p["left_on"])
        else:
            a.append("From the Chief's Session: python3 org.py mark-left --state <state> --brain \"%s\" --edit-taken-back "
                     "(Left, the Chief as caretaker, a successor due 30 days on; --caretaker and --due to change them)." % p["brain"])
    a.append("Take them out of the management group and every group a Gate bot lives in (Lark, the group's members).")
    a.append("From the Chief's Session: python3 org.py people-remove --state <state> --name \"%s\" (the row stays, Left). "
             "On Pro, take them out of the Data Hub's role (Advanced permissions)." % p["name"])
    for s_ in p["seats"]:
        a.append("Their Duty %s of %s (%s): the Chief names someone else in the %s%s." % (
            s_["seat"], s_["row"], s_["kind"], s_["registry"],
            "; add the Watcher again with them (add-a-watcher.md), then their stored login is deleted in B" if s_["kind"] == "Watcher" else ""))
    a.append("If the knowledge map names them for a topic, move each topic to someone else (my-second-brain's breakthrough-knowledge-map skill).")
    for i, x in enumerate(a, 1):
        w("  %d. %s\n" % (i, x))
    w("\nB. On the company computer, as the bot user, the same day:\n")
    b = []
    if hod:
        b.append("python3 handover.py export --brain \"%s\" --backup-config <the backup's backup-config.json>   "
                 "(the subtree twice, every page's fingerprint; this one needs the Auditor)" % p["brain"])
    b.append("python3 handover.py logins --name \"%s\"   (lists), then again with --delete. Run it on every computer that "
             "holds a Watcher or a Gate bot, the Chief's Mac too." % p["name"])
    for i, x in enumerate(b, 1):
        w("  %d. %s\n" % (i, x))
    w("\nC. Keys to reset, from the Machine Registry%s:\n" % (" and the Brain Registry" if hod else ""))
    if not p["keys"]:
        w("  none: no Key account, Built by or Secret seen by names them, so no Secret is reset%s.\n" % (
            " (staff never saw one)" if p["kind"] == "staff" else ""))
    for k in p["keys"]:
        w("  - [%s] %s (%s%s): %s.\n" % ("MUST" if k["level"] == "must" else "IF SEEN", k["app"], k["kind"],
                                        ", on %s" % k["machine"] if k["machine"] else "", "; ".join(k["why"])))
        if k.get("source"):
            w("      and %s.\n" % k["source"])
    must = [k for k in p["keys"] if k["level"] == "must"]
    w("\nD. The Chief in the developer console, in this order (only the Chief):\n")
    w("  Step 1, transfer the app owner. For each app below the console shows them as owner of: the app, Members management, "
      "Transfer ownership, to the Chief. They stop seeing the app at once, but a Secret they copied still works until step 2.\n")
    for k in [k for k in p["keys"] if k["transfer"]] or [{"app": "none listed"}]:
        w("    - %s\n" % k["app"])
    w("  Step 2, reset the App Secret, only for the apps below, each for the reason section C prints. Credentials and basic "
      "info, Reset: the old Secret is refused at once (20002). Then type the new one where the line says, and run that "
      "machine's check:\n")
    for k in must or [{"app": "none: no Secret is reset", "install": [], "disable": False}]:
        w("    - %s%s\n" % (k["app"], "".join("\n        %s" % i for i in k["install"]) or
                           ("\n        the new Secret goes nowhere: the app is disabled in step 3" if k["disable"] else "")))
    if [k for k in p["keys"] if k["level"] != "must"]:
        w("    An IF SEEN app is reset the same way when the answer is yes. ")
    else:
        w("    ")
    w("A login they already hold keeps working until it expires, about two hours (tested); it does not renew.\n")
    w("  Step 3, disable. Only their own apps (never a gate app): Admin Console, App management (应用管理), the app, Disable (停用); "
      "write down where Lark puts it if it is elsewhere:\n")
    for k in [k for k in p["keys"] if k["disable"]]:
        w("    - %s\n" % k["app"])
    w("    - every app that list shows them as the creator of (their own custom apps; the registry does not record these).\n")
    w("\nE. Deactivating their Lark account (the Chief, Admin Console, by hand; not yet tried on a real account, a "
      "known limitation: write down what each step shows):\n")
    w("  1. Before: note the time; as the Chief, open one of their old pages (it must open).\n")
    w("  2. Admin Console, Organization, Members and departments, find %s, Deactivate (停用) or Resign; choose to transfer "
      "their documents to the Chief when Lark offers it (their pages are the Chief's already).\n" % p["name"])
    w("  3. Right after: from their computer (if still at hand) one lark-cli call with their login: write down whether Lark "
      "refuses it now or only after the token expires (about two hours).\n")
    w("  4. As the Chief: their old pages still open; %sRequests rows assigned to them stay (%s).\n" % (
        "the subtree root lists no edit for them; " if hod else "", "the successor gets them through re-home" if hod else "the Chief reassigns them"))
    if hod:
        w("  5. Their Person app: its Secret was reset in D step 2 and it is disabled in D step 3; write down whether a call with "
          "the old Secret is refused (20002).\n")
        w("\nF. Then the hand-over: the caretaker holds their pages until a successor is named by %s; the successor's "
          "Session follows my-second-brain's references/re-home.md, page by page, from the export's manifest.\n" % (
              p["successor_due"] or "the Successor due date"))
    w("\nWhen every part is done: python3 handover.py verify --name \"%s\" (the same read; exit 1 names what is still missing).\n" % p["name"])


def verb_leave(args):
    p = leave_plan(args)
    if args.json:
        print(json.dumps(p, ensure_ascii=False, indent=1))
    else:
        print_leave(p)
    return EXIT_OK, None, None


# [verify]

def verb_verify(args):
    """Read only: what the reads can prove of a finished leaving. Exit 1 on any miss."""
    p = leave_plan(args)
    misses, oks = [], []

    def ok(cond, good, bad):
        (oks if cond else misses).append(good if cond else bad)
    ok(p["staff_status"] == "Left", "the Staff Roster says Left", "the Staff Roster says %s, not Left (org.py people-remove)" % (p["staff_status"] or "nothing"))
    ok(not p["super_admin"], "the Super Admin tick is not theirs", "the Staff Roster still ticks them Super Admin (handover.py super-admin first)")
    if p["brain"]:
        ok(p["status"] == "Left" and p["caretaker"] and p["successor_due"], "the Brain Registry row is Left, with a caretaker and a successor date",
           "the Brain Registry row is %s%s (org.py mark-left)" % (p["status"], "" if p["status"] != "Left" else " without a caretaker or a successor date"))
    for s_ in p["seats"]:
        misses.append("the %s still names them %s of %s" % (s_["registry"], s_["seat"], s_["row"]))
    if not p["seats"]:
        oks.append("no live Machine Registry or Table Registry Duty names them")
    live = [k for k in p["keys"] if k["level"] == "must" and k["kind"] in ("Remote Port",)]
    for k in live:
        misses.append("their Remote Port %s is still a live row (registry.py remove-machine, once its app is disabled)" % k["app"])
    found = []
    for h in login_homes(args):
        found += [f for f in stored_logins(h) if theirs(f, p["name"], [], [p["union_id"]] if p["union_id"] else [], [])]
    ok(not found, "no stored login of theirs on this computer",
       "%d stored login%s of theirs on this computer (handover.py logins --name \"%s\" --delete)" % (len(found), "" if len(found) == 1 else "s", p["name"]))
    if p["brain"]:
        if args.backup_config or args.local or args.offsite:
            local, off = export_folders(args)
            got = []
            for root in (local, off):
                d = os.path.join(root, "leavers")
                names = sorted(x for x in (os.listdir(d) if os.path.isdir(d) else []) if x.startswith(slug(p["brain"]) + "-") and not x.startswith("."))
                m = rp.read_json(os.path.join(d, names[-1], "manifest.json")) if names else None
                got.append(bool(m and m.get("complete")))
            ok(all(got), "the newest export is in both copies and complete", "no complete export in %s (handover.py export)" % (
                " and ".join(w_ for w_, g in zip(("the local folder", "the off-machine folder"), got) if not g)))
        else:
            misses.append("the export was not looked for: give --backup-config (or --local and --offsite)")
    for x in oks:
        print("OK: %s." % x)
    for x in misses:
        print("MISSING: %s." % x)
    print("BY HAND (reads cannot prove these): each reset machine's check passes and its old Secret is refused (20002); "
          "%sthey are out of every Gate bot group; the Chief still opens their pages and their Requests rows are there; "
          "two hours on, every machine's status is clean with a fresh heartbeat." % (
              "their Person app answers 'not enabled'; the subtree root lists no edit for them; " if p["brain"] else ""))
    if misses:
        return EXIT_PROBLEM, "NOT DONE: %d thing%s still missing for %s." % (len(misses), "" if len(misses) == 1 else "s", p["name"]), \
            "do what each MISSING line says, then run verify again."
    return EXIT_OK, "VERIFIED: everything the registry and this computer can show is done for %s." % p["name"], None


# [export]

def kind_of(n, has_child):
    if n.get("depth") == 0:
        return "root"
    if (n.get("title") or "").startswith(ARCHIVED_PREFIX):
        return "archived"
    if n.get("fingerprint"):
        return "page"
    if n.get("readError"):
        return "unread"
    return "folder" if has_child else "other"


def export_folders(args):
    if args.backup_config:
        b = rp.read_json(os.path.abspath(os.path.expanduser(args.backup_config)))
        if not b or not b.get("local") or not b.get("offsite"):
            raise Stop(EXIT_CONFIG, "FAILED: %s has no local and off-machine folders." % args.backup_config,
                       "give --local and --offsite instead.")
        local, off = b["local"], b["offsite"]
    else:
        local, off = args.local, args.offsite
    if not local or not off:
        raise Stop(EXIT_CONFIG, "FAILED: an export is written twice: --local and --offsite, or --backup-config.", None)
    local, off = os.path.realpath(os.path.expanduser(local)), os.path.realpath(os.path.expanduser(off))
    for label, p in (("the local folder", local), ("the off-machine folder", off)):
        if not os.path.isdir(p):
            raise Stop(EXIT_CONFIG, "FAILED: %s %s is not there." % (label, p),
                       "it must already exist (the off-machine one mounted and syncing); nothing was read.")
    if local == off or local.startswith(off + os.sep) or off.startswith(local + os.sep):
        raise Stop(EXIT_CONFIG, "FAILED: the local folder and the off-machine folder must be separate folders.", None)
    return local, off


def verb_export(args):
    src = auditor_source(args)
    cfg = src["cfg"]
    local, off = export_folders(args)
    company = read_company(src)
    brain = one_brain(company, args.brain)
    root = token_of(text(brain, "Subtree root"))
    if not root:
        raise Stop(EXIT_CONFIG, "FAILED: the Brain Registry row of '%s' has no Subtree root." % args.brain,
                   "the Chief fills it in (org.py brain-add --subtree-root); there is nothing to export without it.")
    now = datetime.datetime.now()
    name = "%s-%s" % (slug(args.brain), now.strftime("%Y-%m-%d-%H%M%S"))
    while os.path.exists(os.path.join(local, "leavers", name)) or os.path.exists(os.path.join(off, "leavers", name)):
        name += "-x"
    work = os.path.join(local, "leavers", "." + name + ".partial")
    os.makedirs(os.path.join(work, "pages"), mode=0o700)
    walk_file = os.path.join(work, "walk.json")
    env = dict(os.environ)
    env.update(cfg.get("test_env") or {})
    env["PATH"] = cfg.get("path") or env.get("PATH", "")
    p = subprocess.run([cfg["node_bin"], os.path.join(HERE, "export.mjs"), "--auditor-home", cfg["home"], "--root", root,
                        "--pages", os.path.join(work, "pages"), "--out", walk_file], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60 * 60)
    w = rp.read_json(walk_file) or {}
    if p.returncode != 0 or not w.get("ok"):
        why = w.get("why") or (p.stderr or p.stdout).strip()[-300:] or "exit %s" % p.returncode
        nxt = ("share the root with the Auditor app (wiki-sync share-app --app-id <the Auditor's> --on root, from the brain's "
               "own vault or the Chief's), then run this again" if why in ("denied", "missing") else
               "run auditor.py check, then this again")
        raise Stop(EXIT_LARK if p.returncode in (0, 3) else EXIT_CONFIG,
                   "FAILED: the subtree root %s could not be read as the Auditor app (%s). Nothing is kept as an export; "
                   "the partial folder %s is left for you to look at." % (root, why, work), nxt)
    os.remove(walk_file)
    parents = {n["parent"] for n in w["nodes"]}
    base_url = (cfg.get("base_url") or "").rstrip("/")
    nodes = []
    for n in w["nodes"]:
        e = {"token": n["token"], "parent": n.get("parent", ""), "depth": n.get("depth"), "title": n.get("title", ""),
             "kind": kind_of(n, n["token"] in parents), "url": "%s/wiki/%s" % (base_url, n["token"]), "owner": n.get("owner", ""),
             "obj_type": n.get("objType", ""), "sharing": n.get("sharing", ""), "fingerprint": n.get("fingerprint") or "",
             "published": n.get("published") or "", "author": n.get("author") or "", "reviewed": n.get("reviewed") or "",
             "text_hash": n.get("hash") or "", "file": n.get("file") or ""}
        if n.get("file"):
            e["sha256"] = sha_file(os.path.join(work, n["file"]))
        if n.get("readError"):
            e["read_error"] = n["readError"]
        nodes.append(e)
    unread = [n["token"] for n in nodes if n.get("read_error")]
    final_local, final_off = os.path.join(local, "leavers", name), os.path.join(off, "leavers", name)
    manifest = {"export_version": EXPORT_VERSION, "brain": text(brain, "Brain"), "person": rules.person_of(brain) or "",
                "status": sel(brain, "Status") or "Active", "left_on": day(cell(brain, "Left on")),
                "subtree_root": root, "root_url": "%s/wiki/%s" % (base_url, root), "space": w.get("space", ""),
                "exported_at": now.isoformat(timespec="seconds"), "exported_as": "the Auditor app %s" % cfg.get("app_id"),
                "complete": bool(w.get("complete")) and not unread, "unread": unread,
                "copies": {"local": final_local, "offsite": final_off}, "nodes": nodes}
    rp.write_json(os.path.join(work, "manifest.json"), manifest)
    os.rename(work, final_local)
    os.makedirs(os.path.join(off, "leavers"), mode=0o700, exist_ok=True)
    shutil.copytree(final_local, final_off + ".partial")
    os.rename(final_off + ".partial", final_off)
    problems = []
    for where, folder in (("the local copy", final_local), ("the off-machine copy", final_off)):
        back = rp.read_json(os.path.join(folder, "manifest.json"))
        if back != manifest:
            problems.append("%s: its manifest.json does not read back as written" % where)
            continue
        for n in nodes:
            if n.get("file") and (not os.path.exists(os.path.join(folder, n["file"])) or sha_file(os.path.join(folder, n["file"])) != n["sha256"]):
                problems.append("%s: %s does not read back as written" % (where, n["file"]))
    pages = [n for n in nodes if n["kind"] in ("page", "other")]
    print("EXPORTED: %s's subtree %s, read as the Auditor app: %d pages, %d folders, %d archived, %d unread; every page's "
          "fingerprint is in the manifest." % (manifest["brain"], root, len(pages), len([n for n in nodes if n["kind"] in ("folder", "root")]),
                                              len([n for n in nodes if n["kind"] == "archived"]), len(unread)))
    print("  local:       %s" % final_local)
    print("  off-machine: %s" % final_off)
    if problems:
        for x in problems:
            print("FAILED: %s." % x)
        raise Stop(EXIT_PROBLEM, "FAILED: the export is written but a copy did not read back. Both folders are kept.",
                   "check the off-machine folder is mounted and has room, then run export again (it writes a new folder).")
    if not manifest["complete"]:
        return EXIT_PROBLEM, "INCOMPLETE: %s could not be read in full (%s). Both copies are kept and say so." % (
            root, ", ".join(unread) if unread else "a listing failed"), \
            "run auditor.py check, then export again: it writes a new dated folder beside this one."
    return EXIT_OK, "Both copies read back. The successor's re-home works from manifest.json (my-second-brain references/re-home.md).", None


# [logins]

def login_homes(args):
    homes = [os.path.abspath(os.path.expanduser(h)) for h in (args.home or [])]
    roots = args.root or [os.path.expanduser("~/Library/Application Support/breakthrough-company-os")]
    for r in roots:
        r = os.path.abspath(os.path.expanduser(r))
        if not os.path.isdir(r):
            continue
        for d in sorted(os.listdir(r)):
            h = os.path.join(r, d)
            if os.path.isdir(os.path.join(h, "logins")) and h not in homes:
                homes.append(h)
    return homes


def stored_logins(home):
    out = []
    ldir = os.path.join(home, "logins")
    if not os.path.isdir(ldir):
        return out
    for holder in LOGIN_HOLDERS:
        people = (rp.read_json(os.path.join(home, *holder["people"])) or {}).get("people") or {}
        for s in sorted(os.listdir(ldir)):
            d = os.path.join(ldir, s)
            if os.path.isdir(d) and not os.path.islink(d) and os.path.exists(os.path.join(d, holder["mark"])):
                rec = people.get(s) or {}
                out.append({"home": home, "slug": s, "kind": holder["kind"], "holder": holder, "name": rec.get("name") or "",
                            "open_ids": [x for x in (rec.get("open_id"), rec.get("login_open_id")) if x],
                            "union_id": rec.get("union_id") or "", "paired_at": rec.get("paired_at") or ""})
    return out


def theirs(f, name, open_ids, union_ids, slugs):
    """Why a stored login is the leaver's: by name, open_id, Union ID or slug. A Gate bot login made before the Union
    ID and the name were kept with it has neither: it is found by its open_id or its slug."""
    why = []
    if name and f["name"] and norm(f["name"]) == norm(name):
        why.append("name")
    if set(open_ids or []) & set(f["open_ids"]):
        why.append("open_id")
    if f["union_id"] and f["union_id"] in (union_ids or []):
        why.append("Union ID")
    if any(s in (f["slug"], "%s:%s" % (f["home"], f["slug"])) for s in (slugs or [])):
        why.append("slug")
    return why


def verb_logins(args):
    if not (args.name or args.open_id or args.slug or args.union_id):
        raise Stop(EXIT_CONFIG, "FAILED: say whose: --name, --union-id, --open-id or --slug.", None)
    found = []
    for h in login_homes(args):
        found += stored_logins(h)
    for f in found:
        f["why"] = theirs(f, args.name, args.open_id, args.union_id, args.slug)
    print("Stored Lark logins on this computer: %d." % len(found))
    for f in found:
        print("  %s %s  %s: %s, authorized %s%s" % (f["kind"], f["home"], f["slug"], f["name"] or "(no name kept)",
                                                   f["paired_at"][:10] or "?", "   <- theirs (by %s)" % ", ".join(f["why"]) if f["why"] else ""))
    mine = [f for f in found if f["why"]]
    if not mine:
        return EXIT_OK, "No stored login of theirs on this computer.", \
            "a Gate bot login made before it kept the name shows none: give --open-id (as that bot knows them) or --slug from the list above."
    if not args.delete:
        return EXIT_OK, "%d of theirs. Nothing was removed." % len(mine), "run this again with --delete to remove them."
    problems = []
    for f in mine:
        script = os.path.join(SCRIPTS, *f["holder"]["script"])
        if not os.path.exists(script):
            problems.append("%s %s: this copy of the skill has no %s; nothing was removed there" % (f["kind"], f["slug"], f["holder"]["script"][1]))
            continue
        p = subprocess.run([sys.executable, script] + f["holder"]["args"](f["home"], f["slug"]), capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        gone = not os.path.exists(os.path.join(f["home"], "logins", f["slug"]))
        if p.returncode == 0 and gone:
            print("REMOVED: %s's stored login %s on %s (%s), by its own verb; the folder is gone." % (
                f["name"] or args.name or f["slug"], f["slug"], f["kind"], f["home"]))
        else:
            said = (p.stdout + p.stderr).strip().splitlines()
            problems.append("%s %s: its remover said: %s" % (f["kind"], f["slug"], " / ".join(said[-2:]) or "exit %s" % p.returncode))
    if problems:
        for x in problems:
            print("FAILED: %s." % x)
        return EXIT_PROBLEM, "Some of their logins are still here.", \
            "do what each line says (a Watcher refuses while they still confirm for it: the Chief names another Confirmer, " \
            "add-watcher again with them), then run this again. That app's Secret is reset only when the Machine Registry's " \
            "Secret seen by names them (leave, section C)."
    return EXIT_OK, "Their stored logins on this computer are gone. Run this on every other computer that holds one.", None


# [super-admin]

def verb_super_admin(args):
    src = registry_source(args)
    computer, fixed, kit_keys = kit_info(args)
    company = read_company(src)
    old = [r for r in company["staff"] if norm(text(r, "Name")) == norm(args.from_)]
    new = [r for r in company["staff"] if norm(text(r, "Name")) == norm(args.to) and sel(r, "Status") != "Left"]
    if len(old) != 1:
        raise Stop(EXIT_CONFIG, "FAILED: the Staff Roster has %d rows named '%s'." % (len(old), args.from_), "give --from as the Name column says.")
    if len(new) != 1 or role(new[0]) not in ("Chief", "Lead"):
        raise Stop(EXIT_CONFIG, "FAILED: '%s' is not one Active Chief or Lead on the Staff Roster (the Super Admin is the "
                   "Chief or a Lead the Chief names)." % args.to, "people-add them first, or name someone else.")
    if not rules._ticked(cell(old[0], "Super Admin")):
        ticked = [text(r, "Name") for r in company["staff"] if rules._ticked(cell(r, "Super Admin"))]
        raise Stop(EXIT_CONFIG, "FAILED: the Staff Roster ticks %s as Super Admin, not '%s'." % (", ".join(ticked) or "nobody", args.from_),
                   "give --from the person ticked now.")
    to_founder = role(new[0]) == "Chief"
    apps = []
    for r in company["machine"]:
        if day(cell(r, "Removed on")) or sel(r, "Kind") not in GATE_KINDS:
            continue
        apps.append({"app": text(r, "Name"), "kind": sel(r, "Kind"), "machine": text(r, "Machine"),
                     "install": [install_line(text(r, "Machine"), s, a, computer, fixed) for s, a in key_items(text(r, "Key location"))]})
    for k in kit_keys:
        apps.append({"app": k["what"], "kind": "company computer", "machine": computer or "",
                     "install": [install_line(computer, k["service"], k["account"], computer, fixed)]})
    plan = {"from": text(old[0], "Name"), "to": text(new[0], "Name"), "to_role": role(new[0]), "apps": apps,
            "read_at": datetime.date.today().isoformat()}
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=1))
        return EXIT_OK, None, None
    w = sys.stdout.write
    w("SUPER ADMIN CHANGE: %s to %s (%s). Read as %s on %s; nothing was changed.\n" % (
        plan["from"], plan["to"], plan["to_role"], src["who"], plan["read_at"]))
    w("\n1. The tick (the Chief's Session): python3 org.py people-add --state <state> --person %s --name \"%s\" --role %s "
      "--super-admin. Exactly one Super Admin: the tick moves and is read back.\n" % (
          "me" if to_founder else "<their ou_...>", plan["to"], plan["to_role"]))
    w("2. The two grants, by the Chief in Lark:\n")
    w("   - Admin Console, Roles: take %s out of the custom administrator role (members only, never security or app "
      "management)%s.\n" % (plan["from"], "" if to_founder else ", and put %s in it" % plan["to"]))
    w("   - The registry Base: %s back to can view (a Lead keeps view; anyone else, removed)%s. Machine Health lives in the "
      "Operations Base, which every Lead can edit already.\n" % (plan["from"], "" if to_founder else "; %s can edit" % plan["to"]))
    w("3. Every gate app (whatever they built or saw is reset). For each, in this order, in the developer console:\n")
    w("   transfer the owner to %s (Members management, Transfer ownership; skip when the Chief owns it already), reset the "
      "App Secret, type the new one where the line says, run that machine's check. Disable none of them.\n" % (
          "the Chief" if to_founder else "the Chief or %s" % plan["to"]))
    for a in apps:
        w("   - %s (%s)%s\n" % (a["app"], a["kind"], "".join("\n       %s" % i for i in a["install"])))
    if not kit_keys:
        w("   - and the company computer's own apps (the heartbeat app, the backup app): give --kit <the kit folder> to list them.\n")
    w("   Their developer collaborator rights on every app: remove them, or lower to operations (operations cannot see a Secret).\n")
    w("4. The company computer's doors, by the Chief at the computer as its admin account: change the maintenance "
      "account's password (System Settings, Users and Groups) and take %s's key out of its SSH authorized keys; take %s's "
      "devices out of the tailnet (Tailscale admin console) unless they still need it as a Lead. Then, from %s's maintenance "
      "folder: ./maint doors passes only with one SSH key (the new Super Admin's) and today's date for the password. Restart the computer "
      "once and unlock it with the new password through ./maint unlock (that password is also the FileVault unlock). This "
      "step is done only when ./maint status shows every machine back.\n" % (plan["from"], plan["from"], plan["to"]))
    w("5. About two hours later (a login made with an old Secret renews no more after that): each machine's status, then "
      "the Support bot's next heartbeat in Machine Health.\n")
    w("6. If %s is also leaving the company: python3 handover.py leave --name \"%s\".\n" % (plan["from"], plan["from"]))
    return EXIT_OK, None, None


# [main]

def main(argv=None):
    ap = argparse.ArgumentParser(prog="handover.py", description="Someone leaves, or the Super Admin changes.")
    sub = ap.add_subparsers(dest="verb", required=True)
    def reader(p):
        p.add_argument("--auditor-home")
        p.add_argument("--profile", help="read the registry as the Chief's own lark-cli login (no Auditor needed)")
        p.add_argument("--registry-state", help="the Chief's registry state file, with --profile")
        p.add_argument("--lark-bin")
    for verb in ("leave", "verify"):
        p = sub.add_parser(verb)
        p.add_argument("--name", help="the leaver, as the Staff Roster's Name column says it")
        p.add_argument("--brain", help="their brain, as the Brain Registry says it (only when it differs from the name)")
        reader(p)
        p.add_argument("--kit", help="the company computer's kit folder: its own apps' keys are listed too")
        p.add_argument("--company-computer", help="the company computer's name, as the Machine column says it")
        if verb == "leave":
            p.add_argument("--json", action="store_true")
    for x in ("--local", "--offsite", "--backup-config"):
        p.add_argument(x, help="where verify looks for the export" if x == "--backup-config" else argparse.SUPPRESS)
    p.add_argument("--root", action="append", help="a folder whose machine homes are looked through for stored logins")
    p.add_argument("--home", action="append", help="one machine home")
    p = sub.add_parser("export")
    p.add_argument("--brain", required=True)
    p.add_argument("--auditor-home")
    p.add_argument("--local")
    p.add_argument("--offsite")
    p.add_argument("--backup-config", help="the backup's backup-config.json: its local and off-machine folders")
    p = sub.add_parser("logins")
    p.add_argument("--name")
    p.add_argument("--open-id", action="append")
    p.add_argument("--slug", action="append", help="a login's id from the list, or <home>:<id>")
    p.add_argument("--union-id", action="append", help="the Staff Roster's Union ID (a Gate bot keeps it with each login)")
    p.add_argument("--root", action="append", help="a folder whose machine homes are looked through (default: this user's)")
    p.add_argument("--home", action="append", help="one machine home")
    p.add_argument("--delete", action="store_true")
    p = sub.add_parser("super-admin")
    p.add_argument("--from", dest="from_", required=True)
    p.add_argument("--to", required=True)
    reader(p)
    p.add_argument("--kit")
    p.add_argument("--company-computer")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    verbs = {"leave": verb_leave, "verify": verb_verify, "export": verb_export, "logins": verb_logins, "super-admin": verb_super_admin}
    try:
        code, line, nxt = verbs[args.verb](args)
    except Exception as exc:  # a Stop, from this file or from a script it loaded (each has its own class)
        if not is_stop(exc):
            raise
        code, line, nxt = exc.code, exc.line, exc.nxt
    if line:
        print(line)
    if nxt:
        print("Next: %s" % nxt)
    return code


if __name__ == "__main__":
    sys.exit(main())
