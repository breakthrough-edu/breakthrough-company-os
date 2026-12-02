# Set up the company computer

Read this whole file before the first step. It is the Mac reference (the rule is the pattern, not the Mac: any computer passes the same list of results). The company machine admin account does every step at the computer. A Claude Code session may help, but it never ticks the result: the acceptance at the end is run by someone who did not install (a remote door once proven only by a port handshake turned out never to be usable).

## What you end up with

| Account | Who | Can | Cannot |
|---|---|---|---|
| Company machine admin account | the owner | everything: install, change code, touch keys | (nothing held back) |
| Bot user (`_bcosbot`) | no person: hidden, no password, cannot log in | owns the machines' code, homes, logins and key files; every machine runs as it | be logged in to; read anyone's own Lark login (none lives here) |
| Maintenance account (`maintenance`) | the Super Admin, over SSH, and at the screen over Screen Sharing | read code and logs, run the fixed scripts as root, unlock FileVault after a restart, stay logged in at the locked screen so Tailscale runs | read a key file, change code, run anything else as root |

Every machine (Pipes, the Lark-chat and Intake Watchers, Gate bots, the backup, the Support bot, the Auditor, the heartbeat) is a LaunchDaemon, so it runs after a restart with nobody logged in on the screen. There is no separate usage account: the subscription's usage comes from the bots' own Claude runs (Part 3).

## What to buy

A desktop Mac that never sleeps: a Mac mini is enough (an iMac or a Mac Studio also works). Never a laptop: the machines must keep running with nobody at the screen, and a laptop sleeps when its lid closes or its battery runs low. `write-install` reads `pmset -g batt` and refuses a Mac with an internal battery, with one line saying why. Plan for it to be off only after a restart or a power cut: it starts again by itself after a power cut and waits at the FileVault unlock (Part 6).

Every restart needs someone on the office network to unlock it and log in at the screen (Part 6), so keep restarts rare:
- **A UPS.** Put the computer (and the office router it reaches through) on a UPS, so a short power cut does not restart it.
- **macOS updates only download.** System Settings > General > Software Update > Automatic Updates: keep downloading on, and turn installing macOS updates off (names differ a little between macOS versions). An update restarts the computer, so install one when someone is at the office to unlock it.

## One desktop

This file is written for a company with two always-on desktops: the Chief's own and this company computer. A company with only one may merge them, so the Chief's desktop is also the company computer. Every part below still holds, with these changes:

- **The Super Admin stays the Chief.** Handing the role to a Lead means buying the second desktop and setting it up as this file says.
- **The weaker separation is accepted, and this is its cost.** The company machine admin account is the Chief's own account, so the Chief's sessions and Remote Port share Homebrew's node and claude and the install source (`<this skill>`, Part 2) with the company bots. The maintenance account and the bot user can read the Chief's home folder (a home folder is readable by the `staff` group, and both are in it).
- **Close the Chief's home folder, by hand.** Once `install.sh` has run, as the Chief: `chmod go-rx /Users/<the Chief's short name>`, then `ls -ld /Users/<the Chief's short name>` reads `drwx------`. Afterwards run `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed self-check` and check the Chief's own machines still run. No script does this step.
- **After a restart, the Chief logs in at the screen,** not the maintenance account. The Chief's own Remote Port, WhatsApp Watcher and Pipes are LaunchAgents, so they wait for the Chief's login. After the SSH unlock of Part 6, the Chief logs in at the screen (at the computer, or over Screen Sharing from the office network), locks the screen and stays logged in: that one login brings back Tailscale and the Chief's own machines. The company bots are back after the unlock either way.
- **The doors.** Screen Sharing's list ("The two doors", Part 2) holds the maintenance account and the Chief. Remote Login stays the maintenance account alone, and the acceptance's `remote-login-on` line checks that, so **the Chief's way in from elsewhere is Screen Sharing only**: the SSH doors my-second-brain's `references/second-computer.md` offers for a vault on a desktop do not apply on this computer.
- **Two names in the Machine Registry.** The one Mac carries two names in the `Machine` column: the company's (the one `init --computer` takes, for every machine the bot user runs) and the Chief's own (for the machines that run as the Chief: the Remote Port, the WhatsApp Watcher, any Pipe that stays). A Watcher's key account comes from that name, so the WhatsApp Watcher and the company's Lark-chat Watcher keep separate apps.
- **The acceptance.** All 17 lines can hold. `no-whatsapp-watcher` reads only the machines this kit installed, so the Chief's own WhatsApp Watcher does not fail it.
- **Moving the machines** ([move-a-machine.md](move-a-machine.md)): the old computer and the company computer are the same Mac.

## Part 1. By hand, in System Settings

Do these at the computer, logged in as the admin account. `install.sh` checks FileVault, automatic login and Remote Login, and stops if one is not so.

0. **The tools, where every account can run them.** Xcode Command Line Tools (`xcode-select --install`: it brings the `python3` and `git` the fixed scripts use), then Node, `lark-cli` and Claude Code installed outside any one person's home folder (Homebrew under `/opt/homebrew`, or an npm global prefix such as `/usr/local`), so the bot user can run them.
1. **The time zone, first.** System Settings > General > Date & Time: "Set time zone automatically" off, and the company's own zone chosen (or `sudo systemsetup -settimezone Asia/Kuala_Lumpur` with the company's zone). Machine Health keeps true instants either way, but every calendar job follows this computer's clock: the Auditor's 06:30 and the Support bot's 09:00 digest run hours off on a computer left at another zone.
2. **On the office network.** The company computer sits on the office's own network, never behind another machine's NAT (a VM inside someone's Mac, a second router): the remote unlock in Part 6 goes over the office network, and a NAT in between hides it.
3. **FileVault on.** System Settings > Privacy & Security > FileVault. Keep the recovery key off this computer (the owner's password manager, or on paper in the office).
4. **Automatic login off.** System Settings > Users & Groups. With FileVault on, macOS offers it off; leave it off.
5. **Remote Login on** (SSH). System Settings > General > Sharing > Remote Login. Who it lets in is set in Part 2, once `install.sh` has made the maintenance account ("The two doors").
6. **Screen Sharing on**, same place, for a person to press a system permission dialog from the Super Admin's laptop, and to log in at the screen after a restart (Part 6). Who it lets in is set in Part 2 as well ("The two doors"): the **maintenance account** alone, the account the Super Admin uses at the screen from their laptop, never the admin account.
7. **Tailscale, the app, signed in to the company's tailnet** (the Chief makes the tailnet, [super-admin.md](super-admin.md) Part 2). Install the Tailscale app from the App Store, or the standalone version from Tailscale's own site: it updates itself, so its security fixes arrive without anyone doing it. The app runs only while someone is logged in at the screen, so after a restart Tailscale comes back only once the maintenance account logs in at the screen (Part 6). ⛔ The app and the open-source `tailscaled` never both go on one computer: if this one already runs the open-source `tailscaled`, remove it first (`sudo tailscaled uninstall-system-daemon`, then `brew uninstall tailscale`).
8. A computer name the Machine Registry's `Machine` column will use (System Settings > General > About).

## Part 2. The kit, then the install

On the admin account, in a folder outside `~/Documents`, `~/Desktop` and `~/Downloads`. The kit names where the bot user's two clones will be; they are made right after the first install, from the repos' own origins. They are the only code the machines run, and `apply-update` later takes new versions from those origins and nowhere else.

The kit is built by `scripts/company-computer/company_computer.py` from this skill. `<this skill>` is the admin account's own copy of it, never the bot user's clone: `install.sh` runs as root and installs the fixed scripts from it, so a copy the bot user can change would hand the bot user root. Clone it into a folder of the admin's own (`git clone https://github.com/breakthrough-edu/breakthrough-company-os.git`, then its `breakthrough-company-os` folder), owned by the admin and writable by nobody else, and `git pull` it before each `write-install` so it matches the bots' clone. `write-install` refuses a copy inside the bot user's home, owned by another account, or writable by a group or everyone, naming the path.

```bash
python3 <this skill>/scripts/company-computer/company_computer.py init --kit <kit folder> --computer "<computer name>" --cos-checkout /Users/_bcosbot/code/breakthrough-company-os --msb-checkout /Users/_bcosbot/code/my-second-brain --cos-branch main --msb-branch main --claude-bin <full path of claude> --node-bin <full path of node> --lark-bin <full path of lark-cli> --lark-plan free|paid
```

Each repo has its own branch (`--cos-branch`, `--msb-branch`, both `main` unless told otherwise); `apply-update` takes each from its own.

**Which Lark plan is the company on?** Ask before `init`: `--lark-plan free` or `--lark-plan paid` is required, and the heartbeat's interval follows it. A live test measured the heartbeat app in the developer console's Log Search: at a beat every 60 seconds it made about 1.15 Lark calls a beat, about 1,650 a day, about 50,000 a month. Lark's free plan allows 10,000 calls a month for the whole company, shared by every app. So on the **free plan the heartbeat beats every 600 seconds** (about 5,000 calls a month, half the quota left for everything else), and on a **paid plan every 60 seconds**. `--heartbeat-every <seconds>` (30 to 3600) still wins over the plan's interval; `set-heartbeat --lark-plan` changes the plan later and brings its interval with it, and `set-heartbeat --every` the interval alone. `write-install` writes it into the heartbeat's LaunchDaemon and says it, with the alarm's minutes (Part 5).

```bash
python3 <this skill>/scripts/company-computer/company_computer.py set-heartbeat --kit <kit folder> --app-id cli_... --base <Operations Base token> --table <Machine Health table ID>
```

The heartbeat's app is the computer's own: made by the owner like every machine app, given `edit` on the Operations Base only, never on the registry or the Data Hub. Its scopes are exactly the list `heartbeat_scopes` in `scripts/pipe/registry-schema.json` (six base scopes and `base:app:read`), with **Bot on**: without Bot, Lark refuses the share (1063001). In the developer console, Permissions & Scopes, Batch import, paste what `python3 <this skill>/scripts/shared/lark_api.py scopes heartbeat` prints; `set-heartbeat` prints the same list from the schema. The Chief gives it its share on their own computer, where their lark-cli login lives (never on this one), with my-second-brain's `scripts/registry/org.py`:

```bash
python3 <org.py> --profile <their lark-cli profile> share-to-app --state <their registry state file> --app-id cli_... --kind Heartbeat
```

It shares the Operations Base (edit) and nothing else, reads the share back, and refuses an app that already holds the registry, the Data Hub or the Intake Base.

```bash
python3 <this skill>/scripts/company-computer/company_computer.py write-install --kit <kit folder>
```

`add-machine` and `write-install` are run as the admin account, never with `sudo` in front (root never runs code from the bot user's clone). Each machine's home is the bot user's and 0700, so they read its files with `sudo -u _bcosbot cat`, and sudo asks for your own password once. A file they cannot read stops them, naming the path; no machine and no key line is skipped.

```bash
sudo sh <kit folder>/install.sh
```

The first run makes the two accounts, the folders with their owners and modes, the one sudoers line (checked by `visudo` before it is moved in), the power settings (never sleep, and start again after a power cut where `pmset -g cap` lists autorestart; a macOS VM has none, and install.sh says so and goes on), and starts the heartbeat. It asks for the maintenance account's new password (the Super Admin keeps it), and then, so the maintenance account can unlock FileVault after a restart, `fdesetup` asks three things: "Enter the user name:" (type your own admin account's name), your password, then the maintenance account's password again. Afterwards `sysadminctl -secureTokenStatus maintenance` may say the maintenance account's secure token is DISABLED although `fdesetup list` names it and it unlocks FileVault (seen in a live test): that is expected, so leave it as it is.

It can be run again at any time; every step checks first. A machine already running whose LaunchDaemon did not change is left as it is; a changed one is stopped, waited for, and started again, and a machine that does not start is named with launchctl's own words (install.sh then ends FAILED). It says "paused" only for a machine `bcos-fixed pause` paused.

**The two doors, now that the maintenance account exists.** As the admin account at the computer, in System Settings > General > Sharing: Remote Login's "Allow access for" is "Only these users" with the maintenance account alone, and Screen Sharing's the same. These are settings you make by hand. `install.sh` adds the maintenance account to Remote Login's list when "Only these users" is already chosen, and does nothing else to it: it never chooses "Only these users" and never takes anyone off either list. The acceptance's `remote-login-on` line checks Remote Login's list: it holds only when the maintenance account alone is on it, and it fails when "All users" is chosen or anyone else is listed. Nothing checks Screen Sharing's list, so read that one by eye here, and again whenever the Super Admin changes.

**A computer installed by an older version of the kit** had a third account, the usage account `_bcosusage`, and its usage program. `install.sh` stops that program and removes its LaunchDaemon (they are the kit's own), and leaves the account in place with one line saying it is no longer used and how you remove it with `sysadminctl -deleteUser`; removing it is your decision, and no script here deletes an account. Some settings also changed since then, and nothing changes them for you:
- **Screen Sharing** stays at "Allow access for: Administrators" until you change it: System Settings > General > Sharing > Screen Sharing, "Only these users", with the maintenance account alone ("The two doors", above).
- **Tailscale.** A computer set up by an older version runs the open-source `tailscaled`: remove it and put the Tailscale app on instead, as Part 1, step 7 says, then log in at the screen as the maintenance account (Part 6).
- **The Lark plan.** A kit made by an older version does not know it, and `write-install` refuses it until `set-heartbeat` is run again with `--lark-plan free` or `--lark-plan paid` (its Next prints the whole line with the kit's own app, Base and table). On the free plan, change the Chief's alarm to `Last beat` + 15 minutes, and its message to say 15 minutes (Part 5).

After the upgrade, a computer first accepted by an older version is accepted once more: a result proved on an earlier install reads `?` ("proved on an earlier install; prove it again") until every line holds again. From then on the list is a record (Part 7).

Then the two clones, as the bot user:

```bash
sudo -u _bcosbot -H git clone https://github.com/breakthrough-edu/breakthrough-company-os.git /Users/_bcosbot/code/breakthrough-company-os
```

```bash
sudo -u _bcosbot -H git clone https://github.com/breakthrough-edu/my-second-brain.git /Users/_bcosbot/code/my-second-brain
```

## Part 3. Keys and logins, typed by the owner

Every key goes in through one fixed script that asks for it with no echo and never reads one back. Never in chat, a file, or a command line. `install.sh` ends by listing each `--service` and `--account` this computer needs; once every one is in, `sudo sh install.sh` again finishes the install itself (Part 7). After each machine app's Secret, the Chief records who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to that Machine Registry row's `Secret seen by` and reads the row back (a leaving person's list resets only the apps whose Secret they saw).

```bash
sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed install-key --service claude --account setup-token
```

**The bots' Claude login** is a `claude setup-token` login: it needs no Keychain, which nobody unlocks on this computer. The owner runs `claude setup-token` on this computer, then pastes what it prints into the line above. `claude-bot` gives it to the one Claude process each bot starts and to nothing else.

A setup-token is 108 characters and starts `sk-ant-oat01-`. A narrow Terminal window can wrap or cut it when you copy it, so `install-key` refuses a value of any other length or start ("this is not a whole setup-token (it is 81 characters, a setup-token is 108); paste it again") and prints nothing of it but its length. Run `install-key` on its own line, never under a pipe such as `| tee`: a terminal that cannot hide what you type is refused before the key is asked for.

**Usage, and the two lines.** There is no usage user and no `/login` to keep. Every Claude run a bot makes carries a `rate_limit_event`, Claude Code's own word on the subscription's weekly use and whether extra usage is being spent. Each bot keeps the newest one, and the heartbeat copies it into Machine Health every beat: `Weekly usage %` (and `Five-hour usage %` when Claude gives it), `Usage from` = `rate_limit_event`, and `Usage read at` = when that bot's run saw it. With no reading yet those cells stay empty, never zero. The reading changes only when a bot really runs Claude, so a reading older than a day says its age in `Note`. The Support bot messages the Super Admin and the owner at two lines: the weekly quota reaching 80%, and extra usage starting, the moment `isUsingOverage` turns true ("extra usage has started; open claude.ai to see the amount": the event carries no amount, so the owner reads it there). `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed login-probe` runs one tiny Claude call and keeps its reading too, which is how a new computer gets its first. A setup-token login's Claude run does carry a `rate_limit_event` with the weekly percentage, below the line too: seen in live tests (login-probe read weekly 66.0%).

**Extra usage** is switched on, with a monthly cap, in the bots' Claude account settings by the owner; never from this computer (`/extra-usage` opens a browser even headless, so no program here calls it). With the API key switch on, the 80% applies to the key's monthly spend limit instead, read from each run's own cost line: the owner sets the limit in Claude Console and types the same number into `settings.json` as `key_monthly_limit_usd`.

**The API key switch here (off by default).** Only if the owner asks for it (`references/api-key-switch.md`). On this computer the key is not a Keychain item but a key file, typed by the owner the same way as every other key: `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed install-key --service breakthrough-company-os --account claude-api-key`. The switch is the bot user's own, so it is turned on as the bot user, with this computer's key reader: `sudo -u _bcosbot -H python3 /Users/_bcosbot/code/breakthrough-company-os/breakthrough-company-os/scripts/shared/claude_route.py on --security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security`, then every machine's `prepare-schedule` again as it prints, then `write-install` and `install.sh` again. `claude-bot` then starts Claude with no setup-token, and the heartbeat's `Login route` column says `API key`, with `Key spend this month` against `Key spend limit`.

## Part 4. The machines and the backup

Move each machine in with [move-a-machine.md](move-a-machine.md), then write the kit again and run `install.sh` again. The backup comes with the first machine (no company computer is handed over without one), with its own app. Below, `<backup>` is `/Users/_bcosbot/code/my-second-brain/my-second-brain/scripts/backup/backup.py`.

1. **Its app and its share.** Its scopes are exactly the list `backup_scopes` in `scripts/pipe/registry-schema.json`, the five read scopes `base:table:read`, `base:field:read`, `base:record:read`, `base:record:retrieve` and `docs:document.media:download`, with **Bot on** (without Bot the share is refused, 1063001): Batch import what `python3 <this skill>/scripts/shared/lark_api.py scopes backup` prints, and `add-machine --kind backup` prints the same list. Its share is **full access** on the Data Hub, so it can download attachments under the Data Hub's "only full access may download" setting, `view` on the registry Base, and `view` on the Operations Base (so the nightly backup also copies Requests and Sharing Sweeps); it cannot write anything, because its app holds only those read scopes. The Table Registry's `Row count` stays with the Chief's end-of-day backup. The Chief gives it on their own computer, the same way as the heartbeat's: `python3 <org.py> --profile <their lark-cli profile> share-to-app --state <their registry state file> --app-id cli_... --kind Backup`. It shares those three and nothing else (Operations only once the company has one), reads them back, and refuses an app that already holds more than its plan, or the Intake Base.
2. **The registry state file**, a copy of the Chief's, put in the bot user's home and given to it: `sudo cp <their registry state file> /Users/_bcosbot/registry-state.json`, then `sudo chown _bcosbot:staff /Users/_bcosbot/registry-state.json`.
3. **Configure it as the bot user.** `--local` is a folder in the bot user's home; `--offsite` is a folder off this computer that already exists and that the bot user can write with nobody logged in: a mounted share, or a folder the company's cloud drive syncs (a sync app runs only in a logged-in session, so prefer a mounted share). The backup never makes the off-machine folder, so an unmounted share cannot quietly become a folder on this disk. `--keychain-account` is the key item its App Secret goes in, for example `backup-<computer slug>`; `install.sh` lists it with the other keys.

   ```bash
   sudo -u _bcosbot -H python3 <backup> configure --state /Users/_bcosbot/registry-state.json --local /Users/_bcosbot/backups --offsite <off-machine folder> --app-id cli_... --keychain-account backup-<computer slug> --security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security --lark-bin <full path of lark-cli>
   ```

4. **Its schedule, then the kit.**

   ```bash
   sudo -u _bcosbot -H python3 <backup> prepare-schedule --state /Users/_bcosbot/registry-state.json --home /Users/_bcosbot/backup-schedule --python /usr/bin/python3
   ```

   ```bash
   python3 <this skill>/scripts/company-computer/company_computer.py add-machine --kit <kit folder> --kind backup --name Backup --home /Users/_bcosbot/backup-schedule --state /Users/_bcosbot/registry-state.json
   ```

   Its key goes in like every other (`bcos-fixed install-key --service breakthrough-company-os --account backup-<computer slug>`). The acceptance's `backup-reads-back` line passes only on a real copy that read back: `NOTHING TO BACK UP` (no Source table registered yet) does not pass it. The copies hold the company's data, which the Super Admin does not get, so `install.sh` closes the local and off-machine folders to every account but the bot user, and every machine's LaunchDaemon, the heartbeat's included, writes with `Umask` 077. An off-machine share that keeps no modes is named by `install.sh`: make sure there that only the bot user can read it.

The Support bot and the Auditor are added the same way (their shares are `--kind "Support bot"` and `--kind Auditor`, by the Chief on their own computer), each configured as the bot user and added with `company_computer.py add-machine --kind support-bot` or `--kind auditor`. Under `sudo -u` the PATH has no `/opt/homebrew/bin`, so name node and lark-cli in full:

```bash
sudo -u _bcosbot -H python3 /Users/_bcosbot/code/breakthrough-company-os/breakthrough-company-os/scripts/support-bot/support_bot.py configure --home /Users/_bcosbot/machines/support-bot --machine "<computer name>" --registry-state /Users/_bcosbot/registry-state.json --app-id cli_... --node-bin <full path of node> --lark-bin <full path of lark-cli> --security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security
```

```bash
sudo -u _bcosbot -H python3 /Users/_bcosbot/code/breakthrough-company-os/breakthrough-company-os/scripts/auditor/auditor.py configure --home /Users/_bcosbot/machines/auditor --machine "<computer name>" --registry-state /Users/_bcosbot/registry-state.json --app-id cli_... --node-bin <full path of node> --lark-bin <full path of lark-cli> --security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security --claude-bin /Library/BreakthroughCompanyOS/fixed/claude-bot
```

Their other answers are in [add-the-support-bot.md](add-the-support-bot.md) and [add-the-auditor.md](add-the-auditor.md); `--help` lists every flag. Their keys go in like every other. After `install.sh`, run the Auditor's first pass: `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed restart Auditor`. Until a first pass the heartbeat lists it as running, not run yet, for up to 49 hours; the pass now is what proves this computer can do the whole job, rather than finding out at 06:30. After a restart the Auditor waits for its time like any calendar job: `accept after-restart` counts it as started when it is loaded with its next run scheduled ("Auditor: loaded, runs at 06:30"), and never starts it to make the line pass.

A Gate bot is added the same way: configured as the bot user in `/Users/_bcosbot/machines/<slug>` with `gate_bot.py configure` plus `--security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security --claude-bin /Library/BreakthroughCompanyOS/fixed/claude-bot --settings-file /Library/BreakthroughCompanyOS/settings.json`, then `company_computer.py add-machine --kind gate-bot`; its other answers are in [add-a-gate-bot.md](add-a-gate-bot.md), and moving one from a Mac is [move-a-machine.md](move-a-machine.md).

## Part 5. The alarm that lives off this computer

A heartbeat that stops cannot report itself, and the Support bot lives and dies with this computer. So the stale-row alarm is a Lark Base automation on Machine Health, built by the Chief in the Operations Base, and it is a **record trigger**, the way a live test built it: the trigger "At record's trigger time" on the field `Last beat`, at **15 minutes after it on the free plan, 5 minutes on a paid plan** (the free plan's heartbeat beats every 10 minutes, so 5 would ring between two good beats), sending a Lark message to the Super Admin and the owner. `write-install` prints the minutes for this kit ("the Chief's alarm rings at Last beat + N minutes"); with an `--heartbeat-every` over the plan's it is never less than one beat and a minute more. The message names the same minutes as the trigger: when the trigger moves to `Last beat` + 15 minutes for the free plan, the message is changed to say 15 minutes too (in a live test the card still said "no beat for 5 minutes" after the trigger moved). Every beat moves `Last beat`, so the trigger time keeps moving away while beats flow, and it fires once, that many minutes after the last beat that arrived. A scheduled automation cannot do this job: it runs once a day at best. A live test saw it fire once per outage and never while beats flowed, using 3 of the free plan's 1,000 automation runs.

## Part 6. The remote unlock after a restart

After a restart the computer stops at the FileVault unlock and nobody is logged in. **The unlock goes over the office network**: nothing reaches the computer over Tailscale before the unlock (a live test: at the locked stage only the local network answered, for both Tailscale variants). So the Super Admin is on the office network, or someone at the office does it: `ssh maintenance@<this computer>` with the maintenance account's password; macOS 26 takes the password as the unlock and closes the connection at once. Log in over SSH again and the computer is up, every machine running, with nobody at the screen (seen in live tests, over three restarts).

**Then the maintenance account logs in at the screen.** Still on the office network, the Super Admin opens Screen Sharing to this computer from their laptop (Finder, Go, Connect to Server, `vnc://<its office address>`), logs in as the maintenance account (the only account Screen Sharing lets in, Part 2, "The two doors"), then locks the screen (Apple menu, Lock Screen) and leaves it logged in. Only then does Tailscale come back: the Tailscale app runs only in a logged-in session, so until this login SSH and Screen Sharing reach the computer over the office network alone. The machines do not wait for this login; only Tailscale does.

A power cut is a restart too, which is why the computer sits on a UPS and installs macOS updates only when someone is at the office ("What to buy"). There is no power-cut test: `pmset` is set to start again after a power cut, and the acceptance checks the setting (where `pmset -g cap` lists no autorestart, that line passes as not applicable).

## Part 7. Acceptance, by someone who did not install

```bash
sudo /Library/BreakthroughCompanyOS/fixed/accept run
```

It checks results, not methods, and says which lines are still owed. The acceptance is the gate at the first install and a record after it:

- **Until the first acceptance**, every result carries the version it was proved on: the installed fixed scripts and `machine.json`, nothing else. A bot's own code moving with `apply-update` changes neither. A result proved on another version reads `?` until it is proved again, and the computer is not handed over until every one of the 17 lines holds.
- **After it**, `install.sh` and `apply-update` end by running the 12 automatic lines (every line without `[person]`) and print one line, the same one `bcos-fixed status` prints: `Acceptance: 17 of 17 hold`. Only two tests can then be owed, and they are shown, never blocking: the restart test, when the machine list or the fixed scripts changed since it last passed (about 3 minutes, below), and the alarm test, when the Lark plan or the heartbeat's interval changed since it last passed (never because of its age). The line says which is owed and who does it. The three person's lines for SSH, screen sharing and the remote unlock are done again only on a new install or when the Super Admin changes (the leaving steps restart and unlock with the new password, and read `./maint doors`).
- **`install.sh` finishes itself** once every key on its key list is in place: it restarts every machine, runs the login probe and the self-check, and ends with the acceptance's line. With a key still missing it prints the keys and those steps, as below, for you to run after typing them.

Run `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed login-probe` first: its Claude run gives the first usage reading, and it then asks the heartbeat for one beat and waits for it (up to 60 seconds), so the reading is in Machine Health when it returns, on either Lark plan; that is the `usage-reaches-machine-health` line. Its result line says which beat copied the reading ("copied into Machine Health by the beat at <time>"). If that beat does not come in time it says so, and its Next says the next beat carries the reading within the heartbeat's interval (600 seconds on the free plan): run `accept run` after that beat. With the heartbeat stopped (`accept stop-heartbeat`) it asks for no beat and says so.

Then `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed self-check`: besides each machine's own check and its own status (a parked or stopped daemon passes its check, so self-check also reads whether it runs, and names one that does not, with its reason), it starts `claude --version` and `lark-cli --version` as each user that runs them, with the daemons' own PATH (the folders of the `--node-bin`, `--claude-bin` and `--lark-bin` given to `init`, then the system's), and names any that does not start.

The restart test: `accept before-restart`, restart the computer, unlock it over SSH as in Part 6, then `accept after-restart`. `before-restart` clears the restart line, so only a restart after it can pass it, and `after-restart` counts a machine as back only when launchd runs it and the machine's own `status` says it is working: a parked bot fails the line with its own reason. The alarm test: `accept stop-heartbeat`, wait until the Super Admin and the owner both got the message, `accept mark heartbeat-alarm-sounds yes "<when it came>"`, then `accept start-heartbeat`. From the Super Admin's laptop: a real SSH login as the maintenance account, a real screen sharing session that presses a test dialog, and the remote unlock; each marked with `accept mark <line> yes "<what you saw>"`. The computer is handed over only when `accept report` says ACCEPTED (any line not passed means not handed over). After that, a line marked `no` or an automatic line that fails reads NEEDS A LOOK.

## Part 8. The Super Admin

The Super Admin looks after this computer from their own, in a maintenance folder: [super-admin.md](super-admin.md).

## What the maintenance account does from then on

Over SSH, `sudo /Library/BreakthroughCompanyOS/fixed/bcos-fixed <verb>`: `status` (with `--json` for the dashboard; it ends with the acceptance line and the backup's last read-back), `restart <machine|all>`, `pause <machine>` (stays paused across a restart), `resume <machine>`, `self-check`, `login-probe`, `resend-stuck <machine>`, `apply-update`, `install-key`, `logs <machine>`, `doors` (the maintenance account's SSH key count with fingerprints and the date its password was last set, never a value). `apply-update` first compares the new version's fixed scripts with the installed ones: when they differ it says plainly that the company machine admin account must run the install (`write-install` from their own copy of the skill at the new version, then `install.sh`) and changes nothing. After each machine took the new code, it compares the machine's new plist, turned into a LaunchDaemon by the same rule `write-install` uses, with the LaunchDaemon installed now: a machine whose new version starts differently is not restarted (it would start the old way), and `apply-update` ends with NEEDS THE ADMIN and the same install lines (exit 2); every other machine is restarted as before. It may change `/Library/BreakthroughCompanyOS/settings.json` (numbers only: the key's monthly limit and the Gate bots' limits; the 80% usage line is fixed). The heartbeat's interval is the kit's, not this file's. Changing code waits for the repo's new version (`apply-update`) or the admin account. Never log in to Claude or Lark by hand over SSH: a remote session reads no Keychain and reports a login as expired when it is not, and logging in again there can stop every bot at once.

## Changing the code for your company

Claude Code can adapt these bots to your own way of working, but the changes live only in your company's own fork of the repo, never on the company computer:

- Make the fork once on GitHub, and change it on a laptop (yours, or the Super Admin's), never on the company computer.
- The company computer clones from the fork (`--cos-url` and `--msb-url` given to `init`). `apply-update` takes new code only from the clone's own origin, so it is the fork, and nothing else, that guards what runs here.
- Our releases are merged into the fork on that laptop (Claude Code can do the merge); then `apply-update` brings the merged version here.
- Code edited on the company computer is still refused: `apply-update` stops on any local change, whoever made it.

If you use the bots as they are, you need no fork.

## Stopping and undoing

To stop one machine, use `bcos-fixed pause`. To take the whole setup off the computer, the admin account boots out each daemon whose name starts `com.breakthrough-company-os` in the system domain and moves its plist out of `/Library/LaunchDaemons` (a plist left there loads again at the next restart), removes the sudoers file `/etc/sudoers.d/breakthrough-company-os`, and, only once nothing is wanted from them, deletes the hidden bot user (and, on a computer installed by an older version of the kit, the old usage account `_bcosusage`) and their homes. Deleting a home deletes its key files and the Watcher's logins: reset those App Secrets in the developer console first. Each of these is the owner's decision, one at a time; none is in a script.
