// The message ledger (a hard gate the kit ships with: dedupe by message_id): the one place
// that says what happened to every message a machine ever read and every row it ever wrote. A
// message id in the ledger is never handled twice; a Source Ref in the ledger is never written
// twice. Lifted out of the Watcher for the Gate bot, the Support bot and any
// machine after them that reads messages.
//
// The ledger holds ids, states, hashes and record ids, never the words of a message. The words of
// recent messages live only in the context store below (one 0600 file per channel, three days),
// which feeds the next model run and is never logged.
//
//   createLedger(file, { keepMs, liveStates, sections })
//     raw                  the whole object, for a machine's own sections (e.g. the Watcher's wa)
//     seen(id) / get(id)   whether a message id is in the ledger, and its entry
//     mark(id, fields)     add or update a message's entry (keeps its first `at`); not saved
//     firstSight(id, f)    true and saved the first time an id is seen, false every time after:
//                          the dedupe for events Lark may deliver twice
//     written(ref)         the write with this Source Ref, or null
//     addWrite(w)          record a write { ref, record, table, by, row }; saved
//     save()               write the file (0600), dropping finished messages older than keepMs
//   createContext(dir, { keepMs, maxChars })
//     add(channel, items)  keep { id, sender, sentAt, kind, text } per channel, cut to the limits
//     before(channel, ids) the kept messages of a channel, minus the given ids

import { join } from 'node:path';
import { readJson, writeJsonAtomic, now } from './util.mjs';

export const LEDGER_LIMITS = { KEEP_MS: 120 * 24 * 3600_000, CONTEXT_MS: 3 * 24 * 3600_000, CONTEXT_CHARS: 40_000 };

// liveStates: message states never dropped however old (still owed work). sections: extra
// top-level objects a machine keeps in the same file, each created empty when missing.
export function createLedger(file, { keepMs = LEDGER_LIMITS.KEEP_MS, liveStates = ['queued', 'drafted'], sections = {} } = {}) {
  const L = readJson(file, null) || {};
  L.messages ||= {};       // id -> { state, channel, hash, at, rows: [rowId], why }
  L.writes ||= [];         // { ref, record, table, by, at, row }
  for (const [k, v] of Object.entries(sections)) L[k] ||= structuredClone(v);
  const save = () => {
    const cut = now() - keepMs;
    for (const [id, m] of Object.entries(L.messages)) if ((m.at || 0) < cut && !liveStates.includes(m.state)) delete L.messages[id];
    writeJsonAtomic(file, L);
  };
  const mark = (id, fields) => { L.messages[id] = { ...(L.messages[id] || {}), ...fields, at: L.messages[id]?.at || now() }; };
  return {
    raw: L,
    save,
    seen: (id) => Boolean(L.messages[id]),
    get: (id) => L.messages[id] || null,
    mark,
    firstSight(id, fields = {}) {
      if (!id || L.messages[id]) return false;
      mark(id, { state: 'seen', ...fields });
      save();
      return true;
    },
    written: (ref) => L.writes.find((w) => w.ref === ref) || null,
    addWrite(w) { L.writes.push({ ...w, at: now() }); save(); },
  };
}

// The words of recent messages per channel, for the next run's context ("context, do not draft from
// this"): keepMs or maxChars, whichever is less.
export function createContext(dir, { keepMs = LEDGER_LIMITS.CONTEXT_MS, maxChars = LEDGER_LIMITS.CONTEXT_CHARS } = {}) {
  const cache = new Map();
  const fileOf = (channel) => join(dir, `${Buffer.from(channel).toString('hex').slice(0, 60)}.json`);
  const load = (channel) => { if (!cache.has(channel)) cache.set(channel, readJson(fileOf(channel), null) || []); return cache.get(channel); };
  return {
    add(channel, items) {
      const list = load(channel);
      for (const m of items) list.push({ id: m.id, sender: m.sender, sentAt: m.sentAt, kind: m.kind, text: m.text.slice(0, 4000) });
      const cut = now() - keepMs;
      let keep = list.filter((m) => (m.sentAt || 0) >= cut);
      let total = keep.reduce((n, m) => n + m.text.length, 0);
      while (total > maxChars && keep.length) total -= keep.shift().text.length;
      cache.set(channel, keep);
      writeJsonAtomic(fileOf(channel), keep);
    },
    before(channel, ids) {
      const set = new Set(ids);
      return load(channel).filter((m) => !set.has(m.id));
    },
  };
}
