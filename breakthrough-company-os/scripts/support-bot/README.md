# The Support bot

The bot that takes problem reports from staff and pushes alerts to the Super Admin. It has no model: everything it says is a fixed sentence, and it runs no `claude`. Install it with `references/add-the-support-bot.md`; this file says how it is built and where its edges are.

A company has one Support bot, with its own Lark app (it is a door of its own, and every door has its own app). It reads the registry Base (view) and reads and writes the Operations Base (edit), both as its own app (`org.py share-to-app --kind "Support bot"`). It never reads the Data Hub, never writes the registry, a wiki page or Machine Health, and never deletes a row.

## Files

| File | What it is |
|---|---|
| `support_bot.py` | the install side: configure, check, status, prepare-schedule, remove. Writes files, prints the lines that load things, loads nothing. It takes helpers from `../remote-port/remote_port.py` (listed in `FROM_REMOTE_PORT`; it stops at once, naming the name, if one is gone) and the registry reader from `../shared/registry_rules.py` |
| `daemon/support-bot.mjs` | the daemon launchd keeps alive: the private chat, the Requests scan, the Machine Health scan, the daily digest, the ticker, `status.json` and the heartbeat |
| `daemon/tickets.mjs` | a problem report from a private chat: the card with the person's own words, the press, the Requests row, expiry |
| `daemon/judge.mjs` | every decision, pure: the 80% line, which machines and problems ring, which rows are new, who hears a closed row, the digest, a row's link |
| `daemon/words.mjs` | everything it says, in Chinese and English |

`../shared/` gives the rest (`../shared/README.md`): `lark.mjs` (the app's calls and event streams), `card-core.mjs` (the press, the claim, the repaint), `registry.mjs` (its own row and the Staff Roster), `requests.mjs` (raise one row per Ref, close once), `ledger.mjs` (a message is handled once), `heartbeat.mjs`. `prepare-schedule` copies the daemon, every shared file and `registry-schema.json` into `<home>/code/` with a `package.json` that maps `#shared/*`.

## What it does

1. **A report in a private chat.** Someone writes to the bot. If their Lark account is on the Staff Roster as Active (matched on the roster's Person as this app reads it, or on Union ID when the event carries one), they get a card with their own words, as they wrote them, and Send or Cancel. What they write while the card waits is added to the same card. Only their own press of Send writes the row: Kind `System problem`, Status `Open`, Request their words, Raised by them, Assigned to the Super Admin, Message ID their first message, Ref `ticket:<that message id>`, read back. The card turns green and names who has it. Not pressed in 24 hours, it expires and sends nothing. Someone off the roster, or Left, gets one fixed refusal a day. A group message is never taken. A picture, a file or a voice note gets a one-line answer to use words.
2. **A new System problem.** Every Open `System problem` row nobody was told about yet (a Gate bot's "report a problem", a ticket, an alert) goes to the person it is assigned to (the Super Admin), as one private message per person with the machine it came through, who reported it, and a link to the row. Never the words: those are in the row, or in Lark under its Message ID.
3. **A closed row.** When a row closes (Done, Declined or Expired), the person who asked hears it once: what became of it, their own words cut to 120 characters, and the Outcome. Not for a Data CR (the Gate bot that closes one tells its speaker itself), not for a row with no asker (an alert), not for one the asker closed himself, and not for a row closed before the bot first started.
4. **Machine Health.** For each computer's row, when its beat is fresh (under 15 minutes old, or on the company computer the kit's beat interval plus 5 minutes when that is longer):
    * the weekly quota at 80% or more; extra usage the moment it starts (the heartbeat's Note says so, since the usage reading carries no amount), or at 80% of its monthly cap on a row that still carries the amounts; and with the API key switch on, the key's spend at 80% of its monthly limit. All judged from the numbers on the row and those exact Note words (there is no warning column);
    * each machine in Stopped, except one paused on purpose;
    * each problem in Note, except the heartbeat's own usage warnings (they end "(line N%)" and are judged from the numbers instead).

   Each is raised once as a `System problem` row (Ref `alert:<computer>:<what>`, no Raised by, Assigned to the Super Admin, Link to the computer's Machine Health row) and sent to the Super Admin and the Chief in one message per computer. When the computer stops saying so, the row is closed Done with Outcome "cleared on its own", and nobody is messaged (an all-clear is never pushed). A row whose beat is old is left alone: a computer that is down is judged off the computer, by the Base automation, because this bot dies with the computer it lives on.
5. **The daily digest.** At `digest_at` (default 09:00, local time), each person with Open `Knowledge CR` rows assigned to them gets one message: how many, each page's link, oldest first. Never the words: their Session lists the rows when it opens. A row assigned to nobody goes to the Chief. Once a day; a send that failed is tried again on the next tick that day.

## Its own state

`<home>/state/`: `tickets.json` (the cards; the words only while a card is open, cleared once it is sent, cancelled or expired), `watch.json` (which rows each person was told about, the open alerts and their rows, the digest day), `ledger.json` (message ids handled, never words), `status.json`, `heartbeat.json`, `token.json`. All 0600. The log holds ids, kinds and codes only.

## Edges, said plainly

- Who is on the roster is matched by the Person cell as this app reads it. That the Staff Roster's Person reads back in this app's own open_id space, and that a direct message to that open_id reaches the person, has not been checked on a live tenant: a known limitation (the Gate bot matches people the same way).
- A row's link is the Operations Base's URL with `?table=...&record=...`; that Lark opens the record from it has not been checked on a live tenant: a known limitation. With no URL in the state file, a message names the row by its id instead.
- A message written while the bot was down is read on restart only from chats it already knows (people who wrote to it before). A first message from someone new, sent while it was down, is not seen.
- The usage line is 80% by design; it is not a setting.
- No reminder for a Data CR waiting on an approver: the Gate bot owns that.
