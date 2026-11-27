# handover: someone leaves, or the Super Admin changes

The session flow that uses it is `references/someone-leaves.md`; the successor's half (re-home) is `my-second-brain`'s `references/re-home.md`.

`handover.py` reads the registry as the Chief's own lark-cli login (`--profile <their profile> --registry-state <their registry state file>`, so a staff member's leaving needs no Auditor) or, with neither given, as the **Auditor's own app** where the Auditor runs (`--auditor-home` when its home is not the default). `export` reads the leaver's wiki subtree, which only the Auditor's app holds, so it always runs where the Auditor runs, on the company computer as the bot user. It never writes to Lark. The one thing it deletes is the leaving person's stored logins on the computer it runs on, and it does that only through each machine's own remover (`watcher.py remove --person`, `gate_bot.py logins --remove`), naming each one.

| Verb | What it does | Writes |
|---|---|---|
| `leave --name "<Name>"` | The Staff Roster row first, the Brain Registry row when they have one, and the kind (staff, Lead, Super Admin). Then the leaving day in order for that kind: the Chief's Lark steps and the Duties to hand on, the export (Lead), the logins, every key to reset and why, the console steps (transfer the app owner, reset the Secret, then disable), deactivating the account by hand | nothing |
| `verify --name "<Name>"` | The same read after the parts are done: a MISSING line for each thing still open, exit 1; VERIFIED, exit 0; the BY HAND lines no read can prove | nothing |
| `export --brain "<Brain>"` | The subtree twice (`--local` and `--offsite`, or the backup's own two with `--backup-config`), each page's DocxXML and fingerprint, a manifest, both copies read back | two new dated folders |
| `logins --name "<Name>"` | Every person's stored Lark login on this computer, theirs marked (by name, `--union-id`, `--open-id` or `--slug`); `--delete` removes theirs | their login folders, through each machine's verb |
| `super-admin --from "<Name>" --to "<Name>"` | The Super Admin change in order: the tick, the two grants, every gate app's owner and Secret, the company computer's doors (`./maint doors`, one restart, `./maint unlock`) | nothing |

## Which keys `leave` lists

From the Machine Registry (rows not removed) and, for a Lead, the Brain Registry:

- **MUST**, each with its reason: a row whose `Key account` names them; a row whose `Built by` or `Secret seen by` names them; their own `Remote Port` (reset, then disable); a Lead's Brain Registry `Person app` (reset, then disable); and, when they hold the Super Admin tick, every gate app and the company computer's own apps (with `--kit`).
- **IF SEEN**, for a Lead or the Super Admin only: a gate app (Pipe, Watcher, Gate bot, Support bot, Auditor) whose `Built by` and `Secret seen by` are both empty, so nobody can say: reset it when they ever saw its Secret (typed it, or held developer or administrator on the app; operations cannot see it, tested).
- **Nothing** else. Being a Confirmer is a Duty, not a reason: their login is deleted on the computer that holds it and another Confirmer is named. Staff never saw a Secret, so a staff member with none of the reasons above resets nothing.

Duties are listed apart, for the Chief to hand on: Confirmer and Backup confirmer in the Machine Registry; Approver, Backup approver and Data Owner in the Table Registry. A missing column reads as empty.

The new Secret goes where the row's `Key location` says: on the company computer through `bcos-fixed install-key` (the machine named by `--company-computer` or the kit), anywhere else into that Mac's login Keychain.

## The export

Read with the Auditor's own walk (`auditor/daemon/wiki.mjs`), root first. One folder per run, `<folder>/leavers/<brain>-<YYYY-MM-DD-HHMMSS>/`, never overwritten:

- `pages/<node token>.xml`: each page as Lark returned it.
- `manifest.json` (`export_version` 1): `brain`, `person`, `status`, `left_on`, `subtree_root`, `root_url`, `space`, `exported_at`, `exported_as`, `complete`, `unread`, `copies`, and `nodes`, root first. Each node: `token`, `parent`, `depth`, `title`, `kind`, `url`, `owner`, `obj_type`, `sharing`, `fingerprint`, `published`, `author`, `reviewed`, `text_hash`, `file`, `sha256`, and `read_error` when it could not be read.
- `kind` is `root`, `folder` (a node with nodes under it and no wiki-sync footer), `page` (wiki-sync's footer and fingerprint), `archived` (titled `Archived · `), `other` (a page wiki-sync did not write) or `unread`. The successor's re-home raises one Requests row per `page`, `other` and `unread` node.

Exit 1 with `INCOMPLETE` when a page or a listing could not be read: both copies are kept and say which. Exit 3 when the root itself cannot be read (share it with the Auditor: wiki-sync `share-app --on root`).

## Tests

`python3 dev/handover-accept.py --msb <my-second-brain checkout>`: offline, the Auditor's fake lark-cli and fake Keychain, page XML from wiki-sync's own converter.
