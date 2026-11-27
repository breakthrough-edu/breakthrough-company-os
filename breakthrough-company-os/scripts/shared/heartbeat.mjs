// A machine's own beat and status, on this computer. Lifted out of the
// Watcher so every daemon after it (the Gate bot, the Support bot, the Auditor)
// writes the same two files the same way, and every reader reads them the same way: the machine's
// own `status` verb, shared/machine_status.py, and on the company computer the fixed heartbeat,
// which asks each machine's `status` and copies only a state word into Machine Health.
//
// These two files never leave the computer and hold no message text, no key and no row value:
//   state/heartbeat.json  { at, pid, ...counts }  rewritten every tick; old means stopped or asleep
//   state/status.json     { state, since, pid, reason?, next?, exit_code?, ... }  rewritten on change
// The Machine Health row in the Operations Base is not written here: one row per computer, by that
// computer's own heartbeat (company-computer/fixed/heartbeat), never by a bot.
//
//   createHeartbeat(paths)       -> { beat(fields, t), status(state, extra), file, statusFile }
//   readHeartbeat(file, opts)    -> { at, ageMs, fresh, pid, ...fields } or null

import { readJson, writeJsonAtomic, iso, now } from './util.mjs';

export const HEARTBEAT = { STALE_MS: 3 * 60_000 };

export function createHeartbeat(paths, { pid = process.pid } = {}) {
  const file = paths.heartbeat;
  const statusFile = paths.status;
  return {
    file,
    statusFile,
    // fields: small counts and flags only (waiting, drafting, running); never text a person sent.
    beat(fields = {}, t = now()) { writeJsonAtomic(file, { at: iso(t), pid, ...fields }); },
    status(state, extra = {}) { writeJsonAtomic(statusFile, { ...extra, state, since: iso(), pid }); },
  };
}

export function readHeartbeat(file, { staleMs = HEARTBEAT.STALE_MS, at = now() } = {}) {
  const hb = readJson(file, null);
  if (!hb || typeof hb !== 'object') return null;
  const t = Date.parse(hb.at);
  const ageMs = Number.isFinite(t) ? Math.max(0, at - t) : Infinity;
  return { ...hb, ageMs, fresh: ageMs < staleMs };
}
