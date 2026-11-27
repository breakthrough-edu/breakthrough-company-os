# Remove a Watcher

A removed Watcher's Machine Registry row is dated, never deleted, and every row it wrote stays in the Data Hub. Its ledger, the Keychain item and the people's logins stay until the owner decides otherwise; the steps below say which goes when. lark-cli's working folder (`~/.breakthrough-w/<8 hex>`) holds only its event bus, never a key, so `remove` clears it itself, once the daemon has stopped.

Below, `<w>` is this skill's `scripts/watcher/watcher.py`.

## One Channel, the others keep running

1. `python3 <w> remove --watcher "<Name>"` takes it off this computer's list. If it was the Watcher that took forwarded messages, it says so: forwarded messages are dropped until another Watcher's spec names `forward`.
2. Restart the daemon with the line it prints (`launchctl kickstart -k`), so the list it holds is the new one.
3. The Chief dates the row: `python3 <registry> --profile <p> remove-machine --state <state> --name "<Name>"`. From then on `check` and the daemon's hourly registry check refuse it even if it were still listed, and a press on one of its old cards writes nothing and says why.
4. Reprint the roster from `my-second-brain` (`built-state`, then `roster.py`).

## The whole Watcher on this computer

1. **Print the lines.** `python3 <w> remove` changes nothing while the daemon runs: it prints the stop lines and what is left behind.
2. **Stop it (the owner does it).** `launchctl bootout gui/$(id -u)/com.breakthrough-company-os.watcher`, then move the plist out of `~/Library/LaunchAgents` into the home folder. An unloaded plist that stays is loaded again at the next login. Then `remove` again: with the daemon stopped, it clears lark-cli's working folder.
3. **Date each row (my-second-brain)**, one `remove-machine` per Channel, as above.
4. **The app.** In the developer console the owner disables the Watcher app. A plain removal does not reset the Secret.
5. **Machine installs.** The register gets a line: removed, on which computer, where the plist now sits.
6. **Reprint the roster.**
7. **Close with one question: should `node` keep its Full Disk Access?** Other jobs may rely on the same `node`: he decides, and he switches it himself.

Cards still open in Lark stay there, but nothing acts on them any more.

## A person leaves

1. If they are still a Confirmer or Backup confirmer anywhere, the Chief names someone else in the Machine Registry first, and `add-watcher` runs again with the new person; `remove --person` refuses until then.
2. `python3 <w> remove --person <id>` deletes their Base login folder on this computer and their pairing.
3. **The Watcher app's Secret is reset only when the Machine Registry's `Secret seen by` names them** (`handover.py leave` says which, with the reason). Then the owner resets it in the developer console and types the new one into the Keychain (`security add-generic-password -U -s breakthrough-company-os -a watcher-<slug> -w`). Then the Chief records who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to the row's `Secret seen by` and reads the row back. Every remaining person's profile was added with the old Secret, so pair each of them again (B in `add-a-watcher.md`), then `check`. Not yet proven live: that `profile add` takes the new Secret for a profile that already exists. If `pair` refuses, stop and report it; do not delete a person's login folder by hand.
4. Their own Lark account loses edit on the Data Hub tables in Lark itself, which is what stops a write even from another computer.
