# scripts/pipe

| File | What it is |
|---|---|
| `pipe.py` | the Pipe: `configure`, `check`, `run`, `status`, `prepare-schedule`. Its docstring lists every step of a run and every exit code. |
| `adapters.py` | where a Pipe reads its source; the interface is its docstring |
| `xlsx_reader.py` | the first sheet of an .xlsx, standard library only (a schedule has no pip packages) |
| `registry-schema.json` | a printed copy of `my-second-brain`'s registry contract; never edit it here |

**Where a Pipe keeps things.** Home: `~/Library/Application Support/breakthrough-company-os/pipes/<slug>/` (`config.json`, `mapping.json`, `status.json`, the copied file ledger, its token cache, and after `prepare-schedule` its own `code/` and plist). Log: `~/Library/Logs/breakthrough-company-os/<slug>.log`, counts and record ids only, never a copied value. Files: `~/Breakthrough Pipes/<Name>/`.

**Exit codes.** 0 done and read back, up to date, or skipped · 1 a read-back did not match · 2 usage, config or registration · 3 lark-cli refused or did not answer · 4 schema version mismatch · 5 the source could not be read · 6 copied, but some rows could not be (each says why in its `Sync Note`). Every `FAILED:` line is followed by `Next:`.
