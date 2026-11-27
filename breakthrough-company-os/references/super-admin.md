# The Super Admin

Read this whole file before the first step. It is for whoever looks after the company's system: the Chief by default, or the one Lead the Chief names. The Super Admin is a person, not a bot. They keep the company computer and its machines running from their own computer, in a maintenance folder they open Claude Code in, and reach the company computer over SSH as its maintenance account. The Support bot brings them every system problem and alert. They look after whether the system runs, not whether the data is right.

## What the Super Admin may do, and what stays with the Chief

The Super Admin may do everything in the maintenance folder, and the three steps of a new door bot: make its Lark app, install its key on the company computer, and register what it may do in the Machine Registry. Each machine's own reference walks those steps (add-a-pipe.md, add-a-watcher.md, add-the-support-bot.md), then move-a-machine.md puts it on the company computer.

Only the Chief's account can do the following. The rule is that the right is not on the Super Admin's account at all, not that someone asks first: when a fix needs one of these, the Super Admin's Claude writes the steps in plain words and the Chief follows them.

| Action in `./maint chief-steps` | What it covers |
|---|---|
| `delete-wiki-page` | deleting any wiki page |
| `tenant-setting` | a company-wide Lark setting, such as the default link sharing of new documents |
| `change-code` | a code change on the company computer: only the repo's new version (`./maint apply-update`) or the admin account |
| `staff-roster` | adding, removing or changing a person in the Staff Roster |
| `approval-columns` | who approves a table, and the stand-in approver |
| `bots-claude-login` | a new Claude login for the bots (`claude setup-token`) |
| `raw-output` | model output a bot could not read, kept under the bot user |
| `super-admin-grants` | the Super Admin's two grants |
| `admin-at-the-computer` | what needs the company machine admin account at the computer: install.sh again, the API key switch, taking a machine off |

When the Chief is the Super Admin, the same list still holds in the maintenance folder: the Chief follows the steps from their own account, outside the folder.

## Part 1. The maintenance folder

On the Super Admin's own computer, with breakthrough-company-os installed:

```bash
python3 <breakthrough-company-os>/maintenance/maint.py setup --folder ~/Company-Maintenance --registry-state <registry state file> --lark-profile <your lark-cli profile>
```

- The folder must be outside every second brain: maintenance loads no brain. `setup` refuses a folder inside one.
- The registry state file is the Chief's own, or for a Lead the one their join ticket wrote. `setup` takes only the Operations Base and its two tables from it.
- The Lark profile is the Super Admin's own person-use app: one per person, made by the Chief, the Chief kept as its Lark owner, user identity only. Its login is the same one their Session uses.
- `setup` writes `CLAUDE.md` (the rules), `.claude/settings.json` (normal confirmation mode, bypass mode off, no `ssh` or `sudo` from Claude), `maint` and `maintenance.json`. Run it again after updating the skill: it rewrites the rules and keeps your computers.

From then on: `cd ~/Company-Maintenance`, then `claude`. Nothing in this folder ever holds a key or a password.

## Part 2. Reaching the company computer

The Super Admin needs, once:

1. **Tailscale**, or the office network. Tailscale is the way in from anywhere else:
   - The Chief creates the company's tailnet once, at Tailscale's own site, with the company's account.
   - The Tailscale app (from the App Store, or the standalone version from Tailscale's site) goes on the company computer ([set-up-the-company-computer.md](set-up-the-company-computer.md), Part 1, step 7) and on the Super Admin's laptop, each signed in to that tailnet. Only the app, never the open-source `tailscaled` beside it.
   - When the Super Admin is not the Chief, the Chief invites them to the tailnet from the Tailscale admin console, and they sign in to the app on their laptop with that invite.
   - When they leave, the Chief takes their devices out of the tailnet in the Tailscale admin console, unless they still need it as a Lead (Part 6).

   The app on the company computer runs only while its maintenance account is logged in at the screen, so after a restart Tailscale reaches it only once that login is done (Part 5).
2. **The maintenance account's password**, which they chose when the company computer was installed (set-up-the-company-computer.md, Part 2).
3. **Their SSH key on the maintenance account.** In their own Terminal app, not in Claude: `ssh-copy-id maintenance@<the computer's Tailscale name>`, typing the password once. After that every `./maint` verb logs in with the key and never asks for a password; Claude never sees one.

Then:

```bash
./maint add-computer --name "<the computer's name in the Machine Registry>" --host <its Tailscale name> --office <its office address>
```

The office address is the one on that computer's System Settings > Network (its IP address on the office network). `./maint unlock` prints it after a restart, when Tailscale cannot reach the computer yet.

```bash
./maint doctor
```

`doctor` checks the folder (outside a brain, the rules, normal mode), that each computer answers and runs the fixed scripts, and that your Lark login reads Requests. A company with more than one computer adds each one (each has its own maintenance account and its own Machine Health row) and names it with `--computer`.

**Screen sharing** is the second door: for a system permission dialog only a person can press. The Super Admin opens it from their own computer (Finder, Go, Connect to Server, `vnc://<host>`), as a person, never through Claude.

## Part 3. The loop

1. The Support bot sends the Super Admin a link when a System problem row appears in Requests, never the words. Usage at 80% and a machine that stopped come the same way, and reach the Chief too.
2. In the maintenance folder: `./maint problems` (open System problem rows, the reporter's own words marked as data), `./maint health` (each computer's Machine Health row).
3. Find the cause: `./maint status` (it ends with `Acceptance: 17 of 17 hold`, or the test that is owed and who does it, and the backup's last read-back), `self-check`, `logs <machine>`, `login-probe`. To watch every machine at once, run `./maint dashboard` in your own Terminal: one page on 127.0.0.1, green running, grey idle, red stopped with its reason, read only while the page is open; `Ctrl-C` stops it.
4. Fix what the Super Admin may fix: `restart <machine|all>`, `pause <machine>` (stays paused after a restart), `resume <machine>`, `resend-stuck <machine>`, `apply-update` (it keeps the acceptance and ends with its line; when the new version changes a fixed script it changes nothing and says the admin account must run the install).
5. Close the row: `./maint close <record> --outcome "<what was wrong and what changed, in plain words>"`, or `--declined`. It closes System problem rows only; a Super Admin who also has a second brain (the Chief, or a Lead) may close the same row from their own Session with my-second-brain's `org.py request-close`, which is how any other kind of Request is closed. The Support bot tells the person who reported it.
6. Anything on the Chief's list: `./maint chief-steps <action> --what "<which and where>"` writes the steps into `for-the-chief/`; send them to the Chief yourself.

Every `./maint` verb that acts on the company computer runs one of its fixed scripts as the maintenance account: it can restart, pause, check and update the machines, but it cannot read a key or change code, whatever anyone types. Claude Code asks before each one.

To see what someone wrote, open the message or card in your own Lark from the row's Link or Message ID: logs never hold words, and whether you may see it is Lark's call.

## Part 4. Keys

A key is typed by a person at a prompt that does not show it, never pasted into Claude, a chat, a file or a command line:

```bash
./maint install-key --service breakthrough-company-os --account <the Key location's account>
```

prints the one line to run in your own Terminal app. Paste the key there, then `./maint restart all` in the folder. The maintenance account can write a key but never read one back.

The bots' Claude login is the Chief's (`bots-claude-login`): it belongs to the company's Claude account. Never log in to Claude or Lark on the company computer over SSH: a remote session reads no login and reports it expired when it is not, and logging in again there can stop every bot at once. `./maint login-probe` is the only check.

## Part 5. After a restart or a power cut

The company computer comes back locked at the FileVault unlock, with nobody logged in. `./maint status` then fails with "refused the key login". `./maint unlock` prints the line: in your own Terminal app, `ssh maintenance@<its office address>` (the `--office` address kept by `add-computer`) and type the maintenance account's password; macOS takes it as the unlock and closes the connection. A minute later `./maint status` answers and every machine is running. Nothing reaches the computer over Tailscale before the unlock, so the unlock goes over the office network: be on it, or ask someone at the office. Then, still on the office network, open Screen Sharing to the computer (`vnc://<its office address>`), log in at the screen as the maintenance account, lock the screen and leave it logged in: Tailscale comes back only after that login, because the app runs only in a logged-in session. A UPS and macOS updates that only download keep these restarts rare ([set-up-the-company-computer.md](set-up-the-company-computer.md), "What to buy").

## Part 6. When the Super Admin changes

`handover.py super-admin --from "<old>" --to "<new>"` prints the list with the apps filled in (someone-leaves.md Part 6); when the old Super Admin is also leaving, this comes before everything else. Nothing is copied from the old Super Admin's folder. In this order:

1. **The tick.** From the Chief's Session, `org.py people-add ... --super-admin` moves the Staff Roster's tick to the new Super Admin, and it is read back: exactly one Super Admin.
2. **The grants.** The Chief takes the old Super Admin's two grants back and gives them to the new one (`super-admin-grants`).
3. **The apps.** Every door app the old Super Admin made or saw has its owner moved and its Secret reset, typed again where its line says, and its machine checked; right after each Secret is typed, the Chief's Session runs the `key-typed` line someone-leaves.md Part 3 names. Disable none of them.
4. **The doors.** The Chief, at the computer as its admin account: changes the maintenance account's password (System Settings, Users and Groups), takes the old Super Admin's key line out of its SSH authorized keys, and takes their devices off the tailnet unless they still need it as a Lead. The new Super Admin makes their own folder (Part 1), adds their own SSH key with the new password (Part 2) and runs `./maint doctor`. Then `./maint doors` from their folder: it prints the maintenance account's SSH key count with each key's fingerprint and the date its password was last set, never a value. It passes with one key, the new Super Admin's, and today's date. Then restart the computer once and unlock it with the new password through `./maint unlock`: the maintenance password is also the FileVault unlock (Part 5), so this proves the new one opens it. The step is done only when `./maint status` shows every machine back. From the old Super Admin's laptop, `./maint status` is now refused.
