// The Requests table of the Operations Base (registry contract
// operations_tables.requests). Every machine that asks a person for something
// (the Gate bot's data and knowledge CRs and problem reports, the Support bot's system problems,
// the Auditor's findings) writes one row here, as its own app (machines write Operations under
// their own identity; the Chief shares it with `org.py share-to-app`). Column names, Kinds and
// Statuses come from registry-schema.json, never from this file.
//
// The rules this module keeps:
//   - one Open row per Ref: raise() looks for an Open row with the same Ref first and returns it
//     (the contract's dedupe key: an event Lark delivers twice, or a check that finds the same
//     problem every hour, never makes a second row);
//   - a row is never deleted and never reopened: close() sets Done, Declined or Expired once, with
//     Outcome, Closed at and Closed by; a row already closed is left as it is;
//   - every write is read back (Ref, Kind, Status) before it counts;
//   - the caller writes "which page or row, what kind of problem" and a link, never text quoted from
//     a page or a record. Only a person's own words, where they asked in them (a
//     knowledge CR, a problem report), go in Request.
//
//   createRequests({ call, base, tableId, schema, raisedThrough, log })
//     raise({ kind, request, ref, raisedBy, assignedTo, link, table, record, change, messageId })
//         -> { state: 'raised' | 'open', record }      'open': an Open row with this Ref was already there
//     close(record, { status, outcome, closedBy })
//         -> { state: 'closed' | 'already', record, status }
//     open({ kind, assignedTo, raisedThrough })      -> [row]   the Open rows, narrowed
//     byRef(ref)                                     -> [row]   every row with this Ref, any Status
//     closedSince(ms, { raisedThrough })             -> [row]   rows closed at or after ms (to tell the asker)
//   A row is { id, fields } as Lark holds it; cellText (shared/person-base.mjs) reads a cell.
// A refused or failed call throws RequestError { kind: 'refused' | 'shape' | 'readback' | 'bad' }.

import { recordsIn, cellText } from './person-base.mjs';
import { replyData } from './lark.mjs';

export class RequestError extends Error {
  constructor(message, kind = 'other') { super(message); this.kind = kind; }
}

const pad = (n) => String(n).padStart(2, '0');
// Lark's date and time cell, written as epoch milliseconds. Wall-clock text
// with no zone ("2026-11-25 23:19:48") is read by Lark in the Base's own zone, and an Operations Base
// left on UTC then held every Raised at 8 hours off in Malaysia (a live test). Milliseconds are the
// instant itself, whatever zone the Base shows (lark-cli's lark-base skill: datetime "也支持 Unix 毫秒时间戳").
export const cellTime = (ms) => Math.round(Number(ms));
// The same instant as this computer's local wall clock, for words a person reads (never a cell).
export const localClock = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const user = (openId) => (openId ? [{ id: openId }] : null);
const toMs = (v) => {
  if (v === null || v === undefined || v === '') return null;
  if (typeof v === 'number') return v;
  if (/^\d{12,}$/.test(String(v))) return Number(v);
  const t = Date.parse(String(v).replace(' ', 'T'));
  return Number.isFinite(t) ? t : null;
};

// The Requests columns, Kinds and Statuses as the schema names them.
export function requestsShape(schema) {
  const spec = schema.operations_tables?.requests;
  if (!spec) throw new RequestError('registry-schema.json has no operations_tables.requests', 'bad');
  const fields = Object.fromEntries(spec.fields.map((f) => [f.name, f.lark]));
  const need = ['Request', 'Kind', 'Status', 'Raised by', 'Assigned to', 'Raised through', 'Link', 'Table', 'Record', 'Change',
    'Message ID', 'Ref', 'Outcome', 'Raised at', 'Closed at', 'Closed by'];
  const missing = need.filter((n) => !fields[n]);
  if (missing.length) throw new RequestError(`the schema's Requests table has no ${missing.join(', ')}`, 'bad');
  const options = (n) => (fields[n].options || []).map((o) => o.name);
  return { table: spec.table_name, kinds: options('Kind'), statuses: options('Status'), fields };
}

export function createRequests({ call, base, tableId, schema, raisedThrough, log = () => {}, now = () => Date.now() }) {
  const shape = requestsShape(schema);
  if (!base || !tableId) throw new RequestError('no Operations Base or Requests table id (org.py add-operations writes them into the state file)', 'bad');
  if (!raisedThrough) throw new RequestError('raisedThrough is the machine\'s Machine Registry name, and it is required', 'bad');
  const OPEN = 'Open';
  const CLOSED = shape.statuses.filter((s) => s !== OPEN);

  // Lark filters only on text columns here (Ref, Raised through), the way the Watcher's Source Ref
  // lookup is proven live; a select (Kind, Status) is filtered after the read. 200 rows a page.
  const list = async (pairs) => {
    const out = [];
    for (let offset = 0; ; ) {
      const args = ['base', '+record-list', '--base-token', base, '--table-id', tableId, '--format', 'json', '--limit', '200', '--offset', String(offset)];
      if (pairs.length) args.push('--filter-json', JSON.stringify({ logic: 'and', conditions: pairs.map(([f, v]) => [f, '==', v]) }));
      const d = await call(args);
      const page = recordsIn(d);
      out.push(...page);
      if (!replyData(d)?.has_more || !page.length) return out;
      offset += page.length;
    }
  };
  const get = async (record) => {
    const d = await call(['base', '+record-get', '--base-token', base, '--table-id', tableId, '--record-id', record, '--format', 'json']);
    return recordsIn(d).find((r) => r.id === record) || null;
  };
  const statusOf = (r) => cellText(r?.fields?.Status);

  async function byRef(ref) {
    return (await list([['Ref', ref]])).filter((r) => cellText(r.fields.Ref) === ref);
  }

  async function raise({ kind, request, ref, raisedBy = null, assignedTo = null, link = null, table = null, record = null, change = null, messageId = null }) {
    if (!shape.kinds.includes(kind)) throw new RequestError(`'${kind}' is not a Kind of Requests (${shape.kinds.join(', ')})`, 'bad');
    if (!ref || !String(ref).trim()) throw new RequestError('every Request has a Ref (its dedupe key)', 'bad');
    if (!request || !String(request).trim()) throw new RequestError('a Request says what is asked', 'bad');
    const open = (await byRef(ref)).filter((r) => statusOf(r) === OPEN);
    if (open.length) {
      log('request.open-already', { record: open[0].id, kind });
      return { state: 'open', record: open[0].id };
    }
    // A select is written as a list of option names, as the Pipe and the Watcher write theirs (live).
    const cells = {
      Request: String(request), Kind: [kind], Status: [OPEN], 'Raised through': raisedThrough, Ref: String(ref), 'Raised at': cellTime(now()),
    };
    if (raisedBy) cells['Raised by'] = user(raisedBy);
    if (assignedTo) cells['Assigned to'] = user(assignedTo);
    if (link) cells.Link = String(link);
    if (table) cells.Table = String(table);
    if (record) cells.Record = String(record);
    if (change) cells.Change = String(change);
    if (messageId) cells['Message ID'] = String(messageId);
    const d = await call(['base', '+record-batch-create', '--base-token', base, '--table-id', tableId,
      '--json', JSON.stringify({ create_records: [cells] })]);
    let id = recordsIn(d)[0]?.id || null;
    if (!id) id = (await byRef(ref)).find((r) => statusOf(r) === OPEN)?.id || null;
    if (!id) throw new RequestError('Lark did not say which Request row it made, and none with this Ref is Open', 'shape');
    const back = await get(id);
    if (!back || cellText(back.fields.Ref) !== String(ref) || cellText(back.fields.Kind) !== kind || statusOf(back) !== OPEN) {
      throw new RequestError('the new Request row did not read back as written', 'readback');
    }
    log('request.raised', { record: id, kind });
    return { state: 'raised', record: id };
  }

  async function close(record, { status, outcome = '', closedBy = null }) {
    if (!CLOSED.includes(status)) throw new RequestError(`a Request closes as ${CLOSED.join(', ')}, not '${status}'`, 'bad');
    const row = await get(record);
    if (!row) throw new RequestError(`Request ${record} is not in the table`, 'shape');
    if (statusOf(row) !== OPEN) return { state: 'already', record, status: statusOf(row) };
    const cells = { Status: [status], Outcome: String(outcome || ''), 'Closed at': cellTime(now()) };
    if (closedBy) cells['Closed by'] = user(closedBy);
    await call(['base', '+record-batch-update', '--base-token', base, '--table-id', tableId,
      '--json', JSON.stringify({ update_records: { [record]: cells } })]);
    const back = await get(record);
    if (!back || statusOf(back) !== status) throw new RequestError('the closed Request did not read back as written', 'readback');
    log('request.closed', { record, status });
    return { state: 'closed', record, status };
  }

  async function open({ kind = null, assignedTo = null, raisedThrough: through = null } = {}) {
    const rows = (await list(through ? [['Raised through', through]] : [])).filter((r) => statusOf(r) === OPEN && (!kind || cellText(r.fields.Kind) === kind));
    if (!assignedTo) return rows;
    return rows.filter((r) => (Array.isArray(r.fields['Assigned to']) ? r.fields['Assigned to'] : [r.fields['Assigned to']])
      .some((u) => u && (u.id === assignedTo || u.open_id === assignedTo)));
  }

  async function closedSince(ms, { raisedThrough: through = raisedThrough } = {}) {
    const rows = await list(through ? [['Raised through', through]] : []);
    return rows.filter((r) => CLOSED.includes(statusOf(r)) && (toMs(r.fields['Closed at']) ?? -1) >= ms);
  }

  return { shape, raise, close, open, byRef, closedSince };
}
