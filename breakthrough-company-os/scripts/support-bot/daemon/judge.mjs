// What the Support bot decides, with no Lark and no clock of its own. Every
// function here is pure, so dev/support-bot-accept.py checks each rule on
// its own before the daemon runs it.
//
//   usageAlerts(row, line)          Machine Health numbers against the line (80%)
//   errorAlerts(row)                the machines a computer says are stopped, and its problems
//                                   (an alert is { key, kind, computer, ... }; words.mjs says it)
//   alertsOf(row, { line, now, staleMs, self })   both, or null when the row is too old to judge;
//                                   `self` (this bot's own name) is never alerted as stopped
//   newProblems(rows, told)         Open "System problem" rows nobody was told about yet
//   toTell(rows, { since, told })   closed rows whose asker should hear the outcome
//   digestOf(rows)                  Open knowledge CRs, grouped by who they are assigned to
//   rowLink(url, table, record)     a link to one Requests or Machine Health row, or null
//
// A row is { id, fields } as lark-cli gives it. Column names are the registry schema's
// (operations_tables), and nothing here quotes a page or a record.

import { createHash } from 'node:crypto';
import { cellText } from '#shared/person-base.mjs';

export const JUDGE = {
  LINE_PERCENT: 80,              // a fixed line by design, not a setting: the weekly quota, extra usage and the key's limit
  STALE_MS: 15 * 60_000,         // a Machine Health row older than this is not judged (the off-machine check owns a down computer)
  CLOSED: ['Done', 'Declined', 'Expired'],
};

const first = (v) => (Array.isArray(v) && v.length ? v[0] : v);
export const textOf = (v) => cellText(v).trim();
export const kindOf = (r) => textOf(first(r.fields?.Kind));
export const statusOf = (r) => textOf(first(r.fields?.Status));

// A user cell's open_id (as this app reads it).
export function userOf(v) {
  for (const x of Array.isArray(v) ? v : [v]) {
    if (x && typeof x === 'object' && (x.id || x.open_id)) return x.id || x.open_id;
    if (typeof x === 'string' && /^ou_/.test(x)) return x;
  }
  return null;
}

// A number cell: a blank cell is no number, never zero.
export function num(v) {
  const x = first(v);
  if (x === null || x === undefined || x === '') return null;
  const n = typeof x === 'number' ? x : Number(String(cellText(x)).replace(/[^\d.\-]/g, ''));
  return Number.isFinite(n) && String(cellText(x)).trim() !== '' ? n : null;
}

// A date cell in epoch ms (Lark gives epoch ms; a written cell may still read back as text).
export function msOf(v) {
  const x = first(v);
  if (x === null || x === undefined || x === '') return null;
  if (typeof x === 'number') return x;
  if (/^\d{12,}$/.test(String(x))) return Number(x);
  const t = Date.parse(String(cellText(x)).replace(' ', 'T'));
  return Number.isFinite(t) ? t : null;
}

const pct = (a, b) => Math.round((1000 * a) / b) / 10;

// The heartbeat's two usage words that are not numbers (company-computer/fixed/heartbeat): extra
// usage has started (the rate_limit_event's isUsingOverage, which carries no
// amount), and a reading's age when it is older than a day (information, never an alert).
export const OVERAGE_WORDS = 'extra usage has started; open claude.ai to see the amount';
const AGE_WORDS = /^usage reading is \d+ days? old\b/;
// The heartbeat's Note line when the backup's last run says scopes_checked false,
// "backup scopes not checked last night (<the run's sentence>)". One alert, keyed by these words alone, so a
// sentence that differs night to night stays one Request until the backup checks its scopes again.
export const SCOPES_WORDS = 'backup scopes not checked last night';

// [usage] The weekly quota at 80%; extra usage the moment it starts (the
// heartbeat says so in Note, in OVERAGE_WORDS), or at 80% of its monthly cap on a row that still
// carries the amounts; and with the API key switch on, the key's spend at 80% of its monthly limit.
// Judged from the numbers on the row and those exact words, never from any other Note words. A blank
// cell judges nothing.
export function usageAlerts(row, line = JUDGE.LINE_PERCENT) {
  const f = row.fields || {};
  const computer = textOf(f.Computer);
  const route = textOf(first(f['Login route']));
  const out = [];
  const over = (what, used, limit) => {
    if (used === null || limit === null || limit <= 0 || used < (line / 100) * limit) return;
    out.push({ key: `usage:${what}`, kind: 'usage', what, computer, used, limit, percent: pct(used, limit), line });
  };
  if (route === 'API key') {
    over('key', num(f['Key spend this month']), num(f['Key spend limit']));
    return out;
  }
  const weekly = num(f['Weekly usage %']);
  if (weekly !== null && weekly >= line) out.push({ key: 'usage:weekly', kind: 'usage', what: 'weekly', computer, used: weekly, limit: 100, percent: weekly, line });
  over('extra', num(f['Extra usage spent']), num(f['Extra usage limit']));
  if (textOf(f.Note).includes(OVERAGE_WORDS)) {
    out.push({ key: 'usage:overage', kind: 'usage', what: 'overage', computer, line });
  }
  return out;
}

// The heartbeat's own usage warnings in Note all end "(line N%)" (company-computer/fixed/heartbeat);
// they are judged from the numbers above instead, so they are not relayed twice.
const USAGE_WORDS = /\(line \d+(?:\.\d+)?%\)/;
const keyHash = (s) => createHash('sha256').update(String(s).replace(/\d+/g, '#')).digest('hex').slice(0, 10);

// [errors] Only what needs a person: a machine that should run here and does
// not, with its reason; and each problem in Note. A paused machine was paused by a person on
// purpose and does not ring. A note's key ignores its digits, so a count that grows ("3 runs ...")
// stays one alert.
export function errorAlerts(row) {
  const f = row.fields || {};
  const computer = textOf(f.Computer);
  const out = [];
  for (const raw of textOf(f.Stopped).split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = /^(.*?):\s*(.*)$/.exec(line);
    const name = (m ? m[1] : line).trim();
    const why = (m ? m[2] : '').trim();
    if (/^paused\b/i.test(why)) continue;
    out.push({ key: `stopped:${name}`, kind: 'stopped', computer, name, why });
  }
  const note = textOf(f.Note).replace(OVERAGE_WORDS, '');  // judged as a usage alert above
  for (const raw of note.split(/;\s+/)) {
    const part = raw.trim();
    if (!part || USAGE_WORDS.test(part) || AGE_WORDS.test(part)) continue;
    if (part.startsWith(SCOPES_WORDS)) {
      const why = part.slice(SCOPES_WORDS.length).trim().replace(/^\((.*)\)$/s, '$1').trim();
      out.push({ key: 'backup:scopes', kind: 'scopes', computer, why });
      continue;
    }
    out.push({ key: `note:${keyHash(part)}`, kind: 'note', computer, text: part });
  }
  return out;
}

// Both, for one computer's row. null: the row's beat is too old (or missing) to judge; whatever was
// raised before is left as it is until a fresh beat says otherwise.
// A Support bot that has just come back reads the row the heartbeat wrote while it was
// down, which still names it as stopped; a bot that is reading the row is running, so its own name in
// Stopped is never an alert. `self` is a name or a list of names: its registry Name and
// the kit's machine name, which is the one the heartbeat writes in Stopped.
export function alertsOf(row, { line = JUDGE.LINE_PERCENT, now, staleMs = JUDGE.STALE_MS, self = null } = {}) {
  const beat = msOf(row.fields?.['Last beat']);
  if (beat === null || now - beat > staleMs) return null;
  const seen = new Set();
  const me = new Set((Array.isArray(self) ? self : [self]).filter(Boolean).map((s) => String(s).trim().toLowerCase()));
  return [...usageAlerts(row, line), ...errorAlerts(row)]
    .filter((a) => !(a.kind === 'stopped' && me.has(String(a.name).trim().toLowerCase())))
    .filter((a) => (seen.has(a.key) ? false : seen.add(a.key)));
}

// [Requests] Open "System problem" rows the Super Admin was not told about yet (a Gate bot's
// "report a problem", a ticket from a private chat, an alert of this bot's own).
export function newProblems(rows, told = {}) {
  return rows.filter((r) => statusOf(r) === 'Open' && kindOf(r) === 'System problem' && !told[r.id]);
}

// Closed rows whose asker hears the outcome (Requests: "The asker is told when it
// closes"). Not a Data CR: the Gate bot that closes one tells its speaker itself. Not a
// row with no asker (an alert), not one the asker closed himself, not one closed before `since`
// (the day this bot started), and never twice.
export function toTell(rows, { since, told = {} }) {
  return rows.filter((r) => {
    if (!JUDGE.CLOSED.includes(statusOf(r)) || told[r.id]) return false;
    if (kindOf(r) === 'Data CR') return false;
    const asker = userOf(r.fields?.['Raised by']);
    if (!asker) return false;
    if (asker === userOf(r.fields?.['Closed by'])) return false;
    const at = msOf(r.fields?.['Closed at']);
    return at !== null && at >= since;
  });
}

// Once a day, each page author hears how many knowledge CRs wait on their pages, with the
// links, never the words. Grouped by Assigned to (the page author, or the caretaker); a row
// assigned to nobody goes to `fallback` (the Chief).
export function digestOf(rows, fallback = null) {
  const by = new Map();
  for (const r of rows) {
    if (statusOf(r) !== 'Open' || kindOf(r) !== 'Knowledge CR') continue;
    const who = userOf(r.fields?.['Assigned to']) || fallback;
    if (!who) continue;
    if (!by.has(who)) by.set(who, []);
    by.get(who).push({ record: r.id, link: textOf(r.fields?.Link) || null, raisedAt: msOf(r.fields?.['Raised at']) });
  }
  for (const list of by.values()) list.sort((a, b) => (a.raisedAt ?? 0) - (b.raisedAt ?? 0));
  return by;
}

// A link to one row, from the Base's own URL (org.py add-operations keeps it in the state file).
// Whether the reader can open it is up to Lark. No URL: null, and the message names the row.
export function rowLink(url, table, record) {
  if (!url || !/^https:\/\//.test(url)) return null;
  const u = url.split('#')[0];
  return `${u}${u.includes('?') ? '&' : '?'}table=${encodeURIComponent(table)}&record=${encodeURIComponent(record)}`;
}

// The local day and the minutes since midnight, for the daily digest.
export function localDayOf(ms) {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
export function minutesOf(ms) {
  const d = new Date(ms);
  return d.getHours() * 60 + d.getMinutes();
}
export function hhmmToMinutes(s) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(s || '').trim());
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return null;
  return Number(m[1]) * 60 + Number(m[2]);
}
