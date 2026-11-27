# Remove a Remote Port

A removed Remote Port's Machine Registry row is dated, never deleted. Its home folder and its Keychain item stay, on purpose; deleting them is the owner's own call and his own hands. lark-cli's working folder (`~/.breakthrough-rp/<8 hex>`) holds only its event bus, never a key, so `remove` clears it itself, once the Remote Port has stopped.

## In order

1. **Print the lines.** `python3 <rp> remove --home <home>` changes nothing: it prints the stop lines and what is left behind.
2. **Stop it (the owner does it).** In Terminal, `launchctl bootout gui/$(id -u)/com.breakthrough-company-os.remote-port.<slug>`, then move the plist out of `~/Library/LaunchAgents` into the home folder. A stopped job is a plist that is not there; an unloaded plist that stays is loaded again at the next login. Then `remove` again: with the heartbeat stopped, it clears lark-cli's working folder (it leaves it alone while the Remote Port still runs).
3. **Date the row (my-second-brain).** `python3 <registry> --profile <p> remove-machine --state <state> --name "<Name>"`. It writes `Removed on` and nothing else. From then on `check` refuses it.
4. **The app.** In the Lark Admin Console, then the developer console, the owner disables the app. A plain removal does not reset the Secret; a person leaving the company does (`references/someone-leaves.md`).
5. **Machine installs.** The owner's machine-installs register gets a line: removed, on which computer, and where the plist now sits.
6. **Reprint the roster** from `my-second-brain` (`built-state`, then `roster.py`).
7. **Close with one question: should `node` keep its way into `~/Documents`?** It has two, and the question covers both: Full Disk Access, and Privacy & Security, Files and Folders, `node`, Documents. Either one alone keeps the vault open to every background job that runs this `node`, so switching off only one cuts nothing. Other jobs may rely on the same `node`: he decides, and he switches them himself.

Cards still open in the chat stay there, but nothing runs them any more: the program that would run them is stopped.
