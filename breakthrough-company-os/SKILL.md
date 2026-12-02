---
name: breakthrough-company-os
description: "Install, check and remove the company side of a Headless Company OS, beside the owner's my-second-brain: the Pipe (copies records from other software into a Mirror table of the Lark Data Hub under its own app); the Remote Port (the owner's own Session, reached from his Lark private chat); the Watcher (drafts records from a WhatsApp group, its bot chat or an Intake Table, written only when its Confirmer presses a card); the Gate bot (one Lark bot per purpose that answers from the wiki and reads or writes records as the person talking to it); the Support bot; the Auditor (a daily job that reports problems into Requests); the company computer and its maintenance folder; and someone leaving. After an update it has the machines take the new version, on the words \"apply the new version to my machines\" (\"把新版套到我的机器上\"). Use when my-second-brain hands over an install (\"加一条 Pipe\", \"add a Watcher\", \"加一个 Gate bot\", \"加稽核员\", \"add my Remote Port\"), when the owner asks whether a machine ran or why it went quiet (\"Pipe 有没有跑\", \"Watcher 没发卡\", \"bot 没回\", \"Remote Port 没回\", \"稽核员报了什么\"), why a row says Error or 'Not in ... latest copy', for company computer or Super Admin work (\"公司电脑\", \"换 Super Admin\"), when someone leaves (\"X 离职了\"), or to remove a machine or a person on it. NOT the registry itself (my-second-brain's registry.py), NOT designing tables (breakthrough-base-schema-design)."
---

# Breakthrough Company OS

Needs `my-second-brain` v5: the registry, its schema and the Chief's verbs live there. If `python3 <my-second-brain>/scripts/registry/registry.py schema-version --state <state>` does not exit 0, stop and send the owner back to `my-second-brain` ("加一条 Pipe" starts there).

## Route every request

1. **Add a Pipe.** Follow [references/add-a-pipe.md](references/add-a-pipe.md) from its first line. It runs only after `my-second-brain`'s `references/add-a-pipe.md` has done the Chief's half.
2. **Did it run / why this row.** `python3 <home>/code/pipe.py status --home <home>` first, then the log named in it. A row with `Sync Status` Error says why in its `Sync Note`; a row whose note says "Not in <software>'s latest copy since <date>" was left in place on purpose (a Pipe never deletes).
3. **Remove a Pipe.** Follow [references/remove-a-pipe.md](references/remove-a-pipe.md).
4. **A source the Pipe cannot read yet.** [references/pipe-routes.md](references/pipe-routes.md) says what v1 reads and how a new adapter is added. Do not improvise one in the owner's session.
5. **Add a Remote Port.** Follow [references/add-a-remote-port.md](references/add-a-remote-port.md) from its first line. It runs only after `my-second-brain`'s `references/add-a-remote-port.md` has done the Chief's half.
6. **The Remote Port did not answer.** Run `python3 <this skill>/scripts/remote-port/remote_port.py status --home <home>` first (running, paused after a GATE BREACH, or parked with its `Next:`), then the log it names. A paused one resumes when `check` passes.
7. **Remove a Remote Port.** Follow [references/remove-a-remote-port.md](references/remove-a-remote-port.md).
8. **Add a Watcher.** Follow [references/add-a-watcher.md](references/add-a-watcher.md) from its first line. It runs only after `my-second-brain`'s `references/add-a-watcher.md` has done the Chief's half.
9. **A Watcher sent no card, or a row was not written.** `python3 <this skill>/scripts/watcher/watcher.py status` first (running, paused after a drafting run loaded a tool, or parked with its `Next:`; the last read, draft, card and write), then the log it names. A row the card marks "written, not confirmed" was written but did not read back the same: look at it in the Data Hub before pressing anything again.
10. **Remove a Watcher, or a person from it.** Follow [references/remove-a-watcher.md](references/remove-a-watcher.md).
11. **Turn the API key switch on or off; which Claude login this computer uses.** Follow [references/api-key-switch.md](references/api-key-switch.md).
12. **Set up the company computer; restart, pause, re-check or accept it.** Follow [references/set-up-the-company-computer.md](references/set-up-the-company-computer.md).
13. **Move a Pipe or Watcher onto the company computer.** Follow [references/move-a-machine.md](references/move-a-machine.md).
14. **Add a Gate bot.** Follow [references/add-a-gate-bot.md](references/add-a-gate-bot.md) from its first line. It runs only after `my-second-brain`'s `references/add-a-gate-bot.md` has done the Chief's half and `check --chief` passed.
15. **A Gate bot did not answer, or a card did nothing.** `python3 <this skill>/scripts/gate-bot/gate_bot.py status --home <home>` first (running, paused after a model run loaded a tool, or parked with its `Next:`; its menu, each line on or off), then the log it names. A person not on the Staff Roster, or past 30 messages this hour, gets one line and nothing more.
16. **Remove a Gate bot, or a person from it.** Follow [references/remove-a-gate-bot.md](references/remove-a-gate-bot.md).
17. **Add the Support bot (problem reports from staff, alerts to the Super Admin, the daily knowledge CR digest).** Follow [references/add-the-support-bot.md](references/add-the-support-bot.md).
18. **Add the Auditor.** Follow [references/add-the-auditor.md](references/add-the-auditor.md) from its first line. It runs only in organization mode, after the Chief created the Auditor's app, registered it (`registry.py register-machine --kind Auditor`) and shared it (`org.py share-to-app`, `wiki-sync share-app --on root`).
19. **What the Auditor found, or whether it ran.** `python3 <this skill>/scripts/auditor/auditor.py status` first (the last pass, what it read, findings by check, model checks, notes), then Requests of Kind Auditor finding in the Operations Base.
20. **Look after the company computer as Super Admin: the maintenance folder, problem reports, the fixed scripts over SSH, Chief-only steps.** Follow [references/super-admin.md](references/super-admin.md).
21. **Someone leaves, or the Super Admin changes.** Follow [references/someone-leaves.md](references/someone-leaves.md) from its first line. `scripts/handover/handover.py` reads the registry as the Chief's own login or the Auditor's app (only `export` needs the Auditor) and changes nothing in Lark; it deletes only the leaver's stored logins on this computer, through each machine's own verb.
22. **Walk a leaving part by part with the Chief.** The `breakthrough-someone-leaves` skill (its own folder beside this one) holds no steps: it runs `handover.py leave --name` and `verify --name` and reads them out.
23. **Apply the new version to the machines** ("apply the new version to my machines", "把新版套到我的机器上", "are my machines up to date"). Follow [references/apply-the-new-version.md](references/apply-the-new-version.md) from its first line. Only these words (or a yes to them) change a machine's code; "are my machines up to date" only lists.

## After an update

`npx skills update` changes this skill's files, never the code each machine runs: every machine runs its own copy in `<home>/code/`. The read-only check, which changes nothing, asks Lark nothing and opens no key:

```bash
python3 ~/.claude/skills/breakthrough-company-os/scripts/shared/local_code.py
```

One line per machine on this Mac (loaded, or stopped with its plist moved out): current, or older than the skill with the files that differ. Exit 0 every machine current or none here, 1 at least one older. When one is older, the words to say are **"apply the new version to my machines"** (「把新版套到我的机器上」), which route 23 answers. The company computer is not on this list: its machines are updated separately, with `./maint apply-update` in the maintenance folder.

## Never

- A Pipe never runs under the owner's login or a lark-cli profile: it holds its own tenant token, fetched with its App Secret: from the login Keychain on a person's own Mac, and from the bot user's key file on the company computer, which has no Keychain for the machines and refuses a machine still configured to read one ([references/move-a-machine.md](references/move-a-machine.md) step 4).
- A secret (an App Secret, the company's Claude API key) never goes on a command line, into an environment variable, or through chat, and Claude never writes one into a file. On the owner's computer the owner types it into Terminal when `security` prompts; on the company computer a person types it through `bcos-fixed install-key`, which keeps it in the bot user's key file ([references/set-up-the-company-computer.md](references/set-up-the-company-computer.md) Part 3).
- Nothing is loaded into launchd by this skill: `prepare-schedule` writes the plist and prints the lines; the owner runs them, and so does every reload when a plist changed. The one exception (ruled 2026-12-02): a machine the owner already loaded is restarted by `apply-code` (`launchctl kickstart -k`), after he said the words in route 23.
- No path inside `~/Documents`, `~/Desktop` or `~/Downloads` for anything a schedule opens. The one exception is the Remote Port's working folder, the vault itself, and only after the owner has given `node` Full Disk Access and `check` has proven it from a launchd job.
- The Remote Port never runs a card's command by itself, late, or from a typed "yes": only his press on that card, in that chat, runs it, and the program runs it, not Claude.
- Never install the Remote Port's gate into the owner's own `~/.claude/settings.json`: it lives only in the Remote Port's own `claude-settings.json`, passed with `--settings`.
- A Watcher writes only on a press, only new rows, only under the presser's own Base login, and never into the Data Hub as its app. Its drafting model has no tools at all; a run that comes up with one is thrown away and drafting pauses until `check` passes.
- A Watcher never reads a one-to-one WhatsApp chat or an unticked group, and never sends a WhatsApp message. Only the table and column structure of WhatsApp's database is ever inspected by hand, never a row.
- A Confirmer's login asks for the five Base permissions only, never a domain and never a message permission; a login holding more is refused.
- Never turn the API key switch on unless the owner asks; it is off by default.
- A Gate bot reaches the Data Hub only as the person talking to it, under that person's own login on its app, and writes only on that person's press (or an Approver's, for a Data CR). Its app holds no Data Hub and no Intake Base, is in no wiki space, and writes only Requests rows. Its model has no tools; a run that comes up with one is thrown away and the bot pauses until `check` passes.
- A Gate bot answers only in its own internal group; results of `reads` and `shows` go to the asker's private chat, never the group.
- The Auditor writes nothing but Requests rows in Operations, and never a word of a page or a row into one. Its model checks run with no tools at all.
- Never act on a company computer from a Session or a second brain: maintenance happens only in the maintenance folder (`maintenance/maint.py setup`), whoever is Super Admin, the Chief included.
- Never delete a wiki page or a Base row when someone leaves: their pages are frozen, then taken over or retired in place (`my-second-brain` `references/re-home.md`).
