# Pipe routes and the adapter interface

A Pipe reads its source through one adapter. Everything after the read (matching on `Source Ref`, deciding what changed, writing, reading back, the receipt columns) is the same code for every route. An adapter only reads.

| Route | v1 adapter | What it reads | Whole copy? |
|---|---|---|---|
| `manual-export` | `FileAdapter` | a CSV or XLSX the owner drops into `~/Breakthrough Pipes/<Name>/Drop exports here/` | yes: a record missing from the file gets one Sync Note |
| `auto-export` | `FileAdapter` | the same folder, filled by the software's own scheduled export | yes |
| `api` | `LarkBaseAdapter` | one table of a Base in another Lark tenant or app, through lark-cli under that app's own token | yes: it reads the whole table every run, so a record removed there gets one Sync Note, as a file route does |

**Files.** A file is read only after it has not changed for two minutes and reads the same before and after (SHA-256), so a half-written export is never copied. A file whose content was copied before is moved to `Copied/` and writes nothing: identity is the content, never the name. After its rows are written and read back the file moves to `Copied/`; a file that fails three runs moves to `Needs a look/`. Nothing is deleted. CSV must be UTF-8 (Excel's "CSV UTF-8"); XLSX is read from its first sheet.

**Why only these.** An adapter is added when a student's software needs one, with lark-cli first. There is no generic HTTP adapter in v1: every API has its own login, paging and limits, and a guessed one fails quietly.

## Adding an adapter

The interface is the docstring at the top of `scripts/pipe/adapters.py`: one class with a `label` and a `batches()` that yields `Batch(rows, complete, label, done, failed)`. `complete` is the one decision that matters: True only when the batch lists every record the software holds, because only then may a missing record be marked. A change-list source sets it False, and its machine card says it cannot see deletions. Then add one branch to `make_adapter` in `pipe.py`, and a Part B case and a Part S sweep for it in `dev/pipe-accept.py`.
