# Changelog

Newest first.

## v1.0.0 · 2026-11-27

The first public release. Pairs with my-second-brain v5.0.0 or later.

### What it is

my-second-brain is the Chief's own brain: their vault, their wiki, the company's registry and Data Hub in Lark. Breakthrough Company OS is the company layer beside it: the programs that keep working when nobody is at a keyboard, each under its own Lark app, each allowed exactly what the registry says and nothing more. It installs two skills, `breakthrough-company-os` and `breakthrough-someone-leaves`.

People are named by what they do in the company: the **Chief** (whoever owns the company's system), a **Lead** (who runs a part of it and has their own brain), and **Staff**. A person's **Duty** on a table or a machine (Approver, Backup approver, Data Owner, Confirmer, Backup confirmer) is written in the registry, and Staff never hold the Duty of approving or owning data.

### What it installs

- **The company computer kit.** One desktop Mac that never sleeps, set up once by the Chief. Every machine on it runs as a hidden bot user with nobody logged in, comes back on its own after a restart or a power cut, and keeps its keys in the bot user's own key file. A maintenance account lets the Super Admin look after it over SSH, through the Tailscale app, without ever reading a key.
- **The Gate bot.** One Lark bot per purpose, in one internal group. It answers from the wiki folders shared to it, and adds, looks up, changes and shows records as the person talking to it, under that person's own login. Every write is a card that person presses. A change their role does not allow goes to the table's Approver as a request, reminded, sent on to the Backup approver, and closed if nobody answers in 7 days.
- **The Support bot.** Staff report a problem in a private chat. The Super Admin hears of every system problem and usage alert, the person who asked hears when it is closed, and each page author hears once a day how many change requests wait on their pages. It has no model.
- **The Auditor.** A daily job that reads the registry, the Data Hub and every brain's wiki, and writes what is wrong (a page past its review date, a table missing from the Data Hub, someone who should not be in a space) into Requests, with a link and never a word of the page.
- **The Watcher.** It drafts records from a WhatsApp group, its own bot chat or a Lark Form, and writes each one into the Data Hub only when its Confirmer presses a Lark card, under the presser's own login. A record that touches money is read twice and has its own press. When the person who pressed is not the one who approves money, the approver gets a card: they are reminded at the table's Overdue hours, the same card goes to the Backup approver at twice that (the first press wins), and after 7 days it expires unwritten and the person who pressed is told. Nothing is ever written by waiting.
- **The Pipe.** It copies records from other software (an export file the software saves into a folder, or a table in another Lark Base) into one Mirror table of the Data Hub, one way, under its own app, and never deletes a row.
- **The Remote Port.** The Chief's own Claude Code Session, reached from their Lark private chat when they are away from the desk. A message to anyone, a delete, a sharing change, a publish, named money commands, reaching an address or host outside, and running something outside the gate wait for the Chief's press on a card, and the program runs exactly the command shown. It lives on a desktop Mac that stays on.
- **The backup.** It comes with the first machine on the company computer: a daily copy of the Data Hub's Source tables to a folder on that computer and to one off it.
- **The heartbeat.** It writes the state of every machine on the company computer into Machine Health in the Operations Base. A Lark automation the Chief builds there raises the alarm when the beat stops, so a computer that goes dark is noticed even though it cannot report itself.
- **The maintenance folder.** The Super Admin's own folder, opened in Claude Code on their own computer: `./maint` checks, restarts, unlocks and updates the company computer through its fixed scripts. The steps only the Chief may take are printed for the Chief, never done for them.
- **Someone leaves.** `handover.py` reads the registry live and prints the leaving person's whole list: what to take back in Lark first, which logins to delete, which keys to reset and why. The `breakthrough-someone-leaves` skill walks the Chief through it part by part, with a check after each. Nothing they made is deleted.

Every machine runs Claude on the computer's own subscription login. An optional API key switch, off by default, moves a computer to the company's own Claude API key.

### What you must do to install

1. Install my-second-brain v5.0.0 or later and set up the Chief's brain first: the registry, its schema and the Chief's own steps live there.
2. Install both skills of this repo: `npx skills add -g breakthrough-edu/breakthrough-company-os`, and take both when it asks.
3. Set up the company computer with [references/set-up-the-company-computer.md](breakthrough-company-os/references/set-up-the-company-computer.md), then add each machine with its own reference in `breakthrough-company-os/references/`. In Claude Code, saying "add a Watcher" or "加一个 Gate bot" starts in my-second-brain, which does the Chief's half and hands over here.

### Registry schema: 1
