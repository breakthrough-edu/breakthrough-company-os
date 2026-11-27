// `creates <Table>`: add a record.
//
// The speaker's own login reads the table's columns; the model drafts over the fillable ones only
// (never Owner, a receipt column or a system column; the program sets Owner itself, below); the program marks what it could not find in the
// message, a bad choice, a number or date that does not parse, and what the model was unsure of. The
// Confirmation Card goes to the speaker's private chat. On their press, with the registry read fresh:
//   first level (the table's Approval does not cover creates): their login looks up the Source Ref,
//     creates the row (never upsert) with Owner = the speaker ("a row's Owner
//     is the person who keys it in", go-organization.md O8; only when the table has an Owner column, and Lark's
//     Created by still names them too, so the creator-or-owner rule holds either way), reads it back (every
//     cell, Owner included, Created by is them); green with Undo;
//   second level (Approval covers creates, a `when` line fails closed, or Lark refused them): a Data CR.

import { wrap } from '#shared/material.mjs';
import { foundIn, checkValue } from '#shared/drafting.mjs';
import { now } from '#shared/util.mjs';
import { fillable } from '../filter.mjs';
import { confirmCreateCard, editCard, doneCard, fingerprint } from '../cards.mjs';
import { raiseCR } from '../approvals.mjs';

export const CONFIRM_MS = 24 * 3600_000;   // the speaker's own card
const STAMPS = ['Source Ref', 'Void'];

export async function start(G, job, grant) {
  const T = G.T;
  const V = G.V();
  const entry = V.table(grant.table);
  const slug = await G.ensureLogin(job.person, job);
  if (!slug) return { waiting: true };
  let cols;
  try { cols = await G.pw.columns(slug, entry.table_id); } catch (err) { return G.personFailed(job, slug, err, { item: 'creates', table: entry.table }); }
  const lack = STAMPS.filter((n) => !cols.some((c) => c.name === n));
  if (lack.length) { await G.replyGroup(job, T.lineOff(grant.line, `${entry.table} has no ${lack.join(', ')} (org.py stamp-gate-table)`)); return {}; }
  const usable = fillable(cols);
  const prompt = [
    `Table: ${entry.table}`,
    `Columns you may fill: ${JSON.stringify(usable.map((c) => ({ name: c.name, type: c.type, ...(c.options?.length ? { choices: c.options } : {}) })))}`,
    wrap('the message the person sent', job.text),
  ].join('\n\n');
  const r = await G.model('draft-create', prompt);
  if (!r.ok) return { model: r };
  const fields = {};
  const marks = {};
  for (const [k, v] of Object.entries(r.obj.fields && typeof r.obj.fields === 'object' ? r.obj.fields : {})) {
    const col = usable.find((c) => c.name === k);
    if (!col || v === null || v === undefined || v === '' || typeof v === 'object') continue;
    fields[k] = String(v).slice(0, 1000);
    const m = [];
    if (!foundIn(fields[k], job.text, { col, sentAts: [job.at] })) m.push(T.notInMessage);
    const bad = checkValue(fields[k], col);
    if (bad) m.push(T.badValue(bad));
    if (m.length) marks[k] = m;
  }
  for (const u of Array.isArray(r.obj.unsure) ? r.obj.unsure : []) {
    if (u && fields[u.field] !== undefined) (marks[u.field] ||= []).push(T.modelUnsure(String(u.why ?? '').replace(/[\r\n]+/g, ' ').slice(0, 120)));
  }
  if (!Object.keys(fields).length) { await G.replyGroup(job, T.noRecord); return {}; }
  const a = V.approval(entry, cols);
  const appr = V.approvers(entry);
  const payload = {
    table: entry.table, table_id: entry.table_id, fields, marks, level: a.creates ? 2 : 1,
    approverName: a.creates ? (V.byOpen(appr.main)?.name || '') : '', msg: job.id, chat: job.chat, speaker: job.person, slug,
  };
  const c = G.store.add({ item: 'creates', kind: 'confirm', to: [job.person.open_id], expiresAt: now() + CONFIRM_MS, payload });
  c.fp = fingerprint({ t: entry.table_id, fields });
  G.store.save();
  await G.sendCard(c, confirmCreateCard(T, c), job.person.open_id);
  await G.replyGroup(job, T.sentPrivately);
  return {};
}

export async function press(G, c, action, ev, presser) {
  const T = G.T;
  const p = c.payload;
  if (action === 'discard') { c.state = 'discarded'; G.store.save(); return G.paint(c, doneCard(T.createTitle(p.table), T.discarded, { template: 'grey' })); }
  if (action === 'edit') {
    const cols = await G.pw.columns(p.slug, p.table_id).catch(() => []);
    c.state = 'pending'; G.store.save();
    return G.paint(c, editCard(T, c, cols));
  }
  if (action === 'save') {
    const cols = await G.pw.columns(p.slug, p.table_id).catch(() => []);
    const usable = fillable(cols);
    const form = ev.form_value || {};
    Object.keys(p.fields).forEach((name, i) => {
      const v = form[`f${i}`];
      if (v === undefined || v === null) return;
      p.fields[name] = String(Array.isArray(v) ? v[0] : v).slice(0, 1000);
      const col = usable.find((x) => x.name === name);
      const bad = col && checkValue(p.fields[name], col);
      p.marks[name] = bad ? [T.badValue(bad)] : [];   // typed by the person themselves: no "not in the message"
    });
    c.fp = fingerprint({ t: p.table_id, fields: p.fields });
    c.state = 'pending'; G.store.save();
    return G.paint(c, confirmCreateCard(T, c));
  }
  if (action !== 'write') return;
  // Fresh: the registry (Approval may have changed since the card), and the speaker's login.
  const V = await G.fresh();
  const entry = V.table(p.table);
  const login = G.loginOf(p.slug);
  if (!entry || !login) { c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmCreateCard(T, c), markdown: `${T.failed(entry ? T.authDead : T.lineOff(p.table, 'not in the Table Registry'))}\n\n${confirmCreateCard(T, c).markdown}` }); }
  const cols = await G.pw.columns(p.slug, p.table_id).catch(() => null);
  const level = V.approval(entry, cols).creates ? 2 : 1;
  if (level === 2) return toApprover(G, c, entry);
  const ref = `gate:${p.chat}:${p.msg}:0`;
  const res = await G.pw.write(p.slug, { id: c.id, table_id: p.table_id, table: p.table, ref, fields: p.fields }, login, { extra: { Owner: [{ id: p.speaker.open_id }] } });
  if (res.state === 'written') {
    c.state = 'done';
    G.ledger.addWrite({ ref, record: res.record, table: p.table, table_id: p.table_id, by: presser.open_id, slug: p.slug, level: 1, kind: 'create', card: c.id, undone: false });
    G.store.save();
    return G.paint(c, doneCard(T.createTitle(p.table), `${T.written(G.link(p.table_id, res.record))}\n${T.writtenNote}`, { undo: { c: c.id, a: 'undo' }, T }));
  }
  if (res.state === 'failed' && res.refused) { G.log('create.refused', { card: c.id, code: res.code ?? null }); return toApprover(G, c, entry); }
  if (res.state === 'login') { G.people.dead(p.slug); await G.ensureLogin(p.speaker, null); c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmCreateCard(T, c), markdown: `${T.authDead}\n\n${confirmCreateCard(T, c).markdown}` }); }
  if (res.state === 'retry') { c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmCreateCard(T, c), markdown: `${T.retry(res.why)}\n\n${confirmCreateCard(T, c).markdown}` }); }
  c.state = res.state; G.store.save();
  return G.paint(c, doneCard(T.createTitle(p.table), res.state === 'unconfirmed' ? T.unconfirmed(res.why) : T.failed(res.why), { template: 'red' }));
}

async function toApprover(G, c, entry) {
  const T = G.T;
  const p = c.payload;
  const r = await raiseCR(G, { kind: 'create', entry, fields: p.fields, speaker: p.speaker, msg: p.msg, chat: p.chat, speakerCard: c.id });
  if (!r.ok) { c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmCreateCard(T, c), markdown: `${T.failed(r.why)}\n\n${confirmCreateCard(T, c).markdown}` }); }
  c.state = 'submitted'; G.store.save();
  return G.paint(c, doneCard(T.createTitle(p.table), T.submitted(r.approverName || T.approverUnknown), { template: 'blue' }));
}
