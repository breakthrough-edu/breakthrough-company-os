# The Watcher

Drafts the records people used to retype from a Channel, and writes each one into the Data Hub only when its Confirmer presses a Lark card, under that person's own Base login. Install it with `references/add-a-watcher.md`; this file says how it is built and where its edges are.

## Files

| File | What it is |
|---|---|
| `watcher.py` | the install side: configure, pair, add-watcher, groups, check, status, prepare-schedule, remove, and `preflight` (the registry check the daemon runs). Writes files, prints the lines that load things, loads nothing. It takes helpers from `../pipe/pipe.py` and `../remote-port/remote_port.py` by path; every name it takes is listed in `FROM_PIPE` and `FROM_REMOTE_PORT`, and it stops at once, naming the name, if either file no longer defines one. |
| `daemon/watcher.mjs` | the daemon launchd keeps alive: the three routes, the bursts, one drafting run at a time, the batch times, the presses, the sign-in cards, the ticker, `status.json` and the heartbeat |
| `daemon/sources/whatsapp-desktop.mjs` | route a: WhatsApp Desktop's own database, opened read only; the query itself names the ticked group ids, so no other chat's row is ever read |
| `daemon/sources/lark-chat.mjs` | route d: a message a paired person forwards into the bot's private chat; anyone else's is dropped unread |
| `daemon/sources/intake-table.mjs` | an Intake Table, polled; mapped column to column with no model, and its four receipt columns stamped and read back |
| `daemon/draft.mjs` | the prompt (material, never instructions), the cage (no tools), the answer's shape, the six reasons a field is marked unsure, the second read of a money record |
| `daemon/draft-system.md` | the rules appended to every drafting run |
| `daemon/batch-cards.mjs` | the batch card: one live card per person per Watcher, fingerprints, 「改」 as a form card, 「退回」, 「写入 N 笔」, a money row's own press and its approval card, reminders, the Backup confirmer, expiry |
| `daemon/writer.mjs` | the Watcher's binding of `../shared/person-base.mjs`: profile `watcher-<slug>`, the Data Hub, the stamps Source Ref and Source Note, the five scopes of `scopes.json`. The write itself (a search by `Source Ref` first to adopt a row that already landed, one create under the presser's profile, the read back cell by cell with `Created by`) lives in the shared file |
| `daemon/ledger.mjs` | the Watcher's binding of `../shared/ledger.mjs`: what was read, queued, drafted and written, by id, with its own sections (the WhatsApp watermark, the Intake rows seen, the daily counts); the short context kept for the next burst |
| `../shared/card-core.mjs` | the card mechanics shared with the Remote Port: admitting a press, the claim, the repaint, recovery after a crash |

`../shared/` also gives `util.mjs`, `lark.mjs`, `claude-run.mjs`, `material.mjs`, `logins.mjs`, `heartbeat.mjs` (the ticker's beat) and the API key switch (`claude-route.mjs`, `claude-route.json`, `claude_route.py`; `references/api-key-switch.md`). `prepare-schedule` copies the daemon, the sources, every shared file (`../shared/README.md` lists them), `pipe.py` and `remote_port.py` into `<home>/code/` with a `package.json` that maps `#shared/*`.

## How one message goes

1. **Read.** Route a: the `-wal` file of WhatsApp's database changes (the doorbell), and the reader asks for rows above the watermark in the ticked groups only. A first start sets the watermark to the newest row and drafts nothing older. A row WhatsApp writes with nothing in it (a group event; the album wrapper, type 66, that comes with photos sent together) is skipped with one log line, `wa.skipped type= why=`, and no card line; any other item left out before drafting (a voice note, a photo not downloaded) is listed on the card and logged as `draft.not-read`. Route d: a private message to the bot from a paired person. An Intake Table: polled at each batch time, and every 15 minutes for a Watcher whose batch is `each`.
2. **Settle.** A burst settles after 45 seconds of quiet, or 3 minutes after its first message.
3. **Draft.** One `claude -p` run with `--tools ''`, `--strict-mcp-config`, `--setting-sources project`, `--no-session-persistence`, its own settings file (every hook off, every tool denied), and a run folder of its own that is removed afterwards. The messages go in on stdin as material, a photo or a PDF page as an image block; the table's examples go in as material too, and a draft never comes from them. The `system/init` line must show no tool and no MCP server: anything more is a breach, the run is thrown away and drafting pauses (exit 9) until `check` passes.
4. **Mark.** Every draft is checked by the program, not the model: a field read from an image, a value not found in the message (for a date column: its day and month in any common form, such as 11月25号, 25/11 or 26 Nov, where a month or year the text names must be the value's; a day alone, 25号, only for the month it was sent or the next; or 今天, 明天, 昨天 counted from when the message was sent, in this computer's local time), a value the column cannot hold, a field the model itself said it was unsure of, the same natural key as a row in the table or on a card, the two reads of a money record differing (compared as the cell would hold them: a date column by its day, and by the minute only when the column's display format shows a time; a number column by value, so 2350 and 2350.00 agree; text after trimming), a message edited after it was read. A message that seems to talk to the AI is flagged.
5. **Card.** At the batch time, the Confirmer's one live card. An unpressed card turns grey when the next one comes and its rows move over; 12 rows a card, the rest wait.
6. **Press.** Only the person the card was sent to, in that chat, on the card as it now is (its fingerprint), once (`event_id`). 「写入 N 笔」 writes the rows that do not touch money; a money row writes only from its own 「写入这笔」, and a press by someone other than its approver only proposes it, with an approval card to the approver: reminded at the table's Overdue hours, the same card to the Backup approver at twice that (the first press wins), expired at 7 days with the proposer told, never approved by itself.
7. **Write.** Before each row: the registry still lists this Watcher, and the message has not changed. Then the writer, under the presser's own profile. A row is `written` only if it reads back the same and `Created by` is the presser's own login (its open_id, read at pairing from `auth status`, `identities.user.openId` in lark-cli 1.0.97); otherwise `written, not confirmed`, and the card says why (the columns that differ, or Created by). A person with no login id stored writes nothing until it is read: the daemon reads it from their own login at start, `check` stores it. Three tries a row, then `failed`. A login that has expired writes nothing: the card stays orange and the person gets a sign-in card.

## Edges, said plainly

- Voice notes and videos are not read; a photo WhatsApp has not downloaded is not read; an Intake Table's attachment is not read. The card lists each.
- A link or person column is not drafted in this version.
- The photo itself is not shown inside the card.
- The model sees every ticked group member's words, on the owner's own Claude login (or, with the API key switch on, the company's own key). PDPA applies to that; this is not legal advice.
- Every drafting run is held to the Claude route the API key switch names: a run that comes up on the other login is stopped at its first event and drafting pauses until `check` passes; each run's cost is added to this month's file under `~/Library/Application Support/breakthrough-company-os/claude-cost/`.
- WhatsApp has not approved reading its database. An update can stop route a without notice; until a fix, forwarding into the bot (route d) is the way in.
