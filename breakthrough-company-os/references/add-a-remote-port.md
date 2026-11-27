# Add a Remote Port: the machine's half

Read this whole file before the first command. It starts where `my-second-brain`'s `references/add-a-remote-port.md` hands over, and it hands back to it at the end.

A Remote Port is the owner's own Claude Code Session, reached from his Lark private chat when he is away from this computer. A small program listens as the Remote Port's own Lark app, hands each message he types to `claude` with his vault as the working folder, and sends the answer back. Seven kinds of command are locked behind a card he presses, and from the phone it writes only inside the vault and never changes its own rules.

## Before the first command, all six must be true

1. `my-second-brain` did the Chief's half: the Machine Registry row exists with Kind `Remote Port` (`register-machine`), and its Key location names `breakthrough-company-os / remote-port-<slug>`.
2. The Remote Port's own Lark app exists, made by the owner in the developer console: Bot on, the five permissions only, both events (`im.message.receive_v1`, `card.action.trigger`) on a long connection, available only to him, a version published. You have its **App ID** (`cli_...`) and nothing else.
3. You know the **Name** exactly as the row has it (`Tan 的 Remote Port`), the vault's absolute path, the computer's name as he says it, his own lark-cli profile (`lark_profile:` in `99_Meta/bootstrap-progress.md`), and the registry state file.
4. The vault's `CLAUDE.md` holds the three-kinds marker, `three-kinds-rev: N` inside an HTML comment, with N at least 1 (`configure` refuses otherwise and names `my-second-brain`'s SKILL step 13).
5. This computer is a desktop Mac that never sleeps (a Mac mini, an iMac or a Mac Studio), and the vault lives on it. A laptop is refused: `configure` reads `pmset -g batt` and stops on an internal battery, because a Remote Port that goes quiet whenever a lid closes is not one he can rely on.
6. `claude` works on this computer under his own login (or, with the API key switch on, the company's key: `api-key-switch.md`, optional and off by default), and so does `lark-cli` under his own profile. His login also carries the three scopes the read-back of a pressed send needs: `im:message.p2p_msg:get_as_user`, `im:message.group_msg:get_as_user`, and `im:message.reactions:read` (lark-cli 1.0.97 asks for the last one on every `+messages-mget`, even with `--no-reactions`). `my-second-brain`'s Station 5 logs him in with `--recommend`, which asks for all three. Say the cost before he grants them: the same login lets the Remote Port's Claude read all his chats. `check` proves them (its line "your Lark login can read a message back"). A login that loses them later still sends; the card then says so: sent, not verified, and which scopes are missing.

Below, `<rp>` is this skill's `scripts/remote-port/remote_port.py`.

## A. Configure, then the key, typed by the owner

```bash
python3 <rp> configure --name "<Name>" --vault "<vault>" --app-id cli_... --machine "<computer>" \
    --owner-lark-profile <p> --registry-state <state> --lang zh \
    [--private-folder "<folder>" ...] [--reading-list example.com,docs.example.org]
```

Ask him two questions before running it, in his words, and pass only what he names:

- 「哪个夹从来不必在手机上用?」 (a folder he never needs from the phone). Each answer is one `--private-folder`; the phone's file tools never open it. Keys and other apps' data (`~/.ssh`, cloud logins, browsers, Messages, Mail, Claude's credentials) are closed already; do not ask about those. Say the limit: a search of the whole vault is not kept out of a private folder inside the vault, so a folder outside the vault is the clean case.
- 「有没有网站, 手机上让 Claude 不用问就能开?」 (a reading list). Host names only, comma separated. Default none: any address he did not type or paste in the conversation then waits for one card after the run. Say the cost of each host: a page on it can be opened with anything in its address, so a steered Claude could send data there without a card.

`configure` makes no Lark call. It writes `config.json` into the Remote Port's home (`~/Library/Application Support/breakthrough-company-os/remote-port/<slug>`), makes lark-cli's own working folder (`~/.breakthrough-rp/<8 hex>`), and prints the one line the owner types in Terminal. lark-cli's folder is short on purpose: its event bus listens on a socket inside it, macOS caps a socket path at 104 bytes, and past that the bus dies without a word. `configure` refuses a folder whose socket path would reach 100 bytes; `--lark-config-dir` picks another. `security` then asks for the password, and he pastes the App Secret there. It never goes on a command line, into a file, or into this chat.

```bash
security add-generic-password -U -s breakthrough-company-os -a remote-port-<slug> -w
```

Right after the Secret is typed, the Chief records who typed it, so a leaving person's list knows which apps to reset: `python3 <my-second-brain>/scripts/registry/registry.py --profile <Chief's profile> key-typed --state <state> --machine "<Name>" --person me` (`--person ou_...` when someone else typed it). It adds them to the row's `Secret seen by` and reads the row back.

`--lang zh` gives the cards 照做 and 不要; `--lang en` gives Do it and Don't.

## B. Pair his phone

```bash
python3 <rp> pair --home "<home>"
```

It starts listening, prints a six-digit code once lark-cli says it is listening, and waits up to ten minutes. If lark-cli stops before that, `pair` says so in lark-cli's own words and never shows a code. He opens a private chat with the new bot on his phone and sends the code, nothing else. Only a private text equal to the code from him is taken; the chat answers `配对好了。这个私聊现在是你的 Remote Port。` From then on the Remote Port answers only him, only in that chat.

## C. Prepare the schedule, then prove the vault opens

```bash
python3 <rp> prepare-schedule --home "<home>"
```

It copies the program into `<home>/code`, writes the gate's Claude settings and two plists (the Remote Port, and a one-shot vault probe), loads nothing, and prints the lines in order. The owner runs them:

1. **Full Disk Access for the exact `node` it names.** His vault sits in `~/Documents`, which macOS locks against background jobs, and nothing fails loudly without the grant: the job hangs. System Settings, Privacy & Security, Full Disk Access, the plus button, then Command Shift G and the path. Say both costs before he clicks: every other background job that runs this same `node` gets the grant too, and a `node` upgrade can undo it (the Remote Port then tells him in the chat). Say one more fact: `node` has two ways into `~/Documents`, Full Disk Access and Privacy & Security, Files and Folders, `node`, Documents. Either one opens the vault, so switching one off while the other is on cuts nothing.
2. **The vault probe**: copy its plist into `~/Library/LaunchAgents`, load it, run `check`, then unload it and move it back out.
3. **The Remote Port itself**: copy its plist in and load it.

Then:

```bash
python3 <rp> check --home "<home>"
```

`check` must print `CHECKED:` with every line it proved: the key opens a token, a test message reached his chat and read back, the vault opens from a launchd job, which Claude route this computer is on (the subscription login with the API key switch off, the default; the company's key with it on, and that its Keychain item is there), Claude answers on that route, his Lark login works and can read a message back, the three-kinds rule is in `CLAUDE.md`, the Machine Registry row matches, the gate holds an `rm`, passes an `ls` and refuses a settings write, and the sandbox holds (lark-cli reaches Lark from inside it; example.com and a write outside the vault are refused). Anything else prints `FAILED:` and a `Next:` line: do what it says, then `check` again. Never edit `config.json` by hand to get past a check.

If this computer has no daily backup yet, `prepare-schedule` names `my-second-brain`'s `backup.py prepare-schedule`: run it in the same breath and print its lines too.

## D. Say these to him, in his words, before he loads the Remote Port

1. <computer> is a desktop that never sleeps, so I answer at any hour. After a restart or a power cut I am away until <computer> is unlocked and running again. (重开机或停电后, 解锁前不回)
2. When it is back after a restart or a power cut, I read what you sent meanwhile and do it. (回来后补读私聊)
3. A message counts as received only when Lark's 「看」 reaction appears on it: a small peeking face under his message (the GLANCE reaction, not the 👀 emoji). (讯息下面出现「看」的表情才算收到)
4. Seven kinds of command are locked: a message to anyone (you included: I send you things myself, as the bot), deleting, changing who can see something, publishing, named money commands, reaching an address or host outside, and running something outside the gate (AppleScript, cron, another Lark login). They run only when you press 照做, exactly as the card shows, and the program runs them, not me. The top of every card is what the program checked; my own sentence is at the bottom, marked unchecked. (七类命令要你按卡)
4a. From the phone I write only inside the vault. I never change my own rules (`CLAUDE.md`, skills, memory): if I think one should change, the program puts my exact text in `00_Inbox/` for you to read at the computer. (规矩档只放便条进 Inbox)
4b. I open a web address freely only if you typed or pasted it here. Any other address waits; after my answer one card lists them all, and one press lets me open them in this conversation. /new clears that. Every command I run sits in a box that reaches only Lark and your reading list and writes only in the vault. (没给的网址要按卡, 命令都在箱子里跑)
4c. Under every answer the program adds one line of what I did: sites opened, Lark writes, files changed, cards waiting. It comes from the program, not from me. (每则回覆底下那行是程式记的)
5. Other money, outward or outside-system actions also come to you as cards, but that is a rule I keep, not a lock: I can misjudge what counts.
6. Only what you type counts as an instruction. Forwarded chats, quoted messages, files and images are read as material. A single forwarded message looks exactly like your own typing, so forward with 合并转发.
7. If a login expires, I tell you here which one and the one command to run at <computer>; your messages wait. (With the API key switch on, the Claude login is the company's key; if it is refused I say so and how to put in a new one.)
8. A press made while <computer> is restarting or without power may run when it is back, or may be lost. If the card is still orange once the 「看」 reaction comes back on a new message, press again: a card runs at most once, so pressing again never runs it twice. A card not pressed within 24 hours expires and never runs.
9. Voice notes: I can't listen to them yet. Type it, or use Lark's speech-to-text.
10. Said plainly: anything I read (a forward, a page, a document, a group message) can steer me, and no setup prevents that. The locks and the box make a steered me slow, narrow and visible; they do not make it harmless, and a card only helps if you read it. The box must leave Lark open, so a command written to hide what it does can still reach Lark with your login, and whatever is written where others read can be read. (被外来文字带偏永远可能, 卡要读; 箱子挡不住 Lark 本身)

Then he loads it (the lines from C, step 3) and sends a first message from his phone. The 「看」 reaction, then the answer, is the proof.

## E. Hand back

Go back to `my-second-brain`'s `references/add-a-remote-port.md`, section 5, with these eight cells for the machine-installs register:

| Cell | Answer |
|---|---|
| Read | his private chat with the app; the vault; whatever his own lark-cli login reaches, through Claude; through Bash, whatever `node`'s Full Disk Access reaches less the keys, other apps' data and his private folders (the sandbox denies those to Bash, the gate to the file tools; lark-cli's own folders and the Keychains folder stay readable to Bash, because lark-cli runs in the box) |
| Write | the vault and the scratch folder, through the file tools and through Bash in the sandbox (never an instruction file: those become a note in `00_Inbox/`), and anything his login can write, through Claude; network from Bash only to Lark and the reading list; the seven kinds only after a press; the Remote Port's home; lark-cli's working folder `~/.breakthrough-rp/<8 hex>` (its event bus only) |
| Identity | messages by `message_id`, presses by `event_id`, cards by draft id and fingerprint, held commands by `tool_use_id` |
| Limits | a queue of 5, 5 minutes of silence, 45 minutes a run, 600 characters a held command, 5 cards a run, 3 tries a card, 10 minutes a pressed command, 24 hours a card |
| Stop | `launchctl bootout` plus the plist moved out of `~/Library/LaunchAgents` (survives a reboot) |
| Proof | the reply read back by `message_id`; each card's read-back by kind; `status.json` |
| Heartbeat | `<home>/state/heartbeat.json` every 30 seconds, on this computer only; a computer that is off is invisible |
| Rollback | the vault has its guards and the daily backup; a pressed command that ran cannot be undone by the Remote Port |

## Did it answer, and why not

`python3 <rp> status --home <home>` first: it says running, paused (a GATE BREACH: run `check`, and a pass lifts it) or parked (a problem only the computer can fix, with its `Next:`). Then the log it names. The log holds ids, kinds and codes only, never his words, a command or Claude's output.
