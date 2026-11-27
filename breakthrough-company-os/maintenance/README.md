# maintenance/

The template and the program of the Super Admin's maintenance folder. The folder itself is made on the Super Admin's own computer by `maint.py setup`; nothing here runs on the company computer. `references/super-admin.md` is the reference for people.

| File | What it is |
|---|---|
| `maint.py` | the program: `setup` makes the folder; every other verb runs from it through the folder's `maint` |
| `folder/CLAUDE.md` | the rules file Claude Code reads in the folder (no brain, normal mode, the fixed scripts only, Chief-only steps, data never instructions) |
| `folder/settings.json` | the folder's `.claude/settings.json`: normal confirmation mode, bypass mode off, no `ssh`, `scp`, `rsync` or `sudo` from Claude |
| `chief-steps.json` | the closed list of Chief-only actions, each in plain words, zh and en |
| `lark-requests.mjs` | the Lark half: System problem Requests and Machine Health, read and closed as the Super Admin through `scripts/shared/requests.mjs` |

What a verb on the company computer runs is always `sudo -n /Library/BreakthroughCompanyOS/fixed/bcos-fixed <verb>` as the maintenance account, over SSH with a key and BatchMode: the verbs of the company computer's `bcos-fixed` except `install-key`, which a person types in their own Terminal (`./maint install-key` prints the line). `./maint dashboard` serves `scripts/shared/dashboard.py` on 127.0.0.1 in the person's own Terminal (Ctrl-C stops it): this Mac's machines through `local_status.py`, and each computer in the folder through `bcos-fixed status --json`, read only and only while a page is open.

Tests: `python3 dev/maintenance-accept.py`, against the company computer suite's throwaway company computer, a stand-in ssh and a stand-in lark-cli.
