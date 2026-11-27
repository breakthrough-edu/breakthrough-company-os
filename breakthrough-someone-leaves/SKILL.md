---
name: breakthrough-someone-leaves
description: "Walk the Chief through someone leaving the company, part by part, with a read-back check after each: staff, a Lead (a head of department) or the Super Admin. Holds no steps of its own: it runs breakthrough-company-os's handover.py, which reads the registry live, names the kind and prints that person's list. Use when someone leaves or is let go (\"X 离职了\", \"X is leaving\", \"offboard X\", \"X 走了要收权限\"), or to check a leaving is finished (\"X 的离职做完了没\"). NOT the successor taking pages over (my-second-brain's re-home), NOT a Super Admin change alone (breakthrough-company-os super-admin.md Part 6)."
---

# Someone leaves

The Chief is losing a person. This skill walks them through cutting what that person can still reach and keeping what they made, in the order the script prints, and proves each part with a read before the next. It holds no steps: every step is read live, so it is never older than the registry.

`<cos>` below is the installed breakthrough-company-os skill folder; `<h>` is `<cos>/scripts/handover/handover.py`.

## Rules that must not break

- **Lark is the fence, not the registry.** Their edit right is taken back in Lark first, the day it is known.
- **Nothing is deleted** but their stored Lark logins on a computer, each named by the script.
- **Keys do not follow people.** A Secret is reset only for a reason the script prints (their account, Built by, Secret seen by, the Super Admin tick, their own app). Staff never saw a Secret, so none is reset for them. Never reset one the list gives no reason for.
- **Only the Chief** transfers an app's owner, resets a Secret, disables an app and deactivates an account. Read those steps out; never do them, never press for them.
- **A part is not done until its check passes.** Stop on any FAILED line and do what its Next line says.
- **Never open a key, a login or a token file**, and never ask anyone to paste a Secret into the chat.

## Read live, each time

1. `python3 <h> leave --name "<Name>"`: the kind (staff, Lead or Super Admin) and that person's whole list. On the Chief's Mac with no Auditor installed, add `--profile <the Chief's lark-cli profile> --registry-state <their registry state file>`.
2. `<cos>/references/someone-leaves.md`, whole, before the first step.
3. `<cos>/references/super-admin.md` Part 6, when they hold the Super Admin tick: that change comes first.
4. my-second-brain's `references/re-home.md` is the successor's half. Only name it; it starts where this ends.

## How to walk it

1. Read the list with the Chief, top to bottom, in the script's order. Do not reorder it.
2. For each part, say what the Chief does, wait until they say it is done, then run its check.
3. Chief-only acts (the console, the Admin Console, the registry's Chief verbs) are read out as the script prints them.
4. Their own custom apps: ask the Chief to open Admin Console, App management, and read which apps they created. Each one is disabled; the registry does not record these.
5. When a Secret is reset and typed again, run the key-typed line that someone-leaves.md names right after it, so the registry records who saw the new one.

## The checks

- After each part: `python3 <h> verify --name "<Name>"` (the same readers as leave, plus `--backup-config` for a Lead's export). Exit 1 lists each MISSING line; the part is done when its lines are gone.
- At the end: verify exits 0, the BY HAND lines are walked with the Chief, and the Chief writes the date in their leaver log.

## When a cell is empty, ask

- Did they ever hold developer or administrator on an app, or type its Secret? (An IF SEEN app is reset only on a yes.)
- Who takes on each Duty the list names: Confirmer, Approver, Backup approver, Data Owner?
- Who is the caretaker, and by what date is a successor named?
- Which apps does Admin Console show they created?
