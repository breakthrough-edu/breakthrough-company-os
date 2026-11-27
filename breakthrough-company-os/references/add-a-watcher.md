# Add a Watcher: the machine's half

Read this whole file before the first command. It starts where `my-second-brain`'s `references/add-a-watcher.md` hands over, and it hands back to it at the end.

A Watcher listens to one Channel, drafts the records people used to retype, and sends a Confirmation Card to that Channel's Confirmer in Lark. Nothing reaches the Data Hub until the Confirmer presses, and then the row is written under the presser's own Base login, read back, and marked written only if every cell matches. One program serves the whole computer: one Watcher app, one home folder, one launchd job, and one entry per Channel inside it.

The drafting model reads messages as material and never as instructions. It runs with no tools at all (`--tools ''`, no MCP, no hooks, its own settings file), and it never writes anything: the program writes, on a press.

## Before the first command, all six must be true

1. `my-second-brain` did the Chief's half: the Machine Registry row exists with Kind `Watcher`, its Confirmer (and Backup confirmer, or none), `creates` lines on stamped Source tables, and a Key location naming `breakthrough-company-os / watcher-<computer slug>`.
2. The Watcher's own Lark app exists and is published: Bot on; as a person, the five Base permissions only; as the app, messages and cards as the bot, private messages to the bot, card updates, Base records; both events (`im.message.receive_v1`, `card.action.trigger`) on a long connection; available to the owner and every Confirmer. You have its **App ID** (`cli_...`) and nothing else.
3. The owner typed the App Secret into the Keychain himself, under the account `register-machine` printed. You never saw it. The Chief recorded who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to the row's `Secret seen by`.
4. You have from the handover: the Name, the Channel, each table's name and Table ID, the natural key of each, two or three real example messages for each, the Confirmer and Backup confirmer, Overdue hours, how often it sends its batch, the vault's path, the registry state file and the computer's name.
5. For a WhatsApp group (route a): this is a Mac, WhatsApp Desktop is installed and signed in with the owner's own number, and he is in the group himself.
6. `claude` works on this computer under the owner's own login (or, with the API key switch on, the company's key: `api-key-switch.md`, optional and off by default), and `lark-cli` is installed.

Below, `<w>` is this skill's `scripts/watcher/watcher.py`, and `<home>` is `~/Library/Application Support/breakthrough-company-os/watcher` (one per computer).

## A. Configure, once per computer

```bash
python3 <w> configure --machine "<computer>" --app-id cli_... --registry-state <state> --owner <his short id> --lang zh
```

It makes no Lark call. It writes `<home>/config.json`, makes lark-cli's own working folder (`~/.breakthrough-w/<8 hex>`, short on purpose: lark-cli's event bus listens on a socket inside it, and macOS caps a socket path near 104 bytes; `--lark-config-dir` picks another), and reads the Keychain account from the registry schema's `watcher_keychain` rule. It refuses a home inside `~/Documents`, `~/Desktop` or `~/Downloads` (a schedule cannot open those), something that looks like a Secret in `--app-id`, and the same model for both reads of a money record.

Two choices it takes, said to the owner once:

- `--model-draft` (default `sonnet`) drafts every row. `--model-check` (default `opus`) reads every money record a second time, from the original message only, and the card shows any field where the two reads differ. The second model must be a different one: a model that misread a figure once tends to misread it the same way twice. Say the cost: the second read runs only on money records, on his own Claude login.
- `--login-app-id` only if the Confirmers should sign in to a different app than the one that sends the cards. Leave it out; it defaults to the same app.

Second Watcher on the same computer: skip A, go to C for its Channel, and to B only for a person who is not paired yet.

## B. Pair each person, at this computer

Each person who presses (the owner, each Confirmer, each Backup confirmer, and the Approver and Backup approver of each table whose new rows need approval) is paired once: `check` refuses a Watcher whose Approver or Backup approver is not paired here. The daemon must not be running while you pair (it holds the bot's messages); `pair` refuses if it is.

```bash
python3 <w> pair --person <short id> --name "<name as they go by>" [--owner]
```

It does two things, in this order:

1. **The private chat.** It prints a six-digit code once lark-cli is listening. The person opens a private chat with the Watcher bot on their phone and sends the code, nothing else. That gives the bot's own view of them (its open_id and the chat where their cards go). The chat answers 「配对好了。Watcher 的卡会发到这里。」
2. **Their own Base login, five permissions only.** It adds a lark-cli profile `watcher-<id>` for them in their own folder under `<home>/logins/<id>/`, on the Watcher app (the Secret goes from the Keychain straight into lark-cli's stdin; it is never on a command line or in a file), then starts a device sign-in for exactly `base:app:read base:table:read base:field:read base:record:read base:record:create`, never a domain, never a message permission. It prints a QR code on this screen. **The person scans it with their own phone and presses agree there**; Lark lets no admin agree for them. The login it gets back must hold the five and nothing else, except Lark's own two that it adds to every user login unasked (`auth:user.id:read`, the person's identity; `offline_access`, the refresh), which are never asked for. One with anything more is refused (exit 7) and not kept. The login must also say whose it is (its own open_id, which proves each written row is theirs: `Created by` is checked against it); a sign-in that does not is refused the same way and not kept. If the app's user permissions in the developer console hold more than the five, the owner takes them back to the five. If the console then shows a version to publish, create it and publish it (on Lark the company's admin approves it); if the change already shows as on, there is nothing to publish or wait for. Then the person pairs again. If they are already only the five, the extras are a grant Lark remembers for that person on this app (live: an old grant's docs and wiki scopes came back on every new login): the person revokes it themselves in Lark's Account Security Center, App authorization management (on the web: `accounts-<region>.larksuite.com/accounts/security/page/apply_authorization/`; the Lark app's own Settings has no such page), then pairs again.

Say this to each person before they scan: their Base login lives on this computer in the Watcher's own folder, only for adding the rows they press, and is checked every day; it is deleted the day they leave.

## C. Add the Channel

Write the spec as a JSON file beside the state file, from the handover, never composed:

```json
{"name": "订单群 watcher", "channel": "订单群", "route": "whatsapp", "groups": ["120363...@g.us"],
 "confirmer": "alex", "backup": "mei", "overdue_hours": 24, "batch": "at 11:00, 17:00", "forward": true,
 "tables": [{"table": "Orders", "table_id": "tbl...", "natural_key": ["DO No"], "examples": ["<a real message>"]},
            {"table": "Payments", "table_id": "tbl...", "natural_key": ["Ref"], "classes": ["money"]}]}
```

- `route`: `whatsapp` (route a), `lark` (forwarded into the bot only), or `intake` (a Lark Form's Intake Table: add `"intake_table": "tbl..."` and `"mapping"` from each form column to a table column; a free-text column that must be split into fields goes in `"split"`: a row with text there goes to the model as one message, like a chat message, and every other row is mapped with no model at all).
- `groups`: for route a, the group ids he ticks from `python3 <w> groups` (it lists group ids and names only; Terminal needs Full Disk Access for that one listing). Only ids ending `@g.us` are accepted: a one-to-one chat is never read.
- `batch`: his words read back as one of `at 11:00, 17:00` · `every 20` (minutes) · `each` (a card as soon as a draft is ready). `add-watcher` prints it back; read that line to him.
- `classes`: `money` (its own press, read twice, the approver writes it), `outward` (anything that leaves the company), `approve` (new rows need the table's Approver).
- `forward`: true on the one Watcher that takes messages forwarded into the bot by a paired person (route d, also the fallback when a WhatsApp update stops route a). A stranger's message to the bot is dropped unread.

```bash
python3 <w> add-watcher --spec <spec.json>
```

It refuses an unpaired Confirmer or Backup confirmer, a Backup confirmer who is the Confirmer, a table without its Table ID, and batch words it cannot read back.

## D. Check, then prepare the schedule

```bash
python3 <w> check
```

`check` must print `CHECKED:`. It proves: the Keychain item exists (existence only, never read), which Claude route this computer is on and that nothing would put a drafting run on the other one (with the API key switch on, also that the key's Keychain item is there, existence only), each Watcher's Machine Registry row (Kind Watcher, no `Removed on`, `creates` lines only, Source tables only, its Confirmer's open_id equal to the one paired here, an Approver for each approval table, and its Backup approver paired here when it names one), each person's login holds the five Base permissions and nothing else but Lark's own two (anything more refuses it, exit 7) and is that person's own (a person paired before the login's id was stored gets it filled here from their own login, with no new scan; a login that is someone else's account is refused, naming `pair`), and WhatsApp Desktop's database has the columns the reader uses (structure only, never a row). Anything else prints `FAILED:` and a `Next:` line: do that, then `check` again. Never edit `config.json` by hand to get past a check.

```bash
python3 <w> prepare-schedule
```

It copies the program into `<home>/code`, writes the drafting runs' settings (every hook off, every tool denied, and the API key switch's helper line when the switch is on), writes the plist in `<home>` with the label `com.breakthrough-company-os.watcher`, loads nothing, and prints the lines in order. The owner runs them:

1. **Full Disk Access for the exact `node` it names** (route a only). WhatsApp Desktop's database sits in a folder macOS guards. Say both costs before he clicks: every other background job that runs this same `node` gets the grant too, and a `node` upgrade can undo it (the Watcher then tells him it cannot read WhatsApp).
2. **Start it**: copy the plist into `~/Library/LaunchAgents` and `launchctl bootstrap` it.
3. **Watch the log** it names for `daemon.start`.

If this computer has no daily backup yet, it names `my-second-brain`'s `backup.py prepare-schedule`: run it in the same breath.

## E. Say these to him, in his words, before the first batch

1. A first start reads from now: what is already in the group is never drafted. (从现在开始读, 旧讯息不补)
2. Nothing is written until someone presses, and it is written in the presser's own name. Waiting never writes. (按了才写, 用按的人的名字写)
3. One live card per person per Watcher. An unpressed card turns grey when the next batch comes, and its rows move onto the new card. 「写入 N 笔」 writes every row that does not touch money; a money row has its own 「写入这笔」. 「改」 opens a small form for one row; 「退回」 drops one row. (一个人一张活的卡)
4. A money row is read twice by two models, and the card shows a field where they differ. If the presser is not the approver, the press only proposes, and the approver gets their own card. At the table's Overdue hours the approver is reminded once; at twice that the same card also goes to the table's Backup approver, and the first press wins, written under the presser's own login; after 7 days the row expires unwritten and the person who pressed is told. It is never approved by itself, and the card never goes to the person who proposed it. A Free plan has no Backup approver: the reminder and the expiry still hold. (钱读两次, 不是批的人按只算提议)
5. Each written row is read back by its record id; a row whose read back does not match says "written, not confirmed", never "written". (读回对得上才算写好)
6. The card is reminded at Overdue hours, goes to the Backup confirmer at twice that, and expires at 7 days with one line saying how many rows and from when. Nothing expired ever reaches the Data Hub. (提醒, 转给后备, 七天过期)
7. A message that seems to talk to the AI is drafted like any other and flagged on the card; nothing it asks is ever done. Voice notes and videos are not read in this version; the card lists them, and photos not downloaded yet. (像在对 AI 说话的讯息会标出来)
8. The Mac is a desktop that never sleeps. After a restart or a power cut it reads nothing until it is running again, then it catches up. WhatsApp quiet for 12 hours: he gets one line to open it. A batch time with nothing to record sends one plain line, so silence means something is dead. (重开机或停电后补读; 没东西也会说一声)
9. Every group member's words go to Claude on his own Claude login. He tells the group (the README names PDPA; this is not legal advice).

## F. Hand back

Go back to `my-second-brain`'s `references/add-a-watcher.md`, section 5, with these eight cells for the machine-installs register:

| Cell | Answer |
|---|---|
| Read | the ticked WhatsApp groups only (the query filters by group id; one-to-one chats and unticked groups are never read), the bot's private chats with paired people, the Intake Tables it is given, the registry `view` |
| Write | new rows only, in `creates` tables only, under the presser's own Base login (five permissions); the Intake Table's four receipt columns as the app; never a change, never a delete, never the Data Hub as the app |
| Identity | messages by group id and stanza id (route a) or `message_id` (route d), Intake rows by record id, presses by `event_id`, cards by id and fingerprint, written rows by `Source Ref` |
| Limits | 12 rows a card, 3 tries a row, 7 days a card, a burst settles after 45 seconds of quiet or 3 minutes, 8 images a draft, one drafting run at a time |
| Stop | `launchctl bootout` plus the plist moved out of `~/Library/LaunchAgents` (survives a reboot) |
| Proof | every written row read back by record id, cell by cell, with `Created by` equal to the presser's login; `status.json` |
| Heartbeat | `<home>/state/heartbeat.json` every 30 seconds, on this computer only |
| Rollback | a written row stays (a Watcher never deletes); the ledger in `<home>/state/ledger.json` names each row's record, Source Ref and presser |

## Did it run, and why not

`python3 <w> status` first: running, paused (a drafting run loaded a tool: run `check`, and a pass lifts it) or parked (a problem only the computer can fix, with its `Next:`), then the last read, draft, card and write, then the log it names. The log holds ids, kinds and counts only, never a message's words or a value read from one.
