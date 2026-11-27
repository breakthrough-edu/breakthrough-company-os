# The Gate bot

One Lark bot per purpose, in one internal group, doing what its Machine Registry row's `Actions` cell says for the people Active on the Staff Roster. Install it with `references/add-a-gate-bot.md`, remove it with `references/remove-a-gate-bot.md`; this file says how it is built and where its edges are.

## Files

| File | What it is |
|---|---|
| `gate_bot.py` | the install side: configure, check (and `check --chief`, the Chief's half read back with the Chief's own login), status, prepare-schedule, logins, remove. Writes files, prints the lines that load things, loads nothing. It takes helpers from `../pipe/pipe.py`, `../remote-port/remote_port.py`, `../shared/registry_rules.py` and `../shared/machine_status.py` by path; every name it takes is listed in its `FROM_` lists, and it stops at once, naming the name, if a file no longer defines one. |
| `daemon/gate-bot.mjs` | the daemon launchd keeps alive: admission, the queue on disk, one model run at a time, the presses, the ticks (card expiry, approvals, the Claude probe, the hourly self-check, the daily login touch, the daily members check), `status.json` (with `updated_at`, rewritten at least every 5 minutes; `since` is when the state began; the company's Lark plan and the lines that wait for Pro) and the heartbeat |
| `daemon/company.mjs` | what the registry says: the bot's row, its menu lines and why one is off, the Table Registry (Role, Approval, Approver, Backup approver, Overdue hours, Data Owner), the Staff Roster, the Brain Registry, the `Wiki folders` cell; read as the app, kept at most a minute, read fresh before any press |
| `daemon/admission.mjs` | who may speak to it, decided before any model sees a word; the per person hourly limit and the Claude breaker |
| `daemon/route.mjs` | the one routing run: the lines that are on, as labels; one label back or none |
| `daemon/items/*.mjs` | the seven items: `answers`, `creates`, `reads`, `changes`, `shows`, `suggests`, `reports` |
| `daemon/approvals.mjs` | the Data CR's life: the Requests row, the approval card, approve (written as the Approver, Owner the speaker), decline, reminder, Backup approver, expiry |
| `daemon/undo.mjs` | Undo of a first level write: the presser, once, inside 24 hours; Void for a create, the old value for a change; a Lark refusal falls back to a Data CR |
| `daemon/filter.mjs` | the closed filter grammar and the columns a draft may fill or a lookup may name |
| `daemon/wiki.mjs` | the index of the folders shared to the app (archived pages skipped), a page's text, the page header my-second-brain's wiki mirror prints |
| `daemon/selfcheck.mjs` | the gates that need no person: the bot's lark-cli folder holds no profile; no wiki space; the app cannot open the Data Hub or the Intake Base; the group is internal and the bot is in it |
| `daemon/model.mjs`, `daemon/prompts/` | one stand-alone model run per kind, the cage, the closed answer shapes |
| `daemon/cards.mjs`, `daemon/words.mjs` | the card store and every card shape; every fixed line in zh and en |
| `daemon/scopes.json` | the person permissions asked at authorization, Lark's own two, the app's, the events, the ones never asked |
| `daemon/mirror-rule.json` | one switch, on by default: a Staff speaker may read a Mirror table only when the Chief ticked the table's `Staff may read` column in the Table Registry; turning it off stops Staff Mirror reads for this Gate bot |

`../shared/` gives the Lark calls and cards (`lark.mjs`, `card-core.mjs`), the model runner and the route switch (`claude-run.mjs`, `claude-route.*`, `logins.mjs`), the person's own Base writes (`person-base.mjs`), the device flow (`pairing.mjs`), the drafting checks (`drafting.mjs`), Requests (`requests.mjs`), the registry reader (`registry.mjs`), the ledger and the heartbeat.

## How one message goes

1. **Admit.** A group message in the bot's own Chat, from a user, that @mentions the bot or replies to its message; new to the ledger (on disk first); its sender Active on the Staff Roster, by Union ID or by this app's open_id in the roster's Person cell; under the hourly limit. Anything else: dropped, or one fixed line (a private message, someone not on the roster, the limit), said once.
2. **Route.** A bare @mention gets the menu (no model). Otherwise one routing run picks a line that is on, or none (the menu again, with a line saying nothing matched).
3. **Do.** Each item reads what it needs: the wiki as the app; the Data Hub as the speaker, under their own login on this app (the first time, an authorization card in their private chat; the job waits for it). The model fills closed fields only; the program checks each one.
4. **Card.** Anything written goes through a card in the speaker's private chat: what the program checked on top, what the model drafted below, marked. Reads and shows go to the private chat too; the group gets one line.
5. **Press.** Only the person the card was sent to, from that chat, on the card as it now is (its fingerprint), once. The registry is read fresh. First level: written as them, read back cell by cell with Created by (or Last modified by), Undo for 24 hours. Second level (the table's Approval covers it, a `when` line, or Lark refused them): one Open Data CR in Requests and an approval card.

## Edges

- The bot writes only its own files under its home. Its app writes only Requests rows; the Data Hub is written only as a person who pressed.
- No row ever reaches a model: reads and shows are rendered by the program. A page reaches the model only as material, and only a page under a shared folder that the routing run picked from the titles.
- Links on cards are built by the program from `--lark-web`. An address the model wrote is shown as code, never as a link.
- A run that comes up with a tool, an MCP server or on the other Claude route is thrown away and the bot pauses (exit 9) until `check` passes.
- Claude down: the menu still works and presses still write; a message that needs the model gets one "received" line and waits.
- The Gate app can read every message in its group (`im:message.group_msg`) so that it can answer what it missed while it was down; the bot keeps only what @ it or replies to it, and drops every other message before it reads the sender or writes anything (counted in `status.json` and in one `msg.ignored` log line an hour, split by kind: not for the bot, the bot's own messages, any other sender; never logged one by one, never a text or a sender). On each start, catch-up answers, once, each message from the last 24 hours that @ the bot or replied to it and is not in the ledger. If the app's live list lacks the scope, `check` names it MISSING and says catch-up is off until it is added; a failed catch-up keeps Lark's code and words in the log, in `status.json` and in `check`.
- Lookups, menus, approvals and logs, as a live test on a paid plan showed them:
  - A lookup's filter is sent in Lark's own grammar (`intersects`, `disjoint`, `empty`, `non_empty`; a number as a number; a select as a set; a day as `ExactDate`), and never on a person, group or link column. Each drafted filter's shape (column names and operators, no value) is logged as `read.drafted`. A filter Lark will not run (800010513) is logged `read.filter-refused`, drafted once more, and refused again it is said plainly with Lark's words. A job that fails every try is answered once (`job.gave-up`), never dropped without a word.
  - A menu button's reply goes to the menu card in the group, or privately when there is no card to reply to; `reply.failed` is always logged with Lark's code.
  - An approval pressed before the approver's login existed is kept and acted on once the login is made (`press.resumed`); the words said after a login promise only what will run.
  - Answers log `answer.picked` (the labels chosen, of how many pages), `answer.ran` (pages read, labels the answer named, whether it answered, and `used=`, the labels of the pages it cited, `none` when it cited none) and `answer.none` with the stage that came up empty. Labels and counts only.
  - A bare @mention is told apart however lark-cli renders it (by its key or by the bot's name). A Mirror line in the menu says every row, and a Staff speaker is not offered a Mirror the Chief has not ticked. The private-message line names the group. The read time is in the Data Hub's own time zone, named, and dates read as plain days. The speaker's own card is repainted when the approver decides, and a Data CR's Link is the record's link.
  - The daemon does not start from an environment with no HOME.
- Answers, time zones and private messages, as a second live test showed them:
  - The answer pick sees each page's folders (`in`) and which pages are folders; a folder it picks brings the pages under it, within the same five. (The live miss: the pick chose the folder node "SOP" and "SOP Menu", and the SOP itself, titled by its goal line, was never read.)
  - The answer run says whether the pages answer (`found`). `answer.ran` and `answer.none` log a kind: `cited`, `said-not-found` or `answered-without-source`. An answer that names no page is never sent as an answer: it gets the plain not-found line. `answer.picked` also logs how many pages a picked folder added.
  - When the Base's time zone cannot be read, the read time is the computer's own zone, the card says so, and `tz.fallback` is logged with why (`empty`, `failed`, `no-login`) and the zone used.
  - Every private message is logged once as `private.limited` (the person's slug, whether the line was told; never the text). The line goes at most once an hour per person.
  - Started with no HOME, the daemon exits at once with code 2 and its FAILED and Next lines (`status` reads it as `exited`); it does not park.
- The decision lines say who pressed: `decision.approve` and `decision.decline` (an Approver's press), `decision.write` (every write recorded, the speaker's own or an Approver's), `decision.undo` (a withdraw) and `cr.raised` carry the presser's open_id (`by=`), the Requests row (`cr=`), its Ref (`ref=`), the table and the record. Ids only, under the log's 80 character rule; admission lines carry no presser.
- Each stored login keeps the person's Union ID and roster name beside its open_id, so `handover.py logins --name` finds it when someone leaves; a login made before that is still listed and found by its open_id. `logins --remove <id>` takes one person's login while the bot runs (the bot drops it from its own list); `--remove-all` refuses until the bot is stopped.
- The daily members check files one System problem per group member who is not Active on the roster, and per Staff member in a group whose bot reads a Management folder. It never removes anyone.
