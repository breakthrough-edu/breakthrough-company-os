# Someone leaves (and the Super Admin change)

Read this whole file before the first step. It is the company side of a person leaving: freezing what they wrote, cutting what they could still reach, and every key they could have seen. The successor's side, taking the pages over one by one, is `my-second-brain`'s `references/re-home.md`; it starts where this file ends. The `breakthrough-someone-leaves` skill walks the Chief through this file part by part.

The rules it follows:

- **Lark is the fence, not the registry.** Their edit right on their subtree root is taken back in Lark first, the day it is known. A registry mark stops nothing their own computer pushes.
- **Nothing is deleted.** Not a wiki page, not a Base row, not a Requests row, not their Brain Registry or Staff Roster row (both say Left and stay). The only thing deleted is their stored Lark logins on a computer, and the script names each one.
- **Keys do not follow people, and no Secret is reset without a printed reason.** A Secret is reset when the Machine Registry ties them to it: the key hangs on their account, `Built by` or `Secret seen by` names them, or they held the Super Admin tick. Their own Lark app is reset, then disabled. Staff never saw a Secret, so none is reset for them. A Confirmer's login lives on the computer that runs the Watcher: it is deleted there and another Confirmer is named; the Watcher's Secret is reset only when `Secret seen by` names them. A login made with an old Secret works until it expires, about two hours, and does not renew (tested).
- **Only the Chief** transfers an app's owner, resets a Secret, disables an app and deactivates an account. The scripts print those steps; they never do them.

`<h>` below is this skill's `scripts/handover/handover.py`; `<org>` and `<registry>` are `my-second-brain`'s `scripts/registry/org.py` and `scripts/registry/registry.py`. `<h>` reads the registry as the Chief's own lark-cli login (`--profile <their profile> --registry-state <their registry state file>`, on the Chief's Mac) or, with neither given, as the Auditor's app where the Auditor is installed (`--auditor-home` when that is not the default home). Only `export` needs the Auditor: it is the only app that can read a subtree, and after today it watches the frozen one.

## Three kinds of leaver

`leave --name` reads the Staff Roster row first and prints the kind:

- **Staff**: a Staff Roster row and no Brain Registry row. No subtree, no export, no Person app, no hand-over. A staff member who only used a Gate bot or confirmed for a Watcher resets no Secret.
- **Lead**: a Brain Registry row. Everything staff get, plus the subtree, the export, their Person app and the hand-over.
- **Super Admin**: the Staff Roster's Super Admin tick. Part 6 comes first; then the rest as for their other kind.

## Before the first step

1. The company is in organization mode, and the leaver has a Staff Roster row (a Lead also a Brain Registry row).
2. The registry can be read: the Chief's own login, or the Auditor installed with its `check` passing.
3. **Lead only:** the Auditor is installed and its `check` passes, and the leaver's subtree root is shared with it (wiki-sync `share-app --on root`, done when the brain joined). You know the backup's two folders (its `backup-config.json`), or two other folders: one on this computer, one off it, already there.
4. **Super Admin only:** do Part 6 first. `people-remove` refuses the Super Admin.

## Part 1. The Chief, the day it is known

```bash
python3 <h> leave --name "<Name>" --company-computer "<the company computer's name>"
```

It prints the whole day in order and changes nothing: section A (this part), the export and logins lines (B), every key to reset with the reason (C), the console steps (D), the deactivation of their Lark account (E) and, for a Lead, the hand-over (F). Read it with the Chief. `--kit <the kit folder>` adds the company computer's own apps when the leaver held the Super Admin tick. `--json` gives the same as data. Section A, for their kind:

1. **Lead only, in Lark, by hand:** open the leaver's subtree root, Share, their name, remove. Read it back: their name is no longer on the root's list.
2. **Lead only, the Chief's Session:** `python3 <org> mark-left --state <state> --brain "<Brain>" --edit-taken-back`. Their row says Left, the Chief is the caretaker, and a successor is due 30 days on (`--caretaker`, `--due` to change them; `<org> caretaker` later). The subtree stays frozen in place.
3. **In Lark, by hand:** take them out of the management group and out of every group a Gate bot lives in.
4. **The Chief's Session:** `python3 <org> people-remove --state <state> --name "<Name>"`. On Pro, take them out of the Data Hub's role (Advanced permissions).
5. **Their Duties:** each Confirmer or Backup confirmer Duty in the Machine Registry, and each Approver, Backup approver or Data Owner Duty in the Table Registry, goes to someone the Chief names. For a Watcher the new Confirmer is added again with it (`add-a-watcher.md`), then the leaver's login is deleted in Part 2.
6. **Their knowledge topics**, if the knowledge map names them: move each to someone else (`my-second-brain`'s `breakthrough-knowledge-map` skill).

## Part 2. The logins, and a Lead's export, the same day

```bash
python3 <h> export --brain "<Brain>" --backup-config <the backup's backup-config.json>
```

**Lead only**, where the Auditor runs. The subtree, read as the Auditor app, written twice: under the local folder and under the off-machine folder, `leavers/<brain>-<date and time>/`, each page's text and fingerprint in `manifest.json`, both copies read back. It never overwrites; run it again and it writes a new folder. `INCOMPLETE` (exit 1) names the pages it could not read: fix what `auditor.py check` says, then run it again. The successor's re-home works from this manifest, so tell the Chief where it is.

```bash
python3 <h> logins --name "<Name>"
```

It lists every person's stored Lark login on this computer (each Watcher's and each Gate bot's), theirs marked. A Gate bot keeps each person's name and Union ID with their login; one made before it did shows no name: add `--union-id on_...` (the Staff Roster's), `--open-id ou_...` (the id that bot knows them by) or `--slug <id from the list>`. When the list is right, run the same line again with `--delete` added: each of theirs is removed by its own machine's verb and named. A Gate bot lets one login go while it runs. A Watcher refuses while they still confirm for it: hand the Duty on first (Part 1, step 5), then run it again. Do this on every computer that holds a Watcher or a Gate bot, the Chief's Mac included.

## Part 3. The keys (the Chief, the developer console)

Section C lists only keys with a reason; for staff with none it says no Secret is reset, and Part 3 is only step 3 below. Section D is the order; do it top to bottom:

1. **Transfer the app owner** of each app listed under step 1 that shows the leaver as owner: the app, Members management, Transfer ownership, to the Chief. They stop seeing the app at once, but a Secret they copied still works until the next step.
2. **Reset the App Secret** of every MUST app (and every IF SEEN app they did see: IF SEEN means the app's `Built by` and `Secret seen by` are both empty, so ask): Credentials and basic info, Reset. The old Secret is refused at once. Type the new one where the line says (on the company computer `bcos-fixed install-key`, on a Mac its login Keychain), then run that machine's `check`. Right after typing it, from the Chief's Session: `python3 "<my-second-brain>/scripts/registry/registry.py" --profile <p> key-typed --state <registry state> --machine "<Name>" --person <ou_…|me>`, naming whoever typed it; it adds them to `Secret seen by` and reads the row back.
3. **Disable** only their own apps (their Person app, their Remote Port's app), never a gate app. Then Admin Console, App management: read which apps it shows them as the creator of, and disable those too. The registry does not record a person's own custom apps.
4. **Source systems:** a Pipe whose source key hangs on their account gets a new key in that system, typed the same way.

Remove them from every app's collaborators, or lower them to operations (operations cannot see a Secret).

## Part 4. Deactivating their Lark account

Write down what each step shows, with the time: what Lark does to a login already issued, to their own app and to Requests rows assigned to them is read from what it shows here. Section E of `leave` prints the steps with their names filled in:

1. Before: the time; as the Chief, open one of their old pages (it opens).
2. Admin Console, Organization, Members and departments, find them, Deactivate (or Resign). When Lark offers to transfer their documents, choose the Chief (their pages are the Chief's already, so expect nothing to move).
3. Right after: one lark-cli call with their old login, if their computer is at hand. Write down whether Lark refuses it now or only after the token expires.
4. As the Chief: their old pages still open; for a Lead, the root lists no edit for them; their Requests rows stay (a Lead's successor gets them through re-home; for staff the Chief reassigns them).
5. **Lead only:** their Person app: one call with its old Secret is refused (20002).

## Part 5. The hand-over (Lead only)

The caretaker (the Chief unless changed) holds their pages, gates and tables until a successor is named, by the Successor due date. The Auditor raises a Request that day if nobody is named, and reports any page that changes in the frozen subtree. When the Chief names a successor, both Sessions follow `my-second-brain`'s `references/re-home.md`, one page at a time, from the export's `manifest.json`.

## Part 6. A Super Admin change (first, when the leaver holds the tick, or on its own)

```bash
python3 <h> super-admin --from "<the Super Admin now>" --to "<the Chief or a Lead>" --kit <the kit folder>
```

It prints, in order and changing nothing: the tick (`<org> people-add ... --super-admin`, from the Chief's Session: exactly one Super Admin, the tick moves and is read back); the Super Admin's two grants (the custom administrator role, edit on the registry Base); every gate app the old Super Admin built or saw, each to have its owner transferred and its Secret reset and typed again (disable none; the `key-typed` line of Part 3 after each); the company computer's doors. `super-admin.md` Part 6 says the doors step in full: it is done only when `./maint doors` passes and every machine is back after one restart. About two hours later, check each machine's status. If they are also leaving, go on with Part 1.

## Part 7. The check

```bash
python3 <h> verify --name "<Name>"
```

The same read as `leave`, after the parts are done; it changes nothing. Exit 1 prints a MISSING line for each thing still open: the Staff Roster not Left, the tick still theirs, a Lead's Brain Registry row not Left with a caretaker and a successor date, a live Duty that still names them, their Remote Port still a live row, a stored login of theirs on this computer (found by name, or by the Union ID a Gate bot keeps), and, for a Lead, no complete export in both copies (`--backup-config`). Exit 0 says VERIFIED. It also prints the BY HAND lines no read can prove: each reset machine's check passes and its old Secret is refused, their Person app answers not enabled, they are out of every Gate bot group, the Chief still opens their pages, and two hours on every machine's status is clean. Run it on every computer that holds a Watcher or a Gate bot.
