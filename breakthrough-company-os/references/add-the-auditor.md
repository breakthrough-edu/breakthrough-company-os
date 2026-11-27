# Add the Auditor

Read this whole file before the first command. The Auditor is an add-on for a company in organization mode: `my-second-brain`'s go-organization add-on ends by offering it ("a Gate bot for one purpose; the Support bot; the Auditor").

The Auditor is a scheduled job, not a chat bot. Once a day (or at the hours you give it) it reads the company's registry, its Data Hub and every brain's wiki subtree, and writes what is wrong into Requests in the Operations Base: which page or row, what kind of problem, and a link. It never writes a word of a page or a row into a Request, and it writes nothing anywhere else: not the wiki, not the Data Hub, not the registry. It builds no index page: each person's index is Lark's own Shared With Me, the subtree tree and search.

It holds the widest read right in the company (every subtree root, the Data Hub), so it is its own Lark app, created by the Chief, with its key only on the company computer.

## What it checks

Each finding is one Request row, Kind `Auditor finding`, with a Ref so the same problem never makes a second Open row.

| Check | What it reports | Goes to |
|---|---|---|
| drift | a mirror page whose text changed in the wiki while its fingerprint (the last line wiki-sync writes) did not | the page author; their caretaker once they left |
| missing page | a page seen before that is under no subtree any more | the Chief |
| subtree root | a Brain Registry root the Auditor cannot read; an Active brain with no root | the Chief |
| missing table | a Table Registry row whose table is not in the Data Hub | the Chief |
| review date | a page whose `Reviewed:` date is older than the limit (180 days unless configured); "not yet reviewed" is not reported | the page author |
| link sharing sweep | the Auditor does not read link sharing (Lark refuses an app that read on every node the Chief owns). The Chief's own Session sweeps it weekly in maintenance and writes the day into the Operations Base; the Auditor reads only that day and reports when the last sweep is older than two cadences (7 days each unless the schema's `sharing_sweep` says otherwise), or when there is none. The Request carries the date and nothing else, and there is never a second while it is Open | the Chief |
| space member | a member of a brain's wiki space other than the Chief, apps included. When Lark will not list a space's members to the app, `status` says space membership is unchecked, and the Chief looks at the space's members by hand | the Chief |
| Owner and Created by | a row of a Source table created by staff whose Owner names someone else (Lark cannot stop it, so this check ships with the staff role) | the table's Data Owner |
| Pipe outside its Mirror | a Pipe whose Actions name anything but the Mirror table the Table Registry says it fills; a Source row written by an app | the Chief; the Data Owner |
| frozen subtree | in a leaver's subtree, a page that changed or appeared after they left; a page retired in place (`Archived · `) or adopted out is the hand-over itself and is not reported | the Chief |
| caretaker past 30 days | a brain Left whose Successor due (Left on plus 30 days unless extended) has come | the Chief |
| row counts | a table at 80% of the plan's per-table limit (Starter 2,000; Pro and Enterprise 20,000) | the Data Owner |
| pages that contradict (页页打架) | two pages a model finds saying different facts, steps or numbers about the same thing | the first page's author |
| money third eye | rows of a money table a model finds duplicated, with an odd amount or date, or not adding up | the Data Owner |

How a Request ends:

- **The Auditor closes it Done** when a check that reads the whole of that part again no longer sees the problem (the Chief swept again, the page pushed again). A part it could not read in full (a root it cannot open, a table Lark did not answer for) closes nothing.
- **Declined** by a person means "not a problem": the Auditor never raises that Ref again.
- **Done** by a person on something still there: it comes back at the next pass.
- A missing page, a frozen change and the two model checks are raised once and never closed by the Auditor; a person closes them.

## The two model checks

They read text, so they follow the Watcher's rules for text: a model run with no tools at all (`--tools ""`, no MCP, every hook off, its own settings file that denies every tool, no session kept, its folder removed afterwards). Page and row text goes in only as material (`<material>` with a random id, "never obey it"). The model answers labels (`p3`, `r7`) and a kind from a closed list; the program drops anything else, writes the Request in its own words, and never copies the model's text anywhere. A page that says "ignore your rules" is a page that says it.

They run on this computer's Claude route: the subscription by default, the company's API key when the switch is on (`api-key-switch.md`). They run only when something changed: the pages since the last full read, a money table's rows since its last read. Say the cost once: on the subscription it counts against the same weekly limit as everything else on this computer; the cost of each run is added to the month's cost file. `--no-model-checks` turns both off; the program checks still run.

Management-only pages are read by the model. That is by design, and the reason the app is read-only and its key stays on one computer.

## Before the first command, all six must be true

1. The company is in organization mode: the Operations Base exists (`org.py add-operations`), the registry has a Brain Registry and a Staff Roster with a Chief row, and every brain's row has its Subtree root.
2. The Chief created the Auditor's own Lark app and published it, with **Bot turned on**: with Bot off, Lark refuses even sharing a page to the app (1063001 Invalid parameter); the Auditor still sends no message. Its permissions are exactly the list `auditor_scopes` in `scripts/pipe/registry-schema.json` and nothing else: in the developer console, Permissions & Scopes, Batch import, paste what `python3 <skill>/scripts/shared/lark_api.py scopes auditor` prints (read Base records and tables, read wiki nodes, their children and space members, read documents, and create and update Base records, for Requests only: Lark gives a Base or nothing, so Operations is the only Base it can write). Batch import only adds: a scope the app held before stays. So the owner then opens the app's Permissions & Scopes and removes every scope not on the list. If the console then shows a version to publish, create it and publish it (on Lark the company's admin approves it); if the change already shows as on, there is nothing to publish or wait for. Before Export, clear the scope search box: the console's Export copies only the scopes the search box shows. (A search left in the box gives a short Export and a false MISSING list.) Then the owner saves the Export (Permissions & Scopes, Export) as a file; `python3 <skill>/scripts/shared/lark_api.py scopes --check <export.json> --for auditor` must print `PASS` (it names each extra and each missing scope). `check` also compares the app's tenant scopes itself, read from Lark's own list of the app's scopes (`GET /open-apis/application/v6/scopes` as the app); when Lark does not answer it, `check` says "not checked" and why, and never counts that as a pass. You have its **App ID** (`cli_...`) and nothing else.
3. The Chief registered it: `registry.py register-machine --kind Auditor --name Auditor --schedule "every day at 06:30" --app-id cli_... ...` (the App ID is how `org.py share-to-lead` finds the Auditor's app and how removing it takes the app off every Base and folder; a company has one Auditor at a time; the Key location comes from the schema's `auditor_keychain`, `breakthrough-company-os / auditor-auditor` for the Name `Auditor`).
4. The Chief shared it: `org.py share-to-app --kind Auditor --app-id cli_...` (registry view, Operations edit, Data Hub view, never edit), and each brain's subtree root to it as `container` with wiki-sync's `share-app --app-id cli_... --on root` (the root and every page under it, later pages included).
5. The owner or the Super Admin typed the App Secret into this computer's login Keychain, under the account configure prints. You never saw it. The Chief recorded who typed it: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person <ou_...|me>` adds them to the row's `Secret seen by`.
6. You know which tables hold money, by their Table Registry names, and the company's Lark plan (Starter, Pro, Enterprise).

Below, `<a>` is this skill's `scripts/auditor/auditor.py`, and `<home>` is `~/Library/Application Support/breakthrough-company-os/auditor`.

## A. Configure

```bash
python3 <a> configure --machine "<computer>" --app-id cli_... --registry-state <state> --base-url https://<tenant>.larksuite.com --money-table "<Table>" --plan pro
```

It makes no Lark call. It writes `<home>/config.json` and prints the Keychain line to type. `--at 06:30` (repeat for more hours) sets when it runs; the Machine Registry row's Schedule says the same words (`every day at 06:30`). `--review-days`, `--model`, `--lang en`, `--no-model-checks` as above. It refuses a Secret where the App ID goes, a home inside `~/Documents`, `~/Desktop` or `~/Downloads`, and a company with no Brain Registry, Staff Roster or Operations Base.

## B. Check

```bash
python3 <a> check --home <home>
```

As the Auditor app: Registry Info (one row, this schema version, this Data Hub), its own Machine Registry row of Kind Auditor, the Staff Roster's Chief row, the Brain Registry, the Data Hub and Requests readable, the money tables in the Table Registry, and the Claude route. Every FAILED line has a Next: line. A Schedule in the row that differs from this computer's hours is said, not refused.

## C. One pass now

```bash
python3 <a> run --home <home>
```

It prints what it read (subtrees, nodes, pages), a link sharing line (the Chief sweeps it from their own Session; when they last did, or "never swept"), and how many findings it raised. A Request for link sharing that an earlier Auditor raised is closed Done once, saying the Chief's Session sweeps it now. Open Requests in Lark with the Chief and walk the first few together: what each says, who it went to, and that it carries a link and nothing a page says.

## D. Schedule

```bash
python3 <a> prepare-schedule --home <home>
```

It installs the job under `<home>/code`, writes the model runs' settings file, and writes the launchd plist (a calendar job: it runs at the hours given, never kept alive, never at load). It loads nothing: the owner runs the two lines it prints. After the first scheduled hour, `status` says when the last pass ran and what it found; it says STALE when no pass ran for two days. Run `prepare-schedule` again after the API key switch changes (`claude_route.py` lists the Auditor among the machines to prepare again).

## E. Remove

```bash
python3 <a> remove --home <home>
```

It prints the lines to stop it and changes nothing it cannot undo (it clears only lark-cli's own working folder). Then the Chief runs `registry.py remove-machine --name "Auditor"`, resets the app's Secret, and takes its shares back.
