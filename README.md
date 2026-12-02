# Breakthrough Company OS

**The programs that keep a company running when nobody is at a keyboard.**

A set of Lark bots and scheduled programs for a small company that runs on Claude Code and Lark. They answer staff from the company wiki, turn chat messages into records, copy data in from other software, check the system every day, and let the Chief reach their own Claude Code Session from their phone. Each one runs under its own Lark app identity and is allowed exactly what the company's registry says.

This is the company layer of the Headless Company OS. It is built on top of **[my-second-brain](https://github.com/breakthrough-edu/my-second-brain)**, which is the Chief's own brain: their vault, their wiki, and the company's registry and Data Hub in Lark. Set that up first. This repo adds the machines.

## Who is who

People are named by what they do:

- the **Chief** owns the company's system;
- a **Lead** runs a part of the company and has their own brain;
- **Staff** reach the company's records through its Lark bots and install nothing.

A person's **Duty** on a table or a machine (Approver, Backup approver, Data Owner, Confirmer, Backup confirmer) is written in the registry. The **Super Admin** is the person who keeps the company computer and its machines running: the Chief by default, or the one Lead the Chief names.

## What you get

| Machine | What it does |
|---|---|
| **Company computer kit** | One desktop Mac that never sleeps. Every machine runs on it as a hidden bot user with nobody logged in and comes back by itself after a restart. It brings the **backup** (a daily copy of the Data Hub's Source tables, on the computer and off it) and the **heartbeat** (each machine's state in Machine Health, with an alarm in Lark when the beat stops). |
| **Gate bot** | One Lark bot per purpose, in one internal group. It answers from the wiki folders shared to it, and adds, looks up, changes and shows records as the person talking to it. Every write is a card that person presses. A change their role does not allow goes to the table's Approver, then the Backup approver, and closes after 7 days. |
| **Watcher** | Drafts records from a WhatsApp group, the Watcher bot's private chat or a Lark Form's Intake Table. It writes each one into the Data Hub only when its Confirmer presses a Lark card. A money record waits for its approver, is reminded at the table's Overdue hours, goes to the Backup approver at twice that (the first press wins), and expires unwritten after 7 days. |
| **Pipe** | Copies records from other software into one Mirror table of the Data Hub, one way, and nothing else. |
| **Support bot** | Staff report problems in a private chat. The Super Admin hears of every system problem and usage alert, and the person who asked hears when it is closed. It has no model. |
| **Auditor** | A daily job that reports what is wrong in the wiki and the Data Hub into Requests. |
| **Remote Port** | The Chief's own Claude Code Session, reached from their Lark private chat when they are away from the desk. Seven kinds of command (a message to anyone, deleting, changing who can see something, publishing, named money commands, reaching an address or host outside, running something outside the gate) are held by a gate and run only when the Chief presses the card, by the program, byte for byte. |
| **Maintenance folder** | The Super Admin's own folder, opened in Claude Code, where `./maint` looks after the company computer. The steps only the Chief may take are printed for the Chief. |
| **Someone leaves** | `handover.py` and the `breakthrough-someone-leaves` skill walk the Chief through a person leaving, part by part, with a check after each. Nothing they made is deleted. |

Every machine runs Claude on the computer's own subscription login. An optional API key switch, off by default, is in [references/api-key-switch.md](breakthrough-company-os/references/api-key-switch.md).

## What you need

- **`my-second-brain` v5.0.0 or later**, set up through its second half: the registry and the Data Hub live there.
- **Your company's Lark.** On Lark's Starter plan a Gate bot's record lines wait for Pro.
- **A desktop Mac that never sleeps** for the company computer (a Mac mini is enough). A laptop is refused.
- On that Mac: Claude Code, Node, `lark-cli`, and the Tailscale app for the Super Admin's maintenance access.

## Install

```bash
npx skills add -g breakthrough-edu/breakthrough-company-os
```

It offers two skills, `breakthrough-company-os` and `breakthrough-someone-leaves`: take both.

Then, in Claude Code, say what you want, in English or 中文: "add a Watcher", "加一个 Gate bot", "加一条 Pipe" or "add my Remote Port". `my-second-brain` does the Chief's half (the registry rows, the stamp, the sharing, or the Remote Port's row and app) and hands over to this skill for the machine's half.

The company computer itself is set up with [references/set-up-the-company-computer.md](breakthrough-company-os/references/set-up-the-company-computer.md).

To update, update both repos together: `my-second-brain` first, then this one. An update changes the skills only, never the code your machines run: each runs its own copy. After updating, open a new Claude Code session and say **"apply the new version to my machines"** (「把新版套到我的机器上」): it lists which machines run older code, and swaps, restarts and checks each one only on your yes, keeping the old code so one command can put it back. The company computer is updated with `./maint apply-update` from the maintenance folder.

## How it stays safe

- **One app per machine.** Each machine has its own Lark app and only the access its registry row gives it.
- **A person presses.** The Gate bot and the Watcher write a record into the Data Hub only when a person presses a Lark card, under that person's own login. Nothing is ever written by waiting.
- **Money waits for its approver.** A card nobody answers is reminded, passed to the backup, and expires unwritten after 7 days.
- **Nothing is deleted.** A Pipe never deletes a row, and nothing a leaver made is deleted.

What a Pipe does and never does:

| Does | Never does |
|---|---|
| reads one source (an export file dropped into a folder, or another Lark Base) | writes a Source table, makes or changes a column, deletes a row |
| matches rows on `Source Ref` and writes only what changed | talks to a person, sends a card or a message |
| marks a row the source no longer lists with one `Sync Note` | reads or writes the registry beyond its own row and the schema version |
| reads back every row it wrote | uses a lark-cli profile or the Chief's login |

## Plain limits

- The Watcher's WhatsApp route reads WhatsApp Desktop's own database, which WhatsApp has not approved. An update can stop that route without notice; forwarding a message into the Watcher bot is the other way in.
- The Watcher does not read voice notes or videos. The card lists each one it left out.
- The Remote Port lives on a desktop Mac that stays on. What it holds and where its edges are is in [its README](breakthrough-company-os/scripts/remote-port/README.md).

## Where to read more

- Adding and removing each machine: [breakthrough-company-os/references/](breakthrough-company-os/references/) (`add-a-pipe.md`, `add-a-watcher.md`, `add-a-gate-bot.md`, `add-a-remote-port.md`, `add-the-support-bot.md`, `add-the-auditor.md`, and the `remove-` files)
- The Super Admin: [references/super-admin.md](breakthrough-company-os/references/super-admin.md)
- Someone leaves: [references/someone-leaves.md](breakthrough-company-os/references/someone-leaves.md)
- How each machine is built: the `README.md` in each folder of [breakthrough-company-os/scripts/](breakthrough-company-os/scripts/)
- What each release changed: [CHANGELOG.md](CHANGELOG.md)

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

## Versions

**v1.0.0. It needs `my-second-brain` v5.0.0 or later.** The registry contract lives there, not here: `my-second-brain/scripts/registry/registry-schema.json` is the one source, and this repo carries a printed copy (`breakthrough-company-os/scripts/pipe/registry-schema.json`) that `dev/sync-registry-schema.py --msb <checkout> --check` holds equal. A registry made by an older or newer `my-second-brain` stops every Pipe with exit 4, and the line names which side to update.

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

## License

MIT. See [LICENSE](LICENSE). Built and maintained by [Breakthrough EDU](https://github.com/breakthrough-edu).
