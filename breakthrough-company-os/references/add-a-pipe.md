# Add a Pipe: the Pipe's half

Read this whole file before the first command. It starts where `my-second-brain`'s `references/add-a-pipe.md` hands over, and it hands back to it at the end.

**Where it runs.** A Pipe starts on the Chief's own computer, under the Chief's own macOS account. When the company has a company computer, the Pipe moves onto it once, as the bot user, with its key in a key file and its schedule a LaunchDaemon: follow [move-a-machine.md](move-a-machine.md) for that, not this file's part E.

## Before the first command, all five must be true

1. `my-second-brain` did the Chief's half and its last line read `PASS`: the Machine Registry row for this Pipe exists (`register-machine`), the Mirror carries the four receipt columns (`stamp-mirror-table`), the Mirror's Table Registry row names this Pipe (`register-table --pipe`), and the app was given the two Bases (`share-to-app`: Data Hub `edit`, registry `view`).
2. The Pipe's own Lark app exists, bot capability on, a version published, and the owner has its **App ID** (`cli_...`). Its App Secret stays in the developer console until step A.
3. You know the Pipe's **Name**, exactly as the Machine Registry row has it (`<software> pipe`).
4. You know the route: `manual-export` (the owner exports a file by hand), `auto-export` (the software saves an export into a folder on a schedule), or `api` (v1: another Lark Base, read whole with that Base's own app every run, so a record removed there is marked in its Sync Note, never removed here). Anything else: [pipe-routes.md](pipe-routes.md), and stop.
5. You have one real export (or the source table) open with the owner, to settle the mapping.

A Pipe never calls Claude, so the API key switch (`api-key-switch.md`) does not touch it.

Below, `<pipe>` is this skill's `scripts/pipe/pipe.py`, `<state>` is the registry state file `my-second-brain` uses, and `<slug>` is the Name in lower case with every run of other characters turned into one hyphen (`Xero pipe` is `xero-pipe`); a Name with a character that drops out, Chinese for one, also gets a short hash of the whole Name (`账本 pipe` is `pipe-79ec49`), so two Pipes named in Chinese never share a Keychain item.

## A. The key, typed by the owner

The owner opens Terminal and types this line themselves; `security` then asks for the password, and the owner pastes the App Secret there. It never goes on the command line, into a file, or into this chat.

```bash
security add-generic-password -U -s breakthrough-company-os -a pipe-<slug> -w
```

Right after the Secret is typed, the Chief records who typed it, so a leaving person's list knows which apps to reset: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person me` (`--person ou_...` when someone else typed it). It adds them to the row's `Secret seen by` and reads the row back.

Route `api` only: the source Base's app gets its own item, `-a pipe-<slug>-source`, typed the same way.

The account is not a guess: the Machine Registry row's `Key location`, written by `register-machine`, names it exactly, from the same rule this Pipe reads its key by (the registry schema's `pipe_keychain`). Copy it from that row.

## B. The mapping, settled with the owner

Read the export's header row together. Settle, in the owner's words:

- **Source Ref**: the column holding the software's own number for a record (invoice number, order number). One per record, never blank. Rows are matched on it; nothing else is.
- **Each column to copy**: `<export column>=<Mirror column>`. The Mirror column must already exist (the Pipe never makes one) and must not be a receipt column.
- **Dates**: for every date column whose text is not ISO, its format, `<Mirror column>=<format>` (`Invoice Date=%d/%m/%Y`). Ask the owner which day `03/11/2026` is; never guess day-first or month-first.

## C. Configure and check

```bash
python3 <pipe> configure --name "<Name>" --registry-state <state> --table-id <Mirror tbl> \
    --route manual-export --app-id cli_... --schedule-minutes 60 \
    --source-ref "<export column>" --column "<export column>=<Mirror column>" \
    --date-format "<Mirror column>=<format>"
python3 <pipe> check --home "<home printed by configure>"
```

`configure` makes no Lark call. It prints the Pipe's home (`~/Library/Application Support/breakthrough-company-os/pipes/<slug>`) and, for a file route, the drop folder `~/Breakthrough Pipes/<Name>/Drop exports here/`. Route `api` adds `--source-base`, `--source-table` and `--source-app-id`.

`check` must print `CHECKED:`. Anything else prints `FAILED:` and a `Next:` line: do what the Next line says, then `check` again. Never edit `config.json` by hand to get past a check.

## D. The first copy, by hand

1. The owner drops one export into the drop folder (route `api`: nothing to drop).
2. `python3 <pipe> run --home <home>` prints `COPIED:` with its counts.
3. The owner opens the Mirror in Lark and looks at three rows against the export, `Sync Status` Synced on each.
4. Exit 6 means some rows could not be copied: they are in the Mirror with `Sync Status` Error, and each `Sync Note` says why. Fix it at the source (or the mapping), export again, run again.
5. Run once more with a fresh export of the same records: it must print `UP TO DATE:` and write nothing.

## E. The schedule, prepared, loaded by the owner

```bash
python3 <pipe> prepare-schedule --home <home>
```

It copies the code into `<home>/code`, writes the plist into `<home>`, loads nothing, and prints four lines in order: run once as the schedule will, copy the plist into `~/Library/LaunchAgents`, load it, watch the log. The owner runs them. If this computer has no daily backup yet, the fourth line names `my-second-brain`'s `backup.py prepare-schedule`.

## F. Hand back

Go back to `my-second-brain`'s `references/add-a-pipe.md`, the step after the hand-over: the roster and the machine-installs line come from there.
