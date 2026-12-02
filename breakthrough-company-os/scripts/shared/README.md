# The shared code for machines

What every resident machine of breakthrough-company-os uses, in one folder: the Remote Port, the Watcher, the Gate bot, the Support bot and the Auditor. The person writer, the message ledger and the beat were lifted out of the Watcher, beside the registry reader and the Requests writer. This file is the contract the machines build on: a change to a name or a shape below is a change to every machine.

Each machine's install verb copies every file here, but the ones a person runs (`local_status.py`, `local_code.py`, `dashboard.py`) and `machine_code.py`, which only the skill's own programs use, into `<home>/code/shared/` (its `SHARED_FILES` list; `dev/remote-port-accept.py` fails when a file here is missing from it), with a `package.json` that maps `#shared/*`. A daemon imports `#shared/<file>`; a file here imports only `node:` modules and `./<file>` of this folder, never npm.

## Files

| File | What it is |
|---|---|
| `util.mjs` | JSON files written atomically (0600), the clock, the log, the home's paths, `cleanEnv`, `kitMachineName` (the name the company computer's kit knows a machine by) |
| `lark.mjs` | the machine's own Lark app through lark-cli: one call, the 429 backoff, the event streams, cards; `apiArgs`, `replyData`, `listOf`, `botOpenIdOf`, `larkRefusal` (a missing scope's Next names the one on the app's `shipped` list), `stopBus`; `lark.call-failed` logs Lark's own code and subtype beside lark-cli's exit code |
| `lark_api.py` | the same api rules for the Python verbs: `api_args` (query parameters only through `--params`, a path with `?` or `#` refused before it leaves this computer), `reply_data` and `list_of` (the `{ok, data}` envelope or the bare body), `refusal` (a missing scope, an invalid request, no access, a login fault or Lark being slow, each with Lark's own words and a Next that can work), and `python3 lark_api.py scopes gate\|support\|auditor`, the console's batch import list read from `registry-schema.json`; `login_line` / `relogin_next` (a login remedy is the login's whole line from `logins`, never the missing scopes alone), `scopes --check <export.json> --for <kind>` (an app's Export held to its list, every extra and missing scope named; the case list is `scope_check.cases`), the `refusal` Next naming the scope on the app's list; `publish_rule`, `export_rule` and `filtered_below` read `scope_check` (the publish sentence true on both kinds of tenant, the Export step that clears the search box first, and the share below which an Export with nothing extra, both sides counted, `looks_filtered` and is said in place of the MISSING list) |
| `app_scopes.py` | an app's own scopes as Lark itself lists them, for a machine's `check` (the Auditor, the Gate bot, the Support bot): the app asks `GET /open-apis/application/v6/scopes` through its usual call (`--as bot`), and only `tenant` entries are judged, granted (`grant_status` 1) and requested apart, against the app's list in the schema. A refused, empty or odd answer is "not checked: <why>", never a pass. `lark-cli auth scopes` is not used: it is refused when the app's credentials are passed in from outside, and it only ever answered user scopes. my-second-brain's backup reads the same answer the same way |
| `card-core.mjs` | admitting a press, the claim, the repaint, recovery after a crash |
| `claude-run.mjs` | one `claude -p` run with the cage check and the route check |
| `material.mjs` | what a person sent, wrapped as material, never instructions |
| `logins.mjs` | the machine's own Lark and Claude logins, probed |
| `claude-route.mjs`, `claude-route.json`, `claude_route.py` | the API key switch (`references/api-key-switch.md`) |
| `person-base.mjs` | a person's own Base login, and a row created or changed under it with a read-back |
| `ledger.mjs` | the message ledger with its dedupe, and the short context kept per channel |
| `heartbeat.mjs`, `machine_status.py` | a machine's own beat and status files: written by the daemon, read by the install verbs |
| `lock.mjs` | one daemon per home: the lock the Gate bot, the Watcher, the Support bot and the Auditor take; a stale one is taken over, a live one stops the start non-zero |
| `registry.mjs`, `registry_rules.py` | the company registry, read by a machine as its own app (JS for daemons, Python for install verbs) |
| `requests.mjs` | the Requests table of the Operations Base: raise, close once, the lists |
| `drafting.mjs` | the drafting checks a machine runs on a model's answer: the first JSON object in it, a value found in the message (dates in any common form), a value the column can hold, values compared as the cell holds them, a message that talks to the AI (lifted out of the Watcher's `draft.mjs` unchanged) |
| `local_status.py` | read only, run by a person or a Session, never by a machine: the machines installed on this Mac (its LaunchAgents `com.breakthrough-company-os.*` and `com.my-second-brain.backup`), each asked its own `status`; one line per stopped machine, nothing when all run, exit 0 either way; `--json` for the dashboard. The Chief's Session open runs it |
| `dashboard.py` | read only: one page on `127.0.0.1` (port 8770, `--port`), green running, grey idle (a scheduled machine between runs, with its last good run and next due) or paused, red failed, overdue or down with its reason and last activity. The page asks every 30 seconds while it is open; nothing runs when no page is open, and `Ctrl-C` stops it. It reads this Mac through `local_status.py` and, from a maintenance folder (`./maint dashboard`), each company computer through SSH `bcos-fixed status --json`. It never asks Lark |
| `machine_code.py` | used only by the skill's own machine programs, never copied into a home: each program's code plan (what install writes into `<home>/code` today) written by `install_code` with `<home>/code/.installed.json` (the date and each file's fingerprint), and compared by `code-status` (current, differs, missing, extra, changed by hand); `apply-code` (refuse while busy, `code.new/`, keep `code.previous/` with the plist, settings and config it ran with, regenerate, `launchctl kickstart -k` a loaded daemon, the machine's own check, `--rollback`); each status's one Code line and the one-line warning on other verbs |
| `local_code.py` | read only, run by a person or a Session: every machine on this Mac (`local_status.py`'s finder, then the default homes for a machine stopped with its plist moved out, "not loaded"), each asked its own `code-status`, the backup through my-second-brain's `backup.py`; exit 1 when one is older, with the words "apply the new version to my machines" |
| `pairing.mjs` | a person's own Lark login on the machine's app by the device flow: the profile, the link, the finish, the scope and identity checks, the daily touch |

## person-base.mjs

A person who may press has a lark-cli folder of their own, `<home>/logins/<slug>/`, holding one profile `<prefix>-<slug>` on the machine's app, made by the machine's install verb (`profile add --app-secret-stdin`, the Secret piped from the Keychain, never held here). Every call runs `--as user --profile <prefix>-<slug>` in that folder, with no app id, Secret, token or profile variable in its environment. Lark is the gate: what the person may not do there is refused, and the row fails with Lark's reason.

- `createPersonWriter({ cfg, paths, log, limits, base, profilePrefix, stamps })`: `base` is the Base every call names (default `cfg.data_hub`); `profilePrefix` (default `watcher`); `stamps` the machine's own columns as `[column, row key]`, written on every create from that key of the row, or with a `null` key never written on a create. No stamp is ever taken from the row's own fields or changed unless a change names it. Default `WATCHER_STAMPS`, Source Ref and Source Note. A Gate bot (`gate_source_stamp`): `[['Source Ref', 'ref'], ['Void', null]]`. Source Ref is required. Returns:
  - `write(slug, row, person)` with `row = { id, table_id, table, ref, note?, fields }` and `person.login_open_id`: looks for the Source Ref first and adopts a row already there, else one `+record-batch-create`, then reads the row back cell by cell and checks `Created by` is the person. `{ state: 'written' | 'unconfirmed' | 'failed' | 'retry' | 'login', record, why, adopted }`. No `login_open_id`: `login`, nothing written.
  - `write(slug, row, person, { extra })`: `extra` cells written on the create beside the row's own and read back the same way, only when the table has the column (the Gate bot's Owner on an approved create).
  - `change(slug, { table_id, table, record }, fields, person, { allowStamps, modifiedBy })`: one `+record-batch-update` with only the named cells (never a system column, never a stamp unless in `allowStamps`, e.g. `['Void']` for the Gate bot's undo), then those cells read back. `{ state: 'changed' | 'unconfirmed' | 'failed' | 'retry' | 'login', record, why }`. Never retried blind. An answer of `ok:true` that says `record_not_found` is `failed` (Lark wrote nothing); `modifiedBy: true` also checks `Last modified by` (or `Modified by`) holds the person when Lark gives that column back, and logs `change.no-modified-by` when it does not; a refusal (`91403`, and `800020812`, a change Lark refused for the person's role) comes back with `refused: true` and Lark's `code`, on `write` too, so the caller can turn it into a request.
  - `list(slug, tableId, { conditions, viewId, limit, fields })`: the rows this person may see, at most `limit` (200 at most), with a closed filter (`[[column, op, value]]`, ops from `FILTER_OPS`; any other op is dropped) or a saved view's id. `{ rows: [{ id, fields }], more }`.
  - `findRef(slug, tableId, ref)`, `findKey(slug, tableId, [[column, value]])`, `get(slug, tableId, record)`, `columns(slug, tableId)` (cached an hour), `call(slug, args)`, `cellsFor(row, cols)`, `profileOf(slug)`.
- Also: `userIds(cell)`, the ids in a person cell; `FILTER_OPS`, the operators `list` passes on.
- Also: `personEnv(cfg, paths, slug)`, `loginDir(paths, slug)`, `loginIdOf(authStatusJson)` (the login's own open_id, user identity only), `profileFor(prefix, slug)`, `extraScopesOf(granted, asked, larkOwn)`, `toCell`, `cellText`, `cellMatches`, `recordsIn(answer)` (rows `[{ id, fields }]` whatever lark-cli's shape), `fieldsIn(answer)`, `WriteError`.

The Watcher binds it in `watcher/daemon/writer.mjs`; the Gate bot in `gate-bot/daemon/gate-bot.mjs` (profile prefix `gate`, stamps Source Ref and Void).

## ledger.mjs

The ledger holds ids, states, hashes and record ids, never the words of a message.

- `createLedger(file, { keepMs, liveStates, sections })` (keep 120 days; `queued` and `drafted` never dropped; `sections` are a machine's own top-level objects): `seen(id)`, `get(id)`, `mark(id, fields)` (not saved), `firstSight(id, fields)` (true and saved the first time, false after: the dedupe for an event Lark delivers twice, a hard gate the kit ships with), `written(ref)`, `addWrite({ ref, record, table, by, row })` (saved), `save()`, `raw`.
- `createContext(dir, { keepMs, maxChars })` (three days, 40,000 characters): `add(channel, items)`, `before(channel, ids)`. One 0600 file per channel, never logged.

The Watcher binds it in `watcher/daemon/ledger.mjs` with its sections `wa`, `intake`, `days`.

## heartbeat.mjs and machine_status.py

`<home>/state/heartbeat.json` `{ at, pid, ...counts }` every tick, and `<home>/state/status.json` `{ state, since, pid, reason?, next?, exit_code? }` on a change. Neither leaves the computer, and neither holds message text, a key or a row value. The Machine Health row in Operations is not written by a bot: one row per computer, by that computer's own heartbeat (`company-computer/fixed/heartbeat`), which asks each machine's `status`.

- `createHeartbeat(paths)` (`paths.heartbeat`, `paths.status`): `beat(fields, t)`, `status(state, extra)`.
- `readHeartbeat(file, { staleMs, at })`: `{ ...beat, ageMs, fresh }` or null (stale after 3 minutes).
- Python: `read_status(home)`, `read_beat(home, stale=180)`, `daemon_running(home)` (the lock and a live pid of ours, by the process, not the clock; a pid another user holds is not ours), `kit_machine(security_bin, home, kind)` and `start_words(security_bin, home, kind)` (on the company computer, the kit's name for a machine and its `bcos-fixed resume` line; elsewhere prepare-schedule's lines).

## lock.mjs

`<home>/state/daemon.lock` is `{ pid, at, script }`. `takeLock(file, { script, home, log })` holds it only when all three are true: the pid answers `kill(pid, 0)` with no error (EPERM is another user's process, never ours), `at` is not before this boot (less two minutes for a clock set after the boot), and, where `ps` can say, the pid is node running the same daemon file for the same home. Anything else is stale and is taken over with one log line, `daemon.lock-taken-over pid=<n> why=<why>`. A live lock stops the start: `lockHeld(log, code, reason)` logs `daemon.lock-held`, writes the plain lines to stderr, writes nothing to `status.json` (it belongs to the daemon that holds the home) and exits with `code` (8, `BUSY`), so launchd's KeepAlive, or the Auditor's next calendar run, tries again. A daemon never parks on the lock: launchd lists a parked process as running.

## registry.mjs and registry_rules.py

The same reader twice, run over one set of cases (`dev/fixtures/shared/registry-cases.json`) and compared by `dev/shared-accept.py`, with every rule taken from `registry-schema.json`. A machine reads the registry Base as its own app (view only, `org.py share-to-app`); nothing here writes. A problem is `{ code, exit, why, next }`: exit 2 configuration, 4 schema versions apart.

| JS | Python | What |
|---|---|---|
| `registryFromState(state)` | `registry_from_state(state)` | the Chief's state file to `{ base, tables: { info, table, machine, brain, staff }, dataHub / data_hub, operations: { base, requests, health } }` |
| `checkInfo(rows, schema, { dataHub, who })` | `check_info(rows, schema, data_hub, who)` | Registry Info: one row, this schema version (`schema-older`, `schema-newer`), this Data Hub (`hub`); null when fine |
| `ownRow(rows, { name, kind })` | `own_row(rows, name, kind)` | exactly one row of this Name (spaces and case aside), not removed, of this Kind (`count`, `removed`, `kind`) |
| `parseActions(text, kind, schema, tables)` | `parse_actions(text, kind, schema, tables)` | `{ grants: [{ verb, table?, field?, view?, line }], bad: [{ line, why }] }`, by `verbs_by_kind` and what each `gate_menu` verb takes. A line that does not read, or a verb its Kind may not use, grants nothing and is reported. `tables` is the registered table names: in `changes <Table> (<Field>)` the table is the longest of them the line starts with, and the field everything between the next `(` and the line's final `)`, so `changes Payments (Amount (RM))` is the field `Amount (RM)` (`splitTableField` / `split_table_field`, cases in `registry-schema.json` `line_grammar.bracket_rule.cases`, the one list both halves run). A Support bot, an Auditor or a Remote Port has no Actions |
| `menuOf(grants)` | `menu_of(grants)` | a Gate bot's menu: `{ answers, creates: [table], reads: [table], changes: [{ table, field }], suggests, reports, shows: [{ table, view }] }`; an item with no line is off |
| `staffMember(rows, unionId)` | `staff_member(rows, union_id)` | the one Active Staff Roster row of that Union ID, or null |
| `superAdmins(rows)` | `super_admins(rows)` | Active rows with Super Admin ticked (the contract keeps one) |
| `personOf(row)` | `person_of(row)` | the open_id in the row's Person cell |
| `roleName(cell)` | `role_name(cell)` | a Role cell as its name today: `Founder` (a Base made before the rename) reads as `Chief`, `HOD` as `Lead`, anything else as itself. Every reader of a Role goes through it; nothing writes the old names |
| `readTable(call, base, tableId)` | `read_table(run, base, table_id)` | every row, 200 at a time |
| `planOf(rows, schema)` | `plan_of(rows, schema)` | the company's Lark plan from Registry Info's `Lark plan` cell: `starter`, `pro`, `enterprise`, or `unknown` for a blank, a missing column or anything else; `free` reads as `starter` |
| `freePlan(schema)`, `waitsForPro(plan, schema)` | `free_plan(schema)`, `waits_for_pro(plan, schema)` | `line_grammar.gate_free_plan`: the plans on which the record lines wait for Pro (`starter`, `unknown`), those lines, and whether this plan is one of them |
| `readRegistry({ call, reg, schema, name, kind, dataHub, staff })` | `read_registry(run, reg, schema, name, kind, data_hub, staff)` | `{ ok: true, me, actions, menu, tables, staff, plan }` or `{ ok: false, ...problem }`; a bad Actions line is in `actions.bad`, never a stop |

`call` is the machine's own `lark.call` (shared/lark.mjs); `run(args)` returns lark-cli's data dict, as the machine's own app. Also `textOf`, `first`, `loadSchema` (JS), `text_of`, `first` (Python).

## requests.mjs

The Requests table of the Operations Base, written as the machine's own app. Columns, Kinds and Statuses come from the schema (`operations_tables.requests`). A machine writes which page or row and what kind of problem, with a link, never text quoted from a page or a record; only a person's own words, where they asked in them, go in Request.

- `createRequests({ call, base, tableId, schema, raisedThrough, log, now })`: `raisedThrough` is the machine's Machine Registry Name, required.
  - `raise({ kind, request, ref, raisedBy, assignedTo, link, table, record, change, messageId })`: an Open row with the same `ref` already there is returned as `{ state: 'open', record }`; else one row (Status Open, Raised at now), read back, `{ state: 'raised', record }`. `raisedBy` and `assignedTo` are open_ids.
  - `close(record, { status, outcome, closedBy })`: Done, Declined or Expired, once, with Outcome, Closed at and Closed by, read back; a row already closed is left as it is, `{ state: 'already', status }`. A row is never deleted or reopened.
  - `open({ kind, assignedTo, raisedThrough })`, `byRef(ref)`, `closedSince(ms, { raisedThrough })` (rows closed since a time, for telling the asker).
- `requestsShape(schema)`, `cellTime(ms)` (a date and time cell as epoch milliseconds: text with no zone is read in the Base's zone), `localClock(ms)` (the same instant as words), `RequestError` (`kind`: `bad` before any call, `refused`, `shape`, `readback`).

## pairing.mjs

`createPairing({ cfg, paths, log, prefix, scopes, larkOwn, mark })`: a person's folder `<home>/logins/<slug>/` (marked with `mark`, so removal only ever clears a folder this module made, never a symlink), one profile `<prefix>-<slug>` on the machine's app. `addProfile(slug, secret)` (the Secret on lark-cli's stdin only), `start(slug)` (`{ url, device }`, asking exactly `scopes`), `finish(slug, device, { timeoutMs })`, `status(slug)` (`{ scopes, open_id }`), `problem(status, expectOpenId)` (null, or `scopes`, `extra`, `lack`, `no-id`, `other-person`: a login holding more than `scopes` plus Lark's own `larkOwn` is refused), `touch(slug)` (the daily verified call), `has`, `remove`, `fresh`, `profileOf`. Also `grantedScopes(authStatusJson)` and `PairError`. The Gate bot uses it for every person's authorization; the Watcher's own `pair` verb predates it and is unchanged.

## drafting.mjs

`firstObject(text)`, `foundIn(value, text, { col, sentAts })`, `checkValue(value, col)`, `sameValue(a, b, col)`, `keyOf`, `ymdOf`, `dateFoundIn`, `dateKey`, `showsTime`, `addressesAI(text)`: moved here from the Watcher's `draft.mjs` (which imports and re-exports them, so nothing that imported them there changes) so the Gate bot marks a drafted value by the same rules.

## Tests

`python3 dev/shared-accept.py`: the JS unit checks (`dev/fixtures/shared/unit.mjs`), the Python reader over the same cases and the two compared, then the registry, Requests and the person writer end to end against `dev/fixtures/watcher/fake-lark-cli.py`, and the beat read across languages.
