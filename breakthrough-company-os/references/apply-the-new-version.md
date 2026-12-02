# Apply the new version to the machines

Answers "apply the new version to my machines" (「把新版套到我的机器上」). Ruled on 2026-12-02: a machine's code changes only on these words, it is found to be old by comparing files with the skill (never a version number), and the program may restart a machine the owner already loaded; the first load, and any reload, stay the owner's.

Why this exists: every machine (Pipe, Remote Port, Watcher, Gate bot, Support bot, Auditor, and my-second-brain's scheduled backup) runs its own copy of the code in `<home>/code/`, made by `prepare-schedule`. `npx skills update` changes the skill's files only, so after an update a machine keeps running the version it was installed with until these steps swap it.

This is for machines running as LaunchAgents under a person's own account on their own Mac. The company computer is updated separately: `./maint apply-update` in the maintenance folder (`references/super-admin.md`).

## 1. Look

```bash
python3 <this skill>/scripts/shared/local_code.py
```

It lists every machine on this Mac (loaded, or stopped with its plist moved out, shown as "not loaded") and says for each: current, or older than the skill with the files that differ. It changes nothing. A machine that is current is said to be current and left alone. Nothing older: say so and stop.

For one machine, its own program says the same, file by file: `python3 <this skill>/scripts/<kind>/<program> code-status --home <home>`. What each line means:

| Finding | Meaning |
|---|---|
| differs | the file's bytes are not the skill's |
| missing | the new version ships a file the machine does not have |
| extra | the machine has a file the new version dropped |
| changed by hand | someone edited the file after it was installed (only machines installed from v1.1.0 on keep the record that tells this; an older one says it cannot tell an older version from an edit) |

## 2. Say what will happen, before anything runs

Per machine, in plain words: what stops, for about how long, what a person might notice, how it is undone. Then ask, in this order of yeses:

1. **The backup first, alone.** It is my-second-brain's: follow that skill's Mode routing step 27, and go on only after it showed `BACKED UP:`. It is the safety net for everything after it.
2. **The other interval jobs (Pipes, the Auditor): one yes for the group.** Nobody talks to them; the swap takes a second and the next run uses the new code. The Pipe's proof is its check, then one run by hand as the schedule runs it.
3. **Each daemon (Remote Port, Watcher, Gate bot, Support bot): its own yes.** It is restarted: a few seconds without it. Cards nobody pressed and approvals that wait are kept; a message sent in those seconds is read when it is back. Say beforehand what its check does that someone may notice: the Remote Port's check **sends one test message to the owner's chat with it**, and the Gate bot's check **makes one model call**.
4. **A machine with a file changed by hand: always its own yes, after showing the files.** Applying replaces the edit; the edited file stays in `code.previous/`. Nothing is merged.

⛔ The Remote Port is applied only at the computer itself, never from a session that came in through it (the program refuses: it would restart the Remote Port the session runs inside).

## 3. Apply, one machine at a time

```bash
python3 <this skill>/scripts/<kind>/<program> apply-code --home <home>
```

| It says | Then |
|---|---|
| `APPLIED`, the proof lines, `CODE: current` | write the dated line its `Next:` gives into the vault's machine-installs note; say it in one line; next machine |
| `CURRENT` | nothing to do for this one |
| `BUSY` | it is in the middle of a job (a phone job, a draft, a run); nothing was changed; ask again when it is done. Never stop the job to apply |
| `RELOAD NEEDED` | the new version changes the machine's launchd file, so a restart would keep the old one. Show the three lines it printed; the owner runs them in Terminal (⛔ never run them for him). Then say the words again: it proves the machine without swapping again |
| `REFUSED` (Remote Port) | the session came in through it: apply it at the computer |
| `FAILED` (the proof) | say what failed, in plain words. A failed check is often a login that expired, which is fixed by logging in, not by going back. Offer `apply-code --rollback --home <home>` and run it only on a yes. ⛔ Never roll back on your own |

What `apply-code` does, in order: refuses while a job is in flight; builds the new code in `<home>/code.new/`; moves the running code, with the plist, `claude-settings.json` and `config.json` it ran with, to `<home>/code.previous/` (one generation, replaced at the next apply; ⛔ never `state/` or `logins/`, which hold people's logins); puts the new code in place; writes the settings file and the plist again, exactly as `prepare-schedule` does; restarts a loaded daemon with `launchctl kickstart -k` (launchd sends the polite stop signal, waits up to five seconds, then stops it, and starts it again because of KeepAlive), or restarts nothing for an interval job; runs the machine's own check; compares again. `--rollback` swaps `code.previous/` back (the config stays as it is now, so a pairing made since is kept), restarts and checks again.

**Full Disk Access is not touched.** The grant sits on the `node` program, not on the code folder, so swapping the code leaves it as it was. If a check says the vault or WhatsApp cannot be read after an apply, `node` itself changed (a node upgrade), not this.

## 4. End

What changed, what did not, what waits for a yes or a reload. Each applied machine has its one dated line in machine-installs.

## The standing rule for releases

A release that changes the shape of a file a machine keeps in `state/` says so under "What you must do after updating", and says that `--rollback` is not available for that release (the old code could not read what the new code wrote). This also covers a student who jumps several versions at once.
