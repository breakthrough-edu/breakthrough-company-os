// An Intake Table: rows people send in through a Lark form, in the
// third Base, "Intake". Lark has no Base event in lark-cli, so it is polled: at every batch time,
// and every 15 minutes for a Watcher whose batch is "each one". Read and stamped as the Watcher's
// own app (it has `edit` on the Intake Base, never on the Data Hub).
//
// A form's columns are structured already: they are mapped column to column (the Watcher spec's
// `mapping`), no model. A column named in `split` holds free text that must be split into fields;
// a row with one goes to the model as a message, like a chat message. An attachment is listed on
// the card as not read in this version.
//
// The four receipt columns are the only cells the Watcher ever writes there; a row is never
// deleted. Identity: `intake:<table id>:<record id>`.

import { recordsIn, cellText } from '../writer.mjs';
import { createHash } from 'node:crypto';

export const RECEIPT = ['Intake Status', 'Data Hub record', 'Handled by', 'Handled at'];
const hash = (s) => createHash('sha256').update(String(s)).digest('hex').slice(0, 16);

export async function readIntake({ lark, cfg, w, log }) {
  const out = [];
  let offset = 0;
  for (let page = 0; page < 20; page++) {
    const d = await lark.call(['base', '+record-list', '--base-token', cfg.intake_base, '--table-id', w.intake_table,
      '--format', 'json', '--limit', '200', '--offset', String(offset)]);
    const recs = recordsIn(d);
    out.push(...recs);
    const data = d?.data ?? d;
    if (!data?.has_more || !recs.length) break;
    offset += recs.length;
  }
  log('intake.read', { table: w.intake_table, rows: out.length });
  return out;
}

const isAttachment = (v) => Array.isArray(v) && v.some((x) => x && typeof x === 'object' && (x.file_token || x.attachment_token || x.mime_type));

// The rows not handled yet, as material: { id, record, mapped: {hub column: value} | null, text,
// attachments: n }.
export function newIntakeRows(records, w, seen) {
  const rows = [];
  for (const r of records) {
    if (!r.id || seen.has(r.id)) continue;
    if (cellText(r.fields['Intake Status']).trim()) continue;
    const mapped = {};
    let attachments = 0;
    const lines = [];
    for (const [col, v] of Object.entries(r.fields)) {
      if (RECEIPT.includes(col)) continue;
      if (isAttachment(v)) { attachments += 1; continue; }
      const text = cellText(v).trim();
      if (!text) continue;
      lines.push(`${col}: ${text}`);
      const to = w.mapping?.[col];
      if (to) mapped[to] = text;
    }
    const needsModel = (w.split || []).some((col) => cellText(r.fields[col]).trim());
    rows.push({ id: `intake:${w.intake_table}:${r.id}`, record: r.id, mapped: needsModel ? null : mapped, text: lines.join('\n'), attachments, hash: hash(lines.join('\n')) });
  }
  return rows;
}

// Stamp the receipt columns, then read the row back: a stamp that does not read back is logged
// and tried again at the next poll.
export async function stampIntake({ lark, cfg, tableId, recordId, status, record = null, by = null, at, log }) {
  const cells = { 'Intake Status': [status], 'Handled at': at };
  if (record) cells['Data Hub record'] = record;
  if (by) cells['Handled by'] = [{ id: by }];
  try {
    await lark.call(['base', '+record-batch-update', '--base-token', cfg.intake_base, '--table-id', tableId,
      '--json', JSON.stringify({ update_records: { [recordId]: cells } })]);
    const back = recordsIn(await lark.call(['base', '+record-get', '--base-token', cfg.intake_base, '--table-id', tableId, '--record-id', recordId, '--format', 'json']));
    const ok = back.some((r) => r.id === recordId && cellText(r.fields['Intake Status']) === status);
    log('intake.stamped', { table: tableId, record: recordId, status, ok });
    return ok;
  } catch (err) {
    log('intake.stamp-failed', { table: tableId, record: recordId, code: err.code ?? null });
    return false;
  }
}
