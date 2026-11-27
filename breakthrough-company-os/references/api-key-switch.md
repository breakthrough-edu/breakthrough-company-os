# The API key switch (optional, off by default)

Read this whole file before turning the switch on or off. Nothing here is needed for an install: with the switch off, which is the default, every resident machine on this computer (the Remote Port, the Watcher) runs Claude on this computer's own Claude subscription login, the one `claude` already uses, exactly as before.

This file says how each route runs. It does not say whether either route is or is not allowed by Anthropic's terms.

## What the switch is

One setting per computer, for every machine on it.

- **Off** (the default; no file means off): each run uses this computer's Claude subscription login.
- **On**: each run uses the company's own Claude Console API key. The key lives in one login Keychain item, `breakthrough-company-os / claude-api-key`, typed by the owner at the Terminal `security` prompt. Claude Code fetches it itself, through an `apiKeyHelper` line that each machine's `prepare-schedule` writes into that machine's own Claude settings file. The key is never in an environment variable, a file, a log, a prompt, a command line or this chat.

Either way, Claude Code names the login it came up on in the first event of every run. A run on the other route is stopped right there, before the model is asked anything, and refused like a cage breach: the message waits, the machine says ROUTE BREACH in the owner's chat, and nothing moves until `check` passes at the computer. With the switch on, a run that comes up on the subscription login is refused; with it off, a run that comes up on any key is refused.

Each run's cost, from Claude Code's own result line, is added on both routes to `~/Library/Application Support/breakthrough-company-os/claude-cost/<YYYY-MM>.jsonl` (one line per run: when, which machine, which route, the dollars; never what was said). With the switch on it is what the key is spending; on the subscription route it is extra information only.

Below, `<cr>` is this skill's `scripts/shared/claude_route.py`.

## Turn it on

1. **The owner makes a key in Claude Console** (console.anthropic.com, API keys), in the company's own Console organization, and **sets a monthly spend limit there** (in Console's limits settings). That limit is the hard stop: when it is reached, Anthropic refuses the key and every machine holds its messages and says so. Say it in his words: 「额度用完, bot 就停下来等你」.
2. **He types the key at the prompt**, in Terminal on this computer (the bot user's login, on a company computer). `security` asks for the password; he pastes the key there, never into a chat:

   ```bash
   security add-generic-password -U -s breakthrough-company-os -a claude-api-key -w
   ```

3. **Turn the switch on**:

   ```bash
   python3 <cr> on
   ```

   On a computer whose machines were configured with another key reader (the company computer's `keyfile-security`), pass the same one to every verb: `python3 <cr> on --security-bin <that program>`. Left out, it is macOS's own `/usr/bin/security` and the login Keychain.

   It refuses while the Keychain item is missing, and while his own Claude settings (`~/.claude/settings.json`) set a key variable. It then prints, for every machine on this computer, the two lines to run: that machine's `prepare-schedule`, then its `check`. Run them in that order. Until a machine's `check` passes, it holds its messages and its chat says why (the switch changed and its settings do not carry the key yet).

4. **Read the route line** in each `check`: 「Claude route: the company's API key, Keychain item breakthrough-company-os / claude-api-key (switch on); the item is there (its value was not read)」. The Remote Port's `check` also makes one real run and fails with `ROUTE:` if Claude came up on anything else.

`python3 <cr> status` shows the route, whether the Keychain item is there (never its value), this month's cost by route, and whether each machine's settings match the switch.

## Turn it off

```bash
python3 <cr> off
```

Then the printed lines again, for every machine. The Keychain item stays on purpose: delete it in Keychain Access if he wants (search `claude-api-key`), and revoke the key in Claude Console.

## When the key is refused

A revoked or replaced key, or a spent credit or spend limit, makes Anthropic refuse it. Claude Code would retry that for minutes; the machines stop at the first refusal instead, check twice a minute apart, and then tell the owner in their own chat: the company's key was refused, his messages wait, look at the key and its limit in Claude Console, and the one line that types a new key. Nothing is lost; the messages run once a new key is in and the check passes.

## What the owner must not do

- Put `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` or a provider switch (`CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`, `CLAUDE_CODE_USE_FOUNDRY`) in the `env` block of his own Claude settings. Those decide the login whatever the switch says (`ANTHROPIC_AUTH_TOKEN` even while Claude Code reports no key), so every machine refuses to run until they are gone.
- Put an `apiKeyHelper` in his own Claude settings while the switch is off. It would take over the login; the machines refuse until it is gone.
- Edit a machine's `claude-settings.json` by hand. `prepare-schedule` writes it from the switch; `check` fails when they differ.

## What the Remote Port's gate adds

The Remote Port's Claude has Bash, so the gate already refuses every Keychain read (`security find-generic-password` and its family). It also refuses any command that names `apiKeyHelper`, and any write to the switch file or the cost files. The helper line in the settings file names only the Keychain item, never the key, so reading it gives nothing away.

## For the register

When the switch is on, the machine-installs register and the Machine Registry row of each machine on this computer gain one key: `breakthrough-company-os / claude-api-key`, the company's Claude Console key, typed by the owner, read only by Claude Code through the helper.
