# The Remote Port

The Chief's own Claude Code Session, reached from their Lark private chat while they are away from the computer. Install it with `references/add-a-remote-port.md`; this file says how it is built and where its edges are.

## Files

| File | What it is |
|---|---|
| `remote_port.py` | the install side: configure, pair, prepare-schedule, check, status, remove. Writes files, prints the lines that load things, loads nothing. |
| `daemon/remote-port.mjs` | the daemon launchd keeps alive: the two event streams, the sender gate, the 「看」 reaction, the queue, the catch-up, the logins, the ticker |
| `daemon/gate-hook.mjs` | the gate: a Claude Code PreToolUse hook, installed only in the Remote Port's own runs through `--settings` |
| `daemon/gate-patterns.json` | the gate's pattern list, one numbered entry per kind; the hook and the tests both read it |
| `daemon/claude-run.mjs` | the Remote Port's cage: its ten pinned tools and `acceptEdits`, bound into the shared run |
| `daemon/cards.mjs` | the card: pinned, fingerprinted, single use, run by the program on the Chief's press |
| `daemon/executor.mjs` | runs a pressed command byte for byte and reads it back by kind |
| `daemon/system-prompt.md` | the rules appended to every run's system prompt |
| `../shared/claude-run.mjs` | one `claude -p` run, shared with the Watcher: the cage check against the pinned list it is given, the watchdog |
| `../shared/material.mjs` | what the Chief sent, turned into material: their words, and everything else wrapped as material (the prompt itself is built in `remote-port.mjs`) |
| `../shared/logins.mjs` | the Claude and Lark login checks and probes (the words that tell the Chief are in `remote-port.mjs`) |
| `../shared/lark.mjs` | every Lark call, as the daemon's own app; each send names its recipient (here, the Chief's private chat) |
| `../shared/util.mjs` | the state file writes, the clock, the log, the clean env (never a key variable) |
| `../shared/claude-route.mjs`, `claude-route.json`, `claude_route.py` | the API key switch: which Claude login this computer runs on, the init check, the cost file; `claude_route.py` is the switch itself (`status`, `on`, `off`) |

The files in `../shared/` are the code the Remote Port shares with the Watcher. The daemon imports them as `#shared/<file>`: `scripts/package.json` maps that to `scripts/shared/` here, and `prepare-schedule` copies them into `<home>/code/shared/` with a `package.json` that maps it there, so the same import works in both places.

The daemon is Node with no npm dependency. Parts of it are ported, with attribution in each file, from `breakthrough-edu/claude-code-chat-bridge` (MIT): the hardened `claude -p` run, the watchdog, the approval store, the consumer handling. Nothing is imported from that repo.

## How one message goes

1. A line arrives on `im.message.receive_v1`. Deduped on `message_id` against the ledger on disk.
2. The sender gate: a private chat, the pinned chat, the pinned Chief, a user. Anything else is dropped without a word and logged by id.
3. Lark's 「看」 reaction (GLANCE: a small peeking face on the Chief's message) at once, then the job is queued (one at a time; a sixth waiting message is refused with a plain line).
4. Before the run: the vault opens (Full Disk Access), the Claude route (nothing would put the run on the login the API key switch does not name: the Chief's own Claude settings, the gate settings, the key's Keychain item; anything wrong pauses the queue with their messages kept, until `check` passes), Claude's login (local check; the real probe only when it fails, twice a minute apart before calling it expired), their Lark login.
5. The run: `claude -p` in the vault with `--tools` pinned to ten (`Bash, Read, Edit, Write, Glob, Grep, NotebookEdit, WebFetch, WebSearch, Skill`), `--permission-mode acceptEdits`, `--strict-mcp-config` with no MCP server, `--settings <home>/claude-settings.json` (the gate and the sandbox), `--setting-sources user`, and the rules in `system-prompt.md`. Never `--bare`.
6. The cage check on `system/init`: no tool beyond the pinned ones, `acceptEdits`, no MCP, and the route Claude Code names there (`apiKeySource`: `none` for the subscription login, `apiKeyHelper` for the company's key) is the one the API key switch asks for. A wrong route stops the run before the model is asked anything (ROUTE BREACH: the message goes back in the queue and the queue pauses until `check` passes); a refused key ends the run at its first 401 retry instead of ten. Anything more than the pinned tools stops the run before it acts (CAGE BREACH). A pinned tool that did not load only narrows the session: it is logged (`run.cage-narrow`) and the job runs on, because fewer tools is less reach, never more. `check` runs the same cage with the daemon's own arguments, so an install sees a Claude Code change before the first phone message.
7. After the run, the gate check: every Bash call and every WebFetch call in the stream must have a line in `hook-seen.jsonl`. A missing one is a GATE BREACH: no cards, and the Remote Port pauses until `check` passes. One kind is left out, because it never ran: a call Claude Code refused itself before any hook, whose result is an error that is wholly one `<tool_use_error>` block (for example a standalone `sleep 90`). It is logged as `job.bash-never-ran`. A call with an ordinary result and no hook line is still a breach.
8. Cards for every held command the stream proves, one card listing all the addresses the gate held, and cards for every draft in `<vault>/.remote-port-outbox/`: at most five cards in one run, all kinds together; the sixth and later are not made and the Chief is told how many. A wanted change to an instruction file, proven the same way, becomes a note the program writes into `<vault>/00_Inbox/`. Then the reply: the full text after the last tool result, the program's own audit line under it (below), sent as the bot and read back.
9. The answer ends the job. If `claude` is still alive 15 seconds after its result (`AFTER_RESULT_GRACE_MS`; the Chief's own Stop-time hooks run in the first seconds after the final text), its process group is killed (`run.after-result-kill`), so the queue never waits on it. With background shells refused in the gate, this is a backstop only. `/stop` kills the process group whenever `claude` is alive, result seen or not, says 「照你说的停了。」 and frees the queue.

## The gate

Held (a card, run only on the Chief's press, by the program, byte for byte, in the folder the hook recorded):

1. A message to anyone. The model has no messaging path at all, the Chief's own chat included: what it wants to send them goes into the outbox and the program sends it as the bot.
2. Deleting.
3. Changing who can see something.
4. Publishing.
5. Named money commands and money hosts.
6. Reaching outside, asked plainly: `curl --json` and curl's other schemes (`gopher://`, `dict://`, `ftp://` and the rest), DNS and network lookups of a name (`nslookup`, `dig`, `host`, `ping`, `whois` and the like), `open` with an address, `git clone`, `fetch`, `pull` or `remote add` with an address, installing a package from an address (`npm install https://…`, `pip install -i …`, `brew tap`, `cargo install --git`), `gh api` with fields.
7. Running outside the gate: any `osascript`, `crontab` (except `-l`), and a lark-cli call under another login (`--profile` other than the Chief's, or `LARKSUITE_CLI_…` set in front of it).

Families 6 and 7 stop a model that asks plainly, which is what a misled model usually does. They are not a wall against one working to hide; the sandbox (below) is that wall for the network and for files outside the vault, and Lark is the one host it must leave open.

A pressed card runs as `/bin/zsh -f -c <command>`: `-f` reads none of the Chief's startup files, and the env is already the program's own clean env, PATH included, so nothing planted in a startup file runs with a pressed card. A `~/.zshenv` cannot be planted from the phone either: the file rules refuse a write to it, and inside the sandbox no Bash command may write outside the vault, the inbox and the scratch folder. A pressed card runs outside the sandbox, on purpose: it is the program running the command the Chief pressed, shown in full on the card.

Plus any HTTP write to a host that is not this computer, any `ssh` that carries a command to run on the other computer (it runs where the gate cannot see), and `nc`, `ncat`, `telnet` or `socat` naming another host. The same tools are held behind a runner (`npx`, `bunx`, `pnpm dlx`, `yarn dlx`, `npm exec`). Lark verbs that notify another person count as messages: attendees, assignees and followers, urgent pings, comments and replies, meeting invites, form submissions and approval actions. Deleting includes `rsync --delete`, inline deletes in any `-e` language, `truncate`, and the git verbs that throw work away: `reset --hard`, `branch -D`, `stash drop` or `clear`, `checkout --` (or `-f`, or `.`), `switch -f`, and `restore` unless it only unstages (`restore --staged`).

A command word is found wherever the shell would run it: after `;`, `&&`, a pipe or `$(`, after variables set in front of it (`LANG=C rm x`), and after a wrapper (`sudo`, `env`, `timeout`, `eval`, `nice`, `nohup`, `caffeinate`, `arch`, `script`, `xargs`, `npx` and the other runners). Each command is also checked in a second, tidied copy: a backslash before a letter dropped (`\rm`, `r\m`), an empty quote pair dropped (`r''m`), a single quoted word unwrapped (`"rm" x`). The tidied copy is only for matching; the card shows and runs the command as written. `grep "rm" notes` and `echo 'rm'` still pass, because `rm` there is not in a command position.

A help flag passes: `lark-cli im +messages-send --help` prints the syntax and sends nothing. It passes only for the CLIs that read every flag before they act (`lark-cli`, `git`, `gh`, `npm`, `pnpm`, `yarn`, `stripe`, `vercel`, `netlify`, `wrangler`, `firebase`, `gws`, `himalaya`), and only in one plain command (an output pipe into `head`, `grep` and the like is fine) with no quote, `$` or backslash, the flag before any `--` and not right after another flag. Elsewhere a help flag changes nothing: BSD tools stop reading options at the first file name, so `rm notes --help` deletes `notes`, and `--text --help` sends the text `--help`.

**Files** (the hook also watches `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `Read`, `Glob` and `Grep`, with every symlink followed to the real file):

- The file tools write only inside the vault, the job's inbox and the scratch folder `<home>/scratch`. The outbox is inside the vault.
- Instruction files are never written from the phone: `CLAUDE.md` and `AGENTS.md` at any level, anything under a `.claude` folder, a skill (a folder holding `SKILL.md`, or one `~/.claude/skills/` links to), the auto-memory folder (it is often a symlink into the vault: the real folder is what counts), `.mcp.json`. The refusal answers `RULE-NOTE-<id>` and keeps the exact text; after the run, if the stream proves the call, the program writes `00_Inbox/Remote-Port-proposal-<date>-<id>.md` with the target path and the text in a fence it cannot close, and the reply says so. Nothing is applied.
- Files that run outside the gate are never written: shell startup files (`.zshenv`, `.zshrc`, `.bashrc` and the rest), `.envrc`, `.gitconfig`, `.npmrc`, `.curlrc`, a git hook or `.git/config`, anything in `~/.ssh`, and the programs the Remote Port itself runs. A Bash command naming one of these that does more than read it is refused too (`W4-locked-file`), plain-asking only.
- Keys and other apps' data are never opened by the file tools: `~/.ssh`, `~/.gnupg`, cloud CLI logins (`.aws`, `gcloud`, `gh`, `.kube`, `.docker` and more), lark-cli's own folders, Claude's credentials, the Keychains folder, browser profiles, Messages, Mail, Safari, 1Password, Telegram, Slack. A `Glob` or `Grep` from a folder above them (your home folder) is refused; search a narrower folder. `configure --private-folder <folder>` adds folders the Chief never needs from the phone (the question 「哪个夹从来不必在手机上用」).

**Addresses**: WebSearch is free. WebFetch, and a plain GET by `curl`, `wget`, `http` (HTTPie) or `xh` whose one address the program can read off the command, open an address without a card only when the Chief typed or pasted it in this conversation (exact match; a trailing slash aside), when they pressed the address card for it in this conversation, or when its host is on the reading list from `configure --reading-list` (empty by default). Anything else is refused in the run with `WEB-HELD-<id>`; after the run one card lists every address the stream proves it wanted, each shown in full, the long ones and the ones carrying an unreadable string marked. One press allows them all for this conversation (the stated exception to one action per card), runs nothing, and tells the model next turn; WebFetch may then open exactly those. Not curl: the sandbox lets Bash reach only Lark and the reading list, so a `curl` to any other host, given or pressed, is refused in the gate (`W5-box-fetch`) with the words "open it with WebFetch", never offered as a card that could not run. Local hosts (`localhost`, `127.0.0.1`, `[::1]`) pass the gate; inside the sandbox Bash reaches them only if the box lets it. A fetcher command whose address cannot be read for sure (a variable or `$(...)`, several addresses, a bare host with no scheme, `-K`/`-i` files, `--url-query`, HTTPie query items) is held as a family 6 card instead. A write (`-d`, `-X POST` and the rest) is a family 1 card. `/new` clears the list. Exact, not same-site: a page that turned the model must not be able to send it to `<that site>/<their data>`.

**Cards**: the title and the top of a card are the program's (the kind, the exact command, where it runs, the files it reads); Claude's own sentence comes last, labelled unchecked. A file the command reads (`@file`, `$(cat file)`, `< file`, a script handed to an interpreter, `./script`, `source`, `--file`) is shown whole on the card and its sha256 pinned; the press re-reads it and refuses if it changed (or if a file that was absent now exists). A file too long or not text to read on a phone means no card: 「回电脑做」. A held command over 600 characters gets no card either. Links in every reply and card show their full address. Once outside text has come into the conversation (a forward, a web page, a search, a Lark read), every card says so until `/new`; the label changes words only and switches no tool off.

**The audit line**: under every reply the program writes one line from the stream, the hook's log and a before and after scan of the vault: sites opened (WebFetch and addresses in Bash commands), searches, Lark writes by kind, vault files changed, cards waiting, and whether the conversation has read outside text. Never from the model. The local log keeps counts only (`job.audit`).

Refused outright, no card: a write to Claude's settings or hooks, the Remote Port's own home, `~/Library/LaunchAgents` or lark-cli's config; Keychain reads and writes; `launchctl`; `lark-cli config remove`; `lark-cli auth logout`; anything naming `disableAllHooks`; starting another agent; any Bash call with `run_in_background` (the model is told to run it in the foreground: a one-message job ends with its answer, and a shell left behind would outlive the job and its watchdog). The daemon refuses to run at all when `disableAllHooks` is set.

## The sandbox

Every Bash command of a Remote Port run runs inside Claude Code's own sandbox. The sandbox is on in every install, by design: there is no setting that turns it off. `prepare-schedule` writes it into `<home>/claude-settings.json`, beside the gate's hook, from the config:

- `enabled`, `failIfUnavailable: true` (no box, no run: `claude` stops at start instead of running unboxed), `allowUnsandboxedCommands: false` (no retry outside the box, whatever the model asks).
- `enableWeakerNetworkIsolation: true`. lark-cli is a Go program and checks Lark's certificate through macOS's trustd service, which the box blocks: without this every lark-cli call fails with `x509: OSStatus -26276`. Claude Code's own documentation calls it "a potential data exfiltration vector through the trustd service". That is the first of the two named gaps below.
- `network.allowedDomains`: the hosts lark-cli calls (`open`, `accounts` and `internal-api-drive-stream` on `larksuite.com` and on `feishu.cn`, and `open.larkoffice.com`, read from lark-cli 1.0.97 itself), plus each reading-list host and its subdomains. Nothing else: no other host, no raw socket, no DNS of its own.
- `filesystem.allowWrite`: the vault, `<home>/inbox` and `<home>/scratch`. The box itself also lets a command write the folder it runs in (the vault, already listed) and a per-user temporary folder of its own; nothing else.
- `filesystem.denyWrite`: inside the vault, the instruction files (`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `SKILL.md`, `.mcp.json`, any `.claude` folder, at any level) and the memory and skill folders `~/.claude` links into the vault.
- `filesystem.denyRead`: the same secrets list the file tools use (`secret_paths` in `gate-patterns.json`), less lark-cli's own folders and the Keychains folder (lark-cli runs inside the box and needs them), plus the private folders.

The box covers Bash only. The file tools, WebFetch and WebSearch run outside it, under the gate's rules above. A pressed card runs outside it too (the executor, above). The daemon refuses to start when its settings have no box or one that may run a command outside it (parked, exit 2, `Next:` run `prepare-schedule` again).

`check` proves the box with one more real run, with the daemon's own arguments and settings: inside it `lark-cli auth status --verify` works, a program fetching `https://example.com` is refused, and a write to a file in the Chief's home folder is refused. It prints "ok: the sandbox holds". It uses a Python fetch and a file in their home folder, not `curl` and a path under the Remote Port's home, because the gate would refuse those first and prove nothing about the box. If the box is not available on the computer, `check` fails with a `Next:` line. A changed reading list, private folder, skill or memory link changes the box, so `check` then asks for `prepare-schedule` again.

The Chief's own `~/.claude/settings.json` is loaded too (`--setting-sources user`), and Claude Code merges sandbox lists across settings files: a sandbox `allowedDomains` or `allowWrite` entry there, or a `WebFetch(domain:…)` allow rule, can widen the box. Keep those out of their own settings; `check` catches a box wide enough to reach example.com or their home folder, not every widening.

**What escapes**, said plainly:

- Claude can always be steered by text it reads: a forward, a pasted note, a web page, a Lark document or a message in a group. No design prevents that.
- Whatever it can read, it can leak, slowly, through any place someone else reads: Lark itself, a site on the reading list, a link the Chief taps, a card they press. The limits here make that slow, narrow and visible, not impossible. A card written ever so clearly cannot make anyone read it.
- What can be said: with the sandbox on, a fooled session cannot message, delete, share, publish, spend, open an address the Chief did not give, or change its own rules without their press on a card that shows what runs, except through two named gaps; whatever else it did, the program tells them the same day. The two gaps:
- The trustd path. `enableWeakerNetworkIsolation` opens macOS's trustd service to every command in the box, so lark-cli can check certificates; in Claude Code's own words it is "a potential data exfiltration vector through the trustd service".
- Lark itself. Bash must reach Lark for lark-cli to work, so a command that hides a lark-cli call (a script run by its name, a verb in a variable) still reaches Lark with the Chief's login: the gate reads only the text, and the box lets Lark through. And whatever is written where others read (a group, a shared document, a Base) can be read by them.
- What the sandbox closes, which the gate alone would leave open: a script or program that fetches an address by itself (it reaches only Lark and the reading list now); a command hiding a write outside the vault, the inbox and the scratch folder (a startup file, a git hook in another repo, another app's folder); Bash reading the keys and app data the file tools may not open (`cat ~/.ssh/...`), and the private folders, whoever names them.
- Still open, not closed by the sandbox: inside the vault, a command that does not say what it does still writes and deletes (vault writes are the point; the audit line counts them). Bash can still read lark-cli's own folders and the Keychains folder, guarded only by the gate's plain-asking markers. `Glob` and `Grep` run outside the box, so a search of the whole vault passes through the private folders (the gate refuses only a search aimed at them). And the Chief's own settings can widen the box (above).
- Damage that is not a named command: overwriting a file with nothing through a redirect, editing a note into nonsense, moving things around. Vault writes are the point; the audit line counts them.
- Lark verbs left open on purpose, because they reach only the Chief or nobody: a calendar event with no attendees, `calendar +update --notify=false`, a task with no assignee or follower, removing an assignee, a group chat created with nobody else in it, reactions, pins, bookmarks and feed shortcuts. A write to a Base or document others can read makes no card; it shows in the audit line. The Chief's own open_id cannot be told apart from anyone else's, so a task assigned to themselves by id is held like any other.
- The three kinds outside the seven: whether something is money, outward or outside the system is the model's judgment, kept as a rule in `CLAUDE.md`, not a lock.
- `node`'s Full Disk Access lets a steered session read, through Bash, every file the box does not deny, not only the vault. What it reads can leave only through Lark, the reading list or the trustd path.

## Read-back after a press

| Kind | Read-back |
|---|---|
| a lark-cli message send | the new `message_id`, then `+messages-mget` finds it, as the Chief |
| a lark-cli `+record-delete` | `+record-get` no longer finds the records |
| `rm` and the like, written plainly | the named paths are gone |
| `git push` | `git ls-remote` shows the local commit |
| anything else | none exists: the card says so plainly and shows the output |

A read-back that does not confirm leaves the card red ("ran, not confirmed") and never offers to run it again. One exception says what it is: a send whose `+messages-mget` is refused for lack of permission is green, "sent, not verified", with the message id and the scopes the Chief's login lacks (`im:message.p2p_msg:get_as_user`, `im:message.group_msg:get_as_user`, `im:message.reactions:read`), and the model is told "sent; not verified for lack of permission", never "not found". The install grants those three to the Chief's login and `check` proves them, by reading its own test message back as the Chief; this card is for a login that lost them later.

Everything on a card follows the Chief's language (`--lang`): the program's own words are translated in the program, the read-back lines included, and the system prompt asks Claude for its `description` (the card's title and explanation) and every draft's `say` in that language. A long command is shown broken at spaces with a trailing ` \`, the shell's own line continuation, so the phone needs no sideways scrolling and the shell still reads the same command; a word longer than a line stays whole. Only the display changes: the draft, its fingerprint and the run keep the command byte for byte. Drafts go into the outbox through the Write tool: a Bash heredoc into the outbox that contains a held command is held itself.

## Edges

- **The sandbox.** The settings hold exactly the block above, and `check` and the daemon refuse to run without it. On every install `check` proves the box itself: it refuses what it should, lets lark-cli through, and is not widened by the daemon's own WebFetch permission.
- **The gate fails closed.** If the PreToolUse hook does not fire for a WebFetch, that WebFetch is a GATE BREACH and the Remote Port pauses; it never runs ungated.
- **Its own event stream.** `event consume` runs with the Secret in its environment and its own config folder, kept apart from any other bot on the same computer.
- **The vault.** The vault in `~/Documents` opens to launchd only with Full Disk Access on the exact `node`; when the grant goes (a `node` upgrade can undo it), the vault probe stops the run and the Chief is told in the chat.
- **A desktop that stays on.** A Remote Port lives on a desktop Mac that never sleeps; `configure` refuses a laptop.
- **The tenant token.** 20 minutes before the app's token runs out (it lives about 2 hours), the daemon stops both consumers, then the bus itself (`event stop --app-id`, because the bus lingers 30 seconds after its last consumer), then starts both on a fresh token. It checks the wall clock every 30 seconds, so a computer that slept past the deadline restarts them as soon as it wakes. A card pressed in the second or two the restart takes is lost: Lark shows the Chief a failure and they press again. A press made while the computer sleeps may run when it wakes, or may be lost; the card still orange once the 「看」 reaction is back means press again, and the single-use claim stops a double run.
- **A listener that will not come up** (the bus failing to start, exit 5) is respawned with backoff for as long as it takes, never parked. After 5 failed starts in a row the Chief gets one plain message for the outage, naming `lark-cli event status` and the log, and one more when it is back.
- **Logging in again** from the phone (lark-cli's device flow) is not part of this release: the login is made again at the computer.
- **The API key switch.** When it is on, each run uses the company's key through the helper and never falls back to the subscription.

## Troubleshooting

- **It does not answer.** `remote_port.py status` first: running, paused (a GATE BREACH, a ROUTE BREACH or a Claude route problem: `check` lifts it) or parked (with its `Next:`). Then the log it names. For the route, `claude_route.py status` says which login this computer is on and what blocks a run.
- **The vault is still readable with Full Disk Access off.** `node` has a second way into `~/Documents`: Privacy & Security, Files and Folders, `node`, Documents. Switching Full Disk Access off is not enough to cut access while Documents is on there. The other way round holds too: either switch alone opens the vault.
- **「Lark 的连线刚重开过」 or 「睡了 N 分钟」.** The catch-up line follows its reason: 「睡了 N 分钟, 回来了。…」 only after a wall-clock gap (a real sleep); after a consumer restart (the token rotation) or a start, 「Lark 的连线刚重开过, 接着做 N 则讯息。」; nothing when nothing was missed.
- **A press made while the computer was off (a restart or a power cut).** It may run when the computer is back, or may be lost. If the card is still orange once the 「看」 reaction is back on a new message, press again; a card never runs twice.
- **A pressed send says "sent, not verified".** The Chief's lark-cli login lacks a read scope (the card names it). The message went out; grant the scopes to read it back next time.

## Tests

```bash
python3 dev/remote-port-accept.py --msb <my-second-brain checkout>
```

Offline: a fake lark-cli, a fake `claude` that runs the real gate hook for every Bash call, a fake Keychain and a fake clock; HOME is a throwaway folder in every test.
