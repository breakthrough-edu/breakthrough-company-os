# Remove a Gate bot

A removed Gate bot's Machine Registry row is dated, never deleted, and every row it wrote stays in the Data Hub. Every Requests row it raised stays as it is: an Open one is closed by the person it is assigned to, in their Session. lark-cli's working folder (`~/.breakthrough-g/<8 hex>`) holds only its event bus, never a key, so `remove` clears it itself once the daemon has stopped.

Below, `<g>` is this skill's `scripts/gate-bot/gate_bot.py`. `python3 <g> remove --home <home>` prints this order with the names filled in; it changes nothing but lark-cli's working folder.

## The order, each step read back before the next

1. **Stop it.** On the company computer: the fixed pause script for its label, then the admin takes its LaunchDaemon out of `/Library/LaunchDaemons` (`set-up-the-company-computer.md` says how). On a Mac: the owner boots it out of launchd with the label `remove` prints, then moves its plist out of `~/Library/LaunchAgents`. Read back: `status` says the daemon is not running.
2. **The people's stored logins.** `python3 <g> logins --home <home> --remove-all` clears every person's lark-cli folder under `<home>/logins/` (only folders that carry the Gate bot's mark; it refuses while the daemon runs). Each person may also revoke the app in Lark's Account Security Center, App authorization management.
3. **The Chief's side** (`my-second-brain`'s `references/add-a-gate-bot.md`, section 5): `registry.py remove-machine --name "<Name>"` dates the row; the app comes out of its group; the app is taken off the registry Base, the Operations Base and every wiki folder (`org.py unshare-app`, one `--wiki-folder` per line of the row's `Wiki folders` cell); the App Secret is reset in the developer console, then the app is disabled. From the moment the row is dated, a press on any of its old cards writes nothing, and the daemon, if it still ran, repaints every waiting card "removed" and parks.
4. **The key and the home.** Removing the key item and the home folder destroys the App Secret's only copy on this computer and the bot's ledger (which writes it made, for Undo) and its card store. Do it only on the owner's word, after step 3, and only when nothing in the ledger is still wanted: the owner removes the key item with the key store's own delete (on a Mac, Keychain Access; on the company computer, the fixed key script's remove), and the home folder last.

## One person leaves, the bot stays

Mark them Left on the Staff Roster first: from the next read (at most a minute, and fresh before any press) the bot refuses their messages and their presses. Then, with the daemon stopped, `python3 <g> logins --home <home> --remove <their folder name>` (the names `logins` lists) clears their stored login. Their open cards expire on their own (24 hours for their own, 7 days for an approval).
