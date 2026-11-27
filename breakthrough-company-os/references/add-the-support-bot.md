# Add the Support bot

Read this whole file before the first command. The Support bot takes problem reports from staff in a private chat, tells the Super Admin about every new system problem with a link (never the words), tells the person who asked when their request is closed, relays usage and error alerts from Machine Health, and once a day tells each page author how many change requests wait on their pages. It has no model and runs no `claude`. How it is built: `scripts/support-bot/README.md`.

One per company. It lives on the company computer when there is one (`set-up-the-company-computer.md`), or on the Chief's Mac until then.

## 1. Before the first command, all five must be true

1. The company went organization: the registry has its Machine Registry and Staff Roster (`registry.py add-registry staff`), and the Operations Base exists (`org.py add-operations`). The Chief is on the roster as `Chief`, and exactly one Active row has Super Admin ticked (the Chief's own, unless the Chief named a Lead).
2. The Support bot's own Lark app exists and is published, made by the Chief or the Super Admin: Bot on; its permissions exactly the list `support_bot_scopes` in `scripts/pipe/registry-schema.json` and nothing else: in the developer console, Permissions & Scopes, Batch import, paste what `python3 <skill>/scripts/shared/lark_api.py scopes support` prints (send messages as the bot, read private messages sent to it, cards, read and write Base records). Batch import only adds: a scope the app held before stays. So the owner then opens the app's Permissions & Scopes and removes every scope not on the list. If the console then shows a version to publish, create it and publish it (on Lark the company's admin approves it); if the change already shows as on, there is nothing to publish or wait for. Before Export, clear the scope search box: the console's Export copies only the scopes the search box shows. (A search left in the box gives a short Export and a false MISSING list.) Then the owner saves the Export (Permissions & Scopes, Export) as a file; `python3 <skill>/scripts/shared/lark_api.py scopes --check <export.json> --for support` must print `PASS` (it names each extra and each missing scope).
   `check` also compares the app's tenant scopes itself, read from Lark's own list of the app's scopes (`GET /open-apis/application/v6/scopes` as the app); when Lark does not answer it, `check` says "not checked" and why, and never counts that as a pass. Then its two subscriptions, each on its own tab with its own subscription mode set to a long connection: the **event** `im.message.receive_v1` (Events & Callbacks, Event Configuration) and the **callback** `card.action.trigger` (Events & Callbacks, Callback Configuration: in the console it is a Callback, not an event, with a subscription mode of its own); available to everyone on the Staff Roster (it has to reach each of them in a private chat). You have its **App ID** (`cli_...`) and nothing else.
3. The Chief registered it in their Session, with the exact Name you will configure (default `Support bot`):

   ```bash
   python3 registry.py register-machine --state <state> --name "Support bot" --kind "Support bot" --what "<one sentence, in the owner's words>" --key-account "<whose Lark account owns the app>" --machine "<computer>" --app-id cli_...
   ```

   It refuses a second Support bot that is not removed, and writes the Key location from the schema's `support_bot_keychain` rule. The row carries the App ID (`--app-id`) so that removing this machine later can take its app off every Base and wiki folder by reading the row (`org.py unshare-app`); it is an ID, never a Secret, which the command refuses.
4. The Chief shared the registry Base (view) and the Operations Base (edit) with the app, and nothing else:

   ```bash
   python3 org.py share-to-app --state <state> --app-id cli_... --kind "Support bot"
   ```

5. `node` and `lark-cli` are installed on this computer.

Below, `<s>` is this skill's `scripts/support-bot/support_bot.py`, and `<home>` is `~/Library/Application Support/breakthrough-company-os/support-bot`.

## 2. Configure

```bash
python3 <s> configure --machine "<computer>" --app-id cli_... --registry-state <state> --lang zh
```

It makes no Lark call. It writes `<home>/config.json` with the registry and Operations ids (and the Operations Base's URL, for links), makes lark-cli's own short working folder (`~/.breakthrough-s/<8 hex>`; macOS caps the event socket's path near 104 bytes), and reads the Keychain account from `support_bot_keychain`. `--name` if the Machine Registry row is not named `Support bot`; `--digest-at 09:00` for the daily digest's time; `--lang en` for English. On the company computer also `--security-bin /Library/BreakthroughCompanyOS/fixed/keyfile-security` (its keys are files, not Keychain items).

It prints the Terminal line for the App Secret. The owner or the Super Admin types it there, never in a chat:

```bash
security add-generic-password -U -s breakthrough-company-os -a support-bot-support-bot -w
```

Right after the Secret is typed, the Chief records who typed it, so a leaving person's list knows which apps to reset: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person me` (`--person ou_...` when someone else typed it). It adds them to the row's `Secret seen by` and reads the row back.

(The account follows the Name; configure prints the right one. On the company computer the key goes in through the fixed "install a key" script instead.)

## 3. Check

```bash
python3 <s> check --home <home>
```

It reads the key only to fetch the app's own token, then, as the app: Registry Info at this schema version, its own Machine Registry row live and of Kind `Support bot`, the Staff Roster with exactly one Active Super Admin and an Active Chief, and both Operations tables readable with every column the schema names. Each failure says what to do next. It ends with the event and the callback the app must subscribe to.

## 4. Start it

On the company computer, `company_computer.py add-machine --kind support-bot`, run from the admin account's own copy of this skill (never the bot user's clone), installs it (`set-up-the-company-computer.md`, Parts 2 and 4). On the Chief's Mac, until the company computer arrives:

```bash
python3 <s> prepare-schedule --home <home>
```

It copies the code into `<home>/code/`, writes the plist and loads nothing; it prints the two lines the owner runs to start it. Then watch the log for `daemon.start`.

## 5. Try it once, with the Chief watching

1. From a roster member's Lark, write to the bot in a private chat. A card comes back with those words and Send or Cancel. Press Send: the card turns green, a `System problem` row appears in Requests, and the Super Admin gets a message with a link to the row and without the words.
2. The Super Admin closes the row with an Outcome: in their maintenance folder, `./maint close <record> --outcome "<plain words>"` ([super-admin.md](super-admin.md) Part 3, the usual way, and the only one that closes nothing but System problem rows); or, when the Super Admin is the Chief or a Lead with a second brain, from their own Session with my-second-brain's `org.py --profile <p> request-close --state <state> --id <record> --status Done --outcome "<plain words>"`, which closes a Request of any kind. Either way the member hears it, with the Outcome.
3. From an account that is not on the roster, write to the bot: one refusal, no card.

## 6. Say these to the Chief, in their words

- Only people on the Staff Roster can report through it, and only in a private chat; a group message is never taken.
- Nothing is reported until the person presses Send on their own words. The Super Admin sees a link, and reads the words in the Requests row.
- Usage is warned at 80% (the weekly quota, extra usage against its monthly cap, or the API key's monthly limit), to the Super Admin and the Chief, once; the row closes by itself when it clears.
- A computer that is down cannot warn about itself: the off-computer alarm in Machine Health does that (`set-up-the-company-computer.md`, Part 5).
- Page authors get one message a day about change requests waiting on their pages, with links only.

## Did it run, and why not

```bash
python3 <s> status --home <home>
```

It reads the daemon's own `status.json` and beat: running or parked, the reason and the next step, and when it last scanned Requests and Machine Health. A parked bot also tells the Super Admin, once. It parks when its key cannot be read, its Machine Registry row is removed or of another Kind, the registry is at another schema version, or Lark refuses the app three times in a row; it starts again by itself once `check` passes or the config changes.

## Removing it

```bash
python3 <s> remove --home <home>
```

It prints the lines that stop it and the Chief's `registry.py remove-machine --name "Support bot"` (the row is dated, never deleted). The key item stays until the Chief resets the app's Secret in the developer console; the Requests rows it wrote stay.
