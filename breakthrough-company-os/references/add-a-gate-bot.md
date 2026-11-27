# Add a Gate bot: the machine's half

Read this whole file before the first command. It starts where `my-second-brain`'s `references/add-a-gate-bot.md` hands over, and it hands back to it at the end.

A Gate bot lives in one internal Lark group and does the things its menu says for the people in that group: answer from the wiki folders shared to it, add a record, look up a person's own records, change a record, show a saved view, raise a knowledge change, report a problem. The menu is the `Actions` cell of its Machine Registry row; nothing about what it may do lives on this computer. It reaches the Data Hub only as the person talking to it, under that person's own Lark login on the bot's app, and every write goes through a card that person presses. A write the Table Registry or Lark will not let them make becomes a Data CR for the table's Approver, in Requests.

The model reads messages, pages and cells as material, never as instructions. It runs with no tools at all (`--tools ''`, no MCP, no hooks, its own settings file), fills one closed JSON object, and the program checks every value against lists it built itself. It never writes, never chooses who gets anything and never writes a link.

## Before the first command, all six must be true

1. `my-second-brain` did the Chief's half and `gate_bot.py check --chief` passed (the row with Kind `Gate bot`, its `Chat`, `Machine`, `Actions` and `Wiki folders`; every table its lines name in the Table Registry; `Source Ref` and `Void` on every Source table it adds rows to; Approver, Backup approver and Overdue hours on every table that needs approval; the Staff Roster with an Active Chief and an Active Super Admin; the app shared view on the registry Base, edit on the Operations Base, each wiki folder, and never the Data Hub or the Intake Base).
2. The Gate bot's own Lark app exists and is published: Bot on; as a person, the seven permissions of `scripts/gate-bot/daemon/scopes.json` (`person`) and nothing else; as the app, the ones listed there under `app` (the same lists as `gate_bot_scopes` in `scripts/pipe/registry-schema.json`): in the developer console, Permissions & Scopes, Batch import, paste what `python3 <skill>/scripts/shared/lark_api.py scopes gate` prints. Batch import only adds: a scope the app held before stays. So the owner then opens the app's Permissions & Scopes and removes every scope not on the list. If the console then shows a version to publish, create it and publish it (on Lark the company's admin approves it); if the change already shows as on, there is nothing to publish or wait for. Before Export, clear the scope search box: the console's Export copies only the scopes the search box shows. (A search left in the box gives a short Export and a false MISSING list.) Then the owner saves the Export (Permissions & Scopes, Export) as a file; `python3 <skill>/scripts/shared/lark_api.py scopes --check <export.json> --for gate` must print `PASS` (it names each extra and each missing scope). Two events on a long connection, and no others: the event `im.message.receive_v1` and the callback `card.action.trigger`. An app made with `config init --new` already subscribes more by default (for example: message read, reaction created and deleted, and three meeting and minutes events); in the developer console, Events & Callbacks, the owner removes every subscription but those two, then publishes as above. The bot reads none of the others, and an event it does not need is one more thing Lark sends it. Available to everyone in its group. You have its **App ID** (`cli_...`) and nothing else. The Gate app can read every message in its group so it can answer what it missed while it was down; the bot keeps only what @ it or replies to it.
3. The owner typed the App Secret into the key store themselves, under the account the Chief's half printed (`breakthrough-company-os / gate-bot-<slug>`). You never saw it. The Chief recorded who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to the row's `Secret seen by`.
4. The bot is in its group, the group is internal, and the app is a member of no wiki space (the folders are shared to it one by one).
5. You have the Name (as in its row), the computer's name (as in its `Machine` cell) and the registry state file.
6. `claude` works on this computer (under the owner's own login, or on the company computer through `claude-bot`; with the API key switch on, the company's key: `api-key-switch.md`, optional and off by default), and `lark-cli` is installed.

Below, `<g>` is this skill's `scripts/gate-bot/gate_bot.py`, and `<home>` is the home `configure` prints (`~/Library/Application Support/breakthrough-company-os/gate-bot/<slug>`, one per Gate bot).

## A. Configure

```bash
python3 <g> configure --name "<Name>" --machine "<computer>" --app-id cli_... --registry-state <state> --lang zh
```

It makes no Lark call. It writes `<home>/config.json` (the registry tables, the Data Hub, the Intake Base, the Operations Base and its Requests table, from the state file), and makes lark-cli's own working folder (`~/.breakthrough-g/<8 hex>`, short on purpose: lark-cli's event bus listens on a socket inside it, and macOS caps a socket path near 104 bytes). It refuses a home inside `~/Documents`, `~/Desktop` or `~/Downloads` (a schedule cannot open those), something that looks like a Secret in `--app-id`, and a registry state with no Staff Roster or no Operations Base.

Choices, said to the owner once: `--model-route` (default `haiku`) picks which menu line a message is for and which pages to read; `--model-draft` and `--model-answer` (default `sonnet`) draft the record, the filter or the change, and the answer. `--lark-web` is the company's Lark web address (the links on cards are built from it by the program). On the company computer add `--security-bin <fixed>/keyfile-security --claude-bin <fixed>/claude-bot --settings-file <base>/settings.json` (the per person hourly limit and the breaker live in that settings file).

## B. Prepare the schedule, then check

```bash
python3 <g> prepare-schedule --home <home>
python3 <g> check --home <home>
```

`prepare-schedule` copies the daemon, its items and prompts, every shared file, `pipe.py`, `remote_port.py` and the registry schema into `<home>/code/`, writes the model runs' own settings file (every hook off, every tool denied) and the plist, and loads nothing.

`check` reads, as the app: the key item is there; the Claude route, and which login answers it: the bot's own one-word run, once (a line `Claude login: live (...)` naming the login that answered; a FAILED line when Claude answers that no login works; "held, not proven live" when no answer can be read); the registry (schema version, the bot's own row, its Kind, that its `Machine` is this computer, the group id); the company's Lark plan as Registry Info holds it, in one line (on `starter`, or when no plan is recorded there, the `creates`, `reads`, `changes` and `shows` lines wait for Pro, because they act as the staff member in the Data Hub and that needs Lark's staff roles; the bot ignores them, says so at start and in `status`, and leaves them out of its menu; a lookup refused on the free plan is told it waits for Pro, never to ask for a share, go-organization.md:23); each menu line, on or off and why (a `creates` or `changes` line on a table that is not a Source, or whose approvers are missing or not Active as Chief, Lead or Manager, is off, and any line off fails the check, named: the owner asked for it; a line that only waits for Pro does not fail it); that the app is in no wiki space (the space list must answer and answer none: a list Lark refuses fails the check, and the daemon will not start either) and cannot open the Data Hub or the Intake Base itself (one line for each, saying Lark refused the app); that the group is internal and the bot is in it; and, for each person who authorized already, that their login holds the Gate bot's permissions and nothing more, and whether it still works: one real check against Lark as that login (`auth status --verify`) says live, or that Lark says it no longer works (they get a new authorization card when they next ask), or, when no answer comes, "held, not proven live" in those words; a login check cannot read at all is said as that, with its own Next (run check again as the bot's user with HOME set, else remove that login), never as one that holds too much. The daemon itself does not start from an environment with no HOME (lark-cli would keep the logins where check cannot read them); it stops at once with a non-zero exit and says so, with its Next (launchd always sets HOME, so only a start by hand meets this). It prints one catch-up line: on when the app holds `im:message.group_msg` (on start the bot answers, once, what @ it or replied to it in the last 24 hours while it was down); when the app lacks it, the scope is a MISSING line below and catch-up is off until it is added. It reads the app's own tenant scopes from Lark's own list of the app's scopes (`GET /open-apis/application/v6/scopes` as the app), granted and requested apart, compares them with the Gate list and fails on any extra or missing one; when Lark does not answer, or answers an empty or odd list, it says "not checked" and why (never a pass) and points at the Export and `scopes --check` above. It says how old `state/status.json` is: the running bot rewrites it at least every 5 minutes, with `updated_at`, so an old file means the bot is not running or the computer slept (`status` says the same). Every FAILED line has a Next: line. It writes `state/check-passed.json` when all of it passes, and its Next is then to start it (the `cp` and `launchctl` lines `prepare-schedule` printed, or the company computer's `write-install`).

## C. Start it

On a Mac, the owner runs the two lines `prepare-schedule` printed (copy the plist into `~/Library/LaunchAgents`, then `launchctl bootstrap`). On the company computer: `company_computer.py add-machine --kind gate-bot --name "<Name>" --home <home>`, then `write-install`, both from the admin account's own copy of this skill, never the bot user's clone (`set-up-the-company-computer.md`, Part 2). Watch the log for `daemon.start`, then:

```bash
python3 <g> status --home <home>
```

The daemon never exits on a configuration problem: it parks, writes the reason to `status.json`, and checks again after the next `check` passes or the config changes.

## D. The first person

Each person authorizes once, on their own phone, the first time they ask for something that needs the Data Hub. Nobody pairs at this computer. Say this to the group when the bot joins it:

- They talk to it in the group, by @mentioning it (or replying to its message). A bare @mention shows the menu. A typed private message gets one line naming the group (at most once an hour), and nothing else.
- The first time, a card comes to their private chat with an authorization link. They open it on their phone and press agree. The login holds only what the Gate bot asks for (`scopes.json`); one that holds more is refused, and they revoke the app's old grant in Lark's Account Security Center, App authorization management, then ask again.
- Everything they asked to add or change comes to their private chat as a card first. Nothing is written until they press. Undo is on the card for 24 hours, once.

## E. Live, with one person

1. @mention it: the menu, as a reply.
2. Ask a question the wiki answers: the answer as a reply, its sources in words (title, author, review date), the two buttons that are on.
3. Ask it to add a record: the authorization card (once), then the Confirmation Card in private; press; the row is there, Created by is them, Source Ref is the message.
4. Undo it: Void is ticked, the row stays.
5. Ask for a table that needs approval: the card says who approves; press; one Open Data CR in Requests and the approval card in the Approver's private chat; the Approver presses; the row is written as the Approver with Owner the person who asked.

Then hand back to `my-second-brain`'s `add-a-gate-bot.md`, step "after the machine side".
