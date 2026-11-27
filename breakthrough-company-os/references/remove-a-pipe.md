# Remove a Pipe

A removed Pipe's Machine Registry row is dated, never deleted: the record of which key was where is what the leaving-staff script reads later. Its Mirror rows stay as they are. Its drop folder and its home stay; archive over delete.

## In order

1. **Stop the schedule (the owner does it).** In Terminal, unload the job with `launchctl bootout gui/$(id -u)` followed by the plist's path in `~/Library/LaunchAgents`, then move that plist out of `~/Library/LaunchAgents` into the Pipe's home. A stopped job is a plist that is not there; an unloaded plist that stays is loaded again at the next login.
2. **Date the row (my-second-brain).** `python3 <registry> --profile <p> remove-machine --state <state> --name "<Name>"`. It writes `Removed on` and nothing else. From then on the Pipe refuses to run (exit 2) even if a schedule is still loaded somewhere, and the roster and built-state leave it out.
3. **The key.** In the developer console, the owner resets the app's App Secret (or disables the app). The Keychain item can stay: it no longer opens anything. Removing it is the owner's call and the owner's command.
4. **The Bases.** The app keeps its `edit` on the Data Hub until the owner removes it in the Base's sharing settings; a dated row already stops the Pipe, and this closes the door for anything else holding the old secret.
5. **Machine installs.** The owner's machine-installs list gets a line saying the Pipe was removed, on which computer, and where its plist now sits.
