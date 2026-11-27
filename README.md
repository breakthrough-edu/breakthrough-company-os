# Breakthrough Company OS

The company layer of the Headless Company OS. `my-second-brain` is the Chief's own brain: their vault, their wiki, and the company's registry and Data Hub in Lark. This repo adds the programs that keep the company running when nobody is at a keyboard, each under its own Lark app identity and each allowed exactly what the registry says.

**v1.0.0. It needs `my-second-brain` v5.0.0 or later.** The registry contract lives there, not here: `my-second-brain/scripts/registry/registry-schema.json` is the one source, and this repo carries a printed copy (`breakthrough-company-os/scripts/pipe/registry-schema.json`) that `dev/sync-registry-schema.py --msb <checkout> --check` holds equal. A registry made by an older or newer `my-second-brain` stops every Pipe with exit 4, and the line names which side to update.

People are named by what they do: the **Chief** (whoever owns the company's system), a **Lead** (who runs a part of the company and has their own brain), and **Staff**. A person's **Duty** on a table or a machine (Approver, Backup approver, Data Owner, Confirmer, Backup confirmer) is written in the registry.

## What it ships

- the **company computer kit**: one desktop Mac that never sleeps, where every machine runs as a hidden bot user with nobody logged in and comes back by itself after a restart; a maintenance account for the Super Admin over SSH through the Tailscale app; the **backup** (a daily copy of the Data Hub's Source tables, on the computer and off it) and the **heartbeat** (each machine's state in Machine Health, with an alarm in Lark when the beat stops);
- the **Gate bot**: one Lark bot per purpose in one internal group, that answers from the wiki folders shared to it and adds, looks up, changes and shows records as the person talking to it, each write on a card that person presses; a change their role does not allow goes to the table's Approver, then the Backup approver, and closes after 7 days;
- the **Support bot** (`scripts/support-bot/`): staff report problems in a private chat; the Super Admin hears of every system problem and usage alert; the asker hears when it is closed; no model;
- the **Auditor**: a daily job that reports what is wrong in the wiki and the Data Hub into Requests;
- the **Watcher**: it drafts records from a WhatsApp group, the Watcher bot's private chat or a Lark Form's Intake Table, and writes each one into the Data Hub only when its Confirmer presses a Lark card. A money record waits for its approver, is reminded at the table's Overdue hours, goes to the Backup approver at twice that (the first press wins), and expires unwritten after 7 days;
- the **Pipe**: it copies records from other software into one Mirror table of the Data Hub, one way, and nothing else;
- the **Remote Port**: the Chief's own Claude Code Session, reached from their Lark private chat when they are away from the desk. Seven kinds of command (a message to anyone, deleting, changing who can see something, publishing, named money commands, reaching an address or host outside, running something outside the gate) are held by a gate and run only when the Chief presses the card, by the program, byte for byte. How it is built and where its edges are: [breakthrough-company-os/scripts/remote-port/README.md](breakthrough-company-os/scripts/remote-port/README.md);
- the **maintenance folder**: the Super Admin's own folder, opened in Claude Code, where `./maint` looks after the company computer; the steps only the Chief may take are printed for the Chief;
- **someone leaves**: `handover.py` and the `breakthrough-someone-leaves` skill walk the Chief through a person leaving, part by part, with a check after each; nothing they made is deleted.

Every resident machine runs on the computer's subscription login; an optional API key switch, off by default, is in `references/api-key-switch.md`.

## Install

```bash
npx skills add -g breakthrough-edu/breakthrough-company-os
```

It offers two skills, `breakthrough-company-os` and `breakthrough-someone-leaves`: take both.

Then, in Claude Code, say "add a Watcher" or "加一个 Gate bot", "加一条 Pipe" or "add my Remote Port". `my-second-brain` does the Chief's half (the registry rows, the stamp, the sharing, or the Remote Port's row and app) and hands over to this skill for the machine's half. The company computer itself is set up with [references/set-up-the-company-computer.md](breakthrough-company-os/references/set-up-the-company-computer.md).

## What a Pipe does and never does

| Does | Never does |
|---|---|
| reads one source (an export file dropped into a folder, or another Lark Base) | writes a Source table, makes or changes a column, deletes a row |
| matches rows on `Source Ref` and writes only what changed | talks to a person, sends a card or a message |
| marks a row the source no longer lists with one `Sync Note` | reads or writes the registry beyond its own row and the schema version |
| reads back every row it wrote | uses a lark-cli profile or the Chief's login |

## Layout

```
breakthrough-company-os/            the skill (what `npx skills add` installs)
  SKILL.md
  references/                       one file per job: add and remove each machine, the company computer,
                                    moving a machine onto it, the Super Admin, someone leaves, the API key switch
  scripts/pipe/                     pipe.py, adapters.py, xlsx_reader.py, the schema copy
  scripts/remote-port/              remote_port.py (install verbs) and daemon/ (Node, no npm dependency)
  scripts/watcher/                  the Watcher: watcher.py (install side) and daemon/
  scripts/gate-bot/                 the Gate bot: gate_bot.py (install side) and daemon/
  scripts/support-bot/              the Support bot: support_bot.py (install side) and daemon/
  scripts/auditor/                  the Auditor: auditor.py (install side) and daemon/
  scripts/company-computer/         the company computer's install kit builder and its fixed scripts (heartbeat, maintenance verbs, acceptance)
  scripts/handover/                 someone leaves, the Super Admin changes: handover.py and export.mjs
  scripts/shared/                   the daemon code the machines share (Node, no npm dependency)
  scripts/package.json              maps the daemons' '#shared/' imports to scripts/shared/
  maintenance/                      the Super Admin's maintenance folder (template and maint.py)
breakthrough-someone-leaves/        the second skill: walks the Chief through handover.py, part by part
dev/                                tests and fixtures; never installed
```

## Tests

```bash
python3 dev/pipe-accept.py --msb <path to your my-second-brain checkout>
python3 dev/remote-port-accept.py --msb <path to your my-second-brain checkout>
python3 dev/watcher-accept.py
python3 dev/shared-accept.py
python3 dev/company-computer-accept.py --msb <path to your my-second-brain checkout>
python3 dev/gate-bot-accept.py --msb <path to your my-second-brain checkout>
python3 dev/support-bot-accept.py
python3 dev/auditor-accept.py --msb <path to your my-second-brain checkout>
python3 dev/maintenance-accept.py
python3 dev/handover-accept.py --msb <path to your my-second-brain checkout>
```

Offline: a fake lark-cli, a fake Keychain and a local token server; no network. Run them one at a time. With `--msb` left out, `auditor-accept.py` and `handover-accept.py` look for a `my-second-brain` checkout beside this repo. `pipe-accept.py --live` also runs one part against a Lark organization you name.

MIT License.
