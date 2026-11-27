# The Auditor

A scheduled job that walks every brain's wiki subtree, the registry and the Data Hub, and reports what is wrong into Requests in the Operations Base. The walk-through for installing it is `references/add-the-auditor.md`.

## Files

| File | What it is |
|---|---|
| `auditor.py` | the install verbs: `configure`, `check`, `run` (one pass in the foreground), `status`, `prepare-schedule`, `remove` |
| `daemon/auditor.mjs` | one pass: `node auditor.mjs --home <home>`, started by launchd at the configured hours |
| `daemon/wiki.mjs` | the wiki read: the walk from a root, page content, space members (never link sharing: Lark refuses the app that read); the parser for wiki-sync's header and fingerprint line |
| `daemon/checks.mjs` | the program checks as pure functions, the Ref of each finding, and the words of each Request (English and Chinese) |
| `daemon/model.mjs` | the two model checks: batches, prompts with material, the zero-tools run, the answer read against the labels sent |
| `daemon/conflict-system.md`, `daemon/money-system.md` | the model checks' system prompts |

It uses `scripts/shared/` as its README describes: `lark.mjs` (its own app, the 429 backoff; `LarkError.larkCode` tells a refusal from a failure), `registry.mjs`, `requests.mjs`, `claude-run.mjs` and `claude-route.mjs` (the cage and the route), `material.mjs`, `heartbeat.mjs` (status and beat, read by `machine_status.py`). `prepare-schedule` copies them into `<home>/code/shared/`.

## Rules the code holds

- Every Lark call is a read, as the Auditor's own app, except the Requests rows `shared/requests.mjs` writes in Operations.
- `auditor.py check` holds the app's tenant scopes to the Auditor list, read from Lark's own list of the app's scopes (`GET /open-apis/application/v6/scopes` as the app, through `shared/app_scopes.py`). A refused, empty or odd answer is "not checked" with its reason, never a pass.
- A finding's Ref is `auditor:<check>:<scope>:<key>`. A condition check (review date, drift, rows, the Chief's sweep date, ...) is raised while seen and closed Done when a pass that read its whole scope no longer sees it; a person's Declined is never raised again. An event check (missing page, frozen change, the two model checks) is raised once and never closed by the Auditor.
- Request text names a page by its node token and brain, a row by its table and record id; never a title, never a word of a page or row. The model checks' Requests are the program's own words for the kind the model chose from a closed list.
- `<home>/state/auditor.json` holds node tokens, fingerprints, hashes and dates: the baseline for drift, the snapshot of a leaver's subtree, what was raised, and the hashes that decide whether the model checks run again. Never text.
- The log holds ids, codes and counts only (`shared/util.mjs` refuses anything longer).

## Exit codes

The job and `auditor.py`: 0 done · 2 configuration or registration · 3 Lark refused or did not answer · 4 schema versions apart · 8 a pass is running. `auditor.py status` also: 5 not run yet (configured, no pass so far, still inside the 49-hour stale window; the heartbeat lists it as running, as it does a Pipe that has not run). After that window a never-run Auditor is exit 2, NOT STARTED, so a schedule that never fired still shows as stopped. `auditor.py check` also: 7 the API key switch is on and the key is missing.

## Tests

```
python3 dev/auditor-accept.py [--msb <path to your my-second-brain checkout>]
```

Offline, against `dev/fixtures/auditor/` (a fake lark-cli holding the wiki, the registry, the Data Hub and Operations as the Auditor app sees them; a fake model with no tools) and the Watcher's fake Keychain. Page XML is made by my-second-brain's own wiki-sync converter, read from `--msb` (default: a `my-second-brain` checkout beside this repo).
