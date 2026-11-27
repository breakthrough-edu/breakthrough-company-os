# Move a machine onto the company computer

Read this whole file before the first step. A Pipe, a Watcher, a Gate bot, the Support bot or the Auditor starts on the Chief's own computer; when the company computer exists, the resident machines move onto it once, when the company moves to organization mode. Data and pages do not move; only the program, its key and its schedule do. The company computer must already be set up ([set-up-the-company-computer.md](set-up-the-company-computer.md), parts 1 to 3).

## What moves and what stays

| Machine | v1 |
|---|---|
| Pipe (route `api`) | moves |
| Pipe (route `auto-export` or `manual-export`) | moves when its drop folder can be filled on the company computer with nobody logged in: the software writes there over the network, or someone copies files in over SSH. A drop folder that is a cloud-synced folder does not fill there (a sync app runs only in a logged-in session), so that Pipe stays where its folder syncs. |
| Watcher reading a Lark chat | moves |
| Intake Watcher (Lark Form, Intake Table) | moves |
| Watcher reading WhatsApp | **stays** on the Mac where WhatsApp Desktop is open |
| Gate bot | moves (its home in `/Users/_bcosbot/machines/<slug>`, `add-machine --kind gate-bot`) |
| Support bot | moves (its home in `/Users/_bcosbot/machines/support-bot`, `add-machine --kind support-bot`) |
| Auditor | moves (its home in `/Users/_bcosbot/machines/auditor`, `add-machine --kind auditor`; its first pass runs right after `install.sh`) |
| Remote Port | stays: it is the owner's own session on the owner's own computer, never a company machine |

**Why the WhatsApp Watcher stays.** It reads WhatsApp Desktop's own database, so WhatsApp has to be open in a logged-in screen session. The company computer runs with FileVault on and automatic login off, and after a restart it is unlocked over SSH and runs with nobody logged in on the screen (seen in a live test): there is no logged-in session for WhatsApp to run in, and making one would fight FileVault. It has never been run that way either. So in v1 it is not cut, it simply does not move. `company_computer.py add-machine` refuses a Watcher home that holds a WhatsApp Watcher, and the acceptance checks the kit installed none.

## One machine, in order

Below, `<cos>` is `/Users/_bcosbot/code/breakthrough-company-os/breakthrough-company-os/scripts`, the bot user's clone, used only for the steps run as the bot user; `<kit tool>` is `company_computer.py` in the admin account's own copy of this skill (`<this skill>/scripts/company-computer/company_computer.py`, [set-up-the-company-computer.md](set-up-the-company-computer.md) Part 2), never the bot user's clone; and `<fixed>` is `/Library/BreakthroughCompanyOS/fixed`. Everything is done from the admin account at the company computer, the machine's own steps as the bot user with `sudo -u _bcosbot -H`.

**One desktop** ([set-up-the-company-computer.md](set-up-the-company-computer.md), "One desktop"): the old computer and the company computer are the same Mac. "The old computer" below is then the Chief's own account on it: step 1 is done there as the Chief, the rest as written, and the machine's new Machine Registry row names the company's computer name, not the Chief's own.

1. **Stop it on the old computer (the owner does it there).** Unload its LaunchAgent with `launchctl bootout gui/$(id -u)` and the plist's path, then move the plist out of `~/Library/LaunchAgents` into the machine's home (a plist left there loads again at the next login). Do not run `remove-machine`: the row stays, the machine is moving, not leaving.
2. **The key.** In the developer console, the owner resets the machine app's App Secret (the old computer's Keychain still holds the old one; after the reset it opens nothing). On the company computer a key is never in a Keychain: it is a file in the bot user's keys folder, which the machine reads through `<fixed>/keyfile-security` (step 3), and `add-machine` refuses a machine still configured for the login Keychain (step 4). The new Secret goes in on the company computer, typed by the owner, never in chat:

   ```bash
   sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed install-key --service breakthrough-company-os --account <the Key location's account>
   ```

   Then the Chief records who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to the row's `Secret seen by` and reads the row back.

   The account is the one the Machine Registry row's `Key location` names (`pipe-<slug>`, `watcher-<computer slug>`). A Watcher's account comes from the computer's name, so on the company computer it is that computer's; the Chief registers the Watcher rows again for the new `Machine` (my-second-brain's `references/add-a-watcher.md`), which also writes the new `Key location`.
3. **Configure it as the bot user**, in a home inside `/Users/_bcosbot/machines/`, with this computer's key files and Claude:
   - a Pipe: `sudo -u _bcosbot -H python3 <cos>/pipe/pipe.py configure --home /Users/_bcosbot/machines/<slug> ...` with the same answers as on the old computer ([add-a-pipe.md](add-a-pipe.md) part C) plus `--security-bin <fixed>/keyfile-security`, then `prepare-schedule --home ... --python /usr/bin/python3`;
   - a Watcher: `watcher.py configure ...` the same way plus `--security-bin <fixed>/keyfile-security --claude-bin <fixed>/claude-bot`, `add-watcher` for each Lark-chat or Intake Watcher, `pair` the owner and every Confirmer again (each scans the code on their own phone; their old logins stay on the old computer and are deleted there), then `prepare-schedule`;
   - a Gate bot: `gate_bot.py configure --home /Users/_bcosbot/machines/<slug> ...` with the same answers as on the old computer ([add-a-gate-bot.md](add-a-gate-bot.md)) plus `--security-bin <fixed>/keyfile-security --claude-bin <fixed>/claude-bot --settings-file /Library/BreakthroughCompanyOS/settings.json` (the hourly limit and the breaker are this computer's), then `prepare-schedule`. Nobody pairs at this computer: each person authorizes again from their own phone the first time they ask it for something (their old logins stay on the old computer and are deleted there with `gate_bot.py logins --home <old home> --remove-all` once it is stopped);
   - the Support bot: `support_bot.py configure --home /Users/_bcosbot/machines/support-bot ...` with the same answers as before plus `--node-bin`, `--lark-bin` in full and `--security-bin <fixed>/keyfile-security` (the whole line is in [set-up-the-company-computer.md](set-up-the-company-computer.md) Part 4), then `prepare-schedule`;
   - the Auditor: `auditor.py configure --home /Users/_bcosbot/machines/auditor ...` the same way plus `--claude-bin <fixed>/claude-bot`, then `prepare-schedule`.

   The key account of a Support bot or an Auditor comes from its name, not the computer's, so it stays the same; only its Secret is reset and typed again (step 2).

   `prepare-schedule` prints `launchctl` lines for a LaunchAgent: do not run them here. The next step makes the same job a LaunchDaemon.
4. **Add it to the kit and install again.**

   ```bash
   python3 <kit tool> add-machine --kit <kit folder> --kind pipe --name "<Name>" --home /Users/_bcosbot/machines/<slug>
   ```

   (`--kind watcher`, `--kind support-bot` or `--kind auditor` for the others, each with its own home.)

   ```bash
   python3 <kit tool> write-install --kit <kit folder>
   ```

   ```bash
   sudo sh <kit folder>/install.sh
   ```

   Run both as the admin account, from its own copy, without `sudo` in front. `install.sh` runs as root and installs the fixed scripts from that copy, so `write-install` refuses a copy the bot user could change (inside its home, owned by another account, or writable by a group or everyone), naming the path. The machine's home is the bot user's and 0700, so they read its `config.json` and its prepared schedule with `sudo -u _bcosbot cat`, and sudo asks for your own password once. A file they cannot read stops them, naming the path; `write-install` never leaves a machine's key line out.

   `add-machine` refuses a home outside the bot user's, a machine that still reads the login Keychain or starts Claude without `claude-bot`, a WhatsApp Watcher, and a machine with no prepared schedule; each refusal says what to do.
5. **Prove it.** `sudo <fixed>/bcos-fixed self-check` (it also starts `claude` and `lark-cli` under the daemons' PATH, as each user that runs them), then `status`. A Pipe: its first scheduled run reads its Mirror before it writes, so nothing is copied twice. A Watcher: send one test message in its chat and see the card arrive.
6. **The Machine Registry row.** Its `Machine` now names the company computer. The Chief runs my-second-brain's `registry.py register-machine` again under the same Name with the company computer as its Machine: it updates that row in place, for a Pipe, a Watcher, a Gate bot, the Support bot and the Auditor alike. The old app's shares stay as they were, since the app itself moved, not a new one.
7. **The backup.** With the first machine moved, the backup moves too (no company computer runs without one): set it up on the company computer as in [set-up-the-company-computer.md](set-up-the-company-computer.md) part 4. When the last machine has left the old computer, its scheduled backup is stopped the same way as step 1 (`com.my-second-brain.backup`); the Chief's end-of-day backup there stays.

Record the move in the owner's machine-installs list: which machine, from which computer, the date, and where the old plist now sits.
