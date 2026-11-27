// `changes <Table> [(<field>)]`: raise a data change.
//
// The model turns the message into a closed filter and the values to set (only the field the menu line
// names, or any fillable column when it names none). The speaker's own login finds the row: none, say
// so; several, a card to pick one (at most five); one, the Confirmation Card with before and after. On
// their press their login reads the row again: if a "before" value moved since the card, the card is
// redrawn and nothing is written. Then, with the registry read fresh: a field the table's Approval does
// not cover is changed by their own login and read back (each cell, and Last modified by when Lark gives
// it); the value it held is kept in the ledger for Undo. A covered field, or a change Lark refuses
// them, becomes a Data CR. `ok:true` with record_not_found is a failure (person-base reads it).

import { wrap } from '#shared/material.mjs';
import { cellText } from '#shared/person-base.mjs';
import { now } from '#shared/util.mjs';
import { readable, fillable, checkChange } from '../filter.mjs';
import { confirmChangeCard, pickCard, doneCard, fingerprint, cellLine } from '../cards.mjs';
import { raiseCR } from '../approvals.mjs';
import { CONFIRM_MS } from './creates.mjs';

const summary = (fields, cols) => readable(cols).slice(0, 3).map((c) => `${c.name} ${cellLine(cellText(fields[c.name], c))}`).join(' · ');
const isVoid = (f) => f.Void === true || String(f.Void) === 'true';

export async function start(G, job, grant) {
  const T = G.T;
  const V = G.V();
  const entry = V.table(grant.table);
  const slug = await G.ensureLogin(job.person, job);
  if (!slug) return { waiting: true };
  let cols;
  try { cols = await G.pw.columns(slug, entry.table_id); } catch (err) { return G.personFailed(job, slug, err, { item: 'changes', table: entry.table }); }
  const can = fillable(cols).filter((c) => !grant.field || c.name === grant.field);
  const prompt = [
    `Table: ${entry.table}`,
    `Columns: ${JSON.stringify(readable(cols).map((c) => ({ name: c.name, type: c.type, ...(c.options?.length ? { choices: c.options } : {}) })))}`,
    `Columns that may be changed: ${JSON.stringify(can.map((c) => c.name))}`,
    wrap('the message the person sent', job.text),
  ].join('\n\n');
  const r = await G.model('draft-change', prompt);
  if (!r.ok) return { model: r };
  const { find, set, marks } = checkChange(r.obj, cols, grant.field || null);
  if (!find.length || !Object.keys(set).length) { await G.replyGroup(job, T.noRecord); return {}; }
  let rows;
  try { rows = (await G.pw.list(slug, entry.table_id, { conditions: find, limit: 6, cols })).rows.filter((x) => !isVoid(x.fields)); } catch (err) { return G.personFailed(job, slug, err, { item: 'changes', table: entry.table }); }
  if (!rows.length) { await G.replyGroup(job, T.noRecord); return {}; }
  const base = { table: entry.table, table_id: entry.table_id, set, marks, msg: job.id, chat: job.chat, speaker: job.person, slug, field: grant.field || null };
  if (rows.length > 1) {
    const c = G.store.add({ item: 'changes', kind: 'pick', to: [job.person.open_id], expiresAt: now() + CONFIRM_MS,
      payload: { ...base, rows: rows.slice(0, 5).map((x) => ({ id: x.id, summary: summary(x.fields, cols), link: G.link(entry.table_id, x.id) })) } });
    c.fp = fingerprint({ rows: c.payload.rows.map((x) => x.id), set });
    G.store.save();
    await G.sendCard(c, pickCard(T, c), job.person.open_id);
    await G.replyGroup(job, T.sentPrivately);
    return {};
  }
  await confirm(G, base, rows[0], cols, job.person.open_id);
  await G.replyGroup(job, T.sentPrivately);
  return {};
}

function levelOf(G, V, entry, cols, set) {
  const a = V.approval(entry, cols);
  return Object.keys(set).some((f) => a.covers(f)) ? 2 : 1;
}

async function confirm(G, base, row, cols, to, existing = null) {
  const T = G.T;
  const V = G.V();
  const entry = V.table(base.table);
  const before = {};
  for (const k of Object.keys(base.set)) before[k] = cellText(row.fields[k], cols.find((c) => c.name === k) || {});
  const level = levelOf(G, V, entry, cols, base.set);
  const appr = V.approvers(entry);
  const payload = { ...base, record: row.id, before, link: G.link(base.table_id, row.id), level, approverName: level === 2 ? (V.byOpen(appr.main)?.name || '') : '' };
  delete payload.rows;
  const c = existing || G.store.add({ item: 'changes', kind: 'confirm', to: [to], expiresAt: now() + CONFIRM_MS, payload });
  if (existing) { c.kind = 'confirm'; c.payload = payload; c.state = 'pending'; }
  c.fp = fingerprint({ r: row.id, before, set: base.set });
  G.store.save();
  if (existing) await G.paint(c, confirmChangeCard(T, c)); else await G.sendCard(c, confirmChangeCard(T, c), to);
  return c;
}

export async function press(G, c, action, ev, presser) {
  const T = G.T;
  const p = c.payload;
  if (action === 'discard') { c.state = 'discarded'; G.store.save(); return G.paint(c, doneCard(T.changeTitle(p.table), T.discarded, { template: 'grey' })); }
  const login = G.loginOf(p.slug);
  if (!login) { c.state = 'pending'; G.store.save(); await G.ensureLogin(p.speaker, null); return; }
  const cols = await G.pw.columns(p.slug, p.table_id).catch(() => []);
  if (action === 'pick') {
    const pick = p.rows?.[Number(ev.value?.i)];
    if (!pick) { c.state = 'pending'; G.store.save(); return; }
    const row = await G.pw.get(p.slug, p.table_id, pick.id).catch(() => null);
    if (!row) { c.state = 'failed'; G.store.save(); return G.paint(c, doneCard(T.changeTitle(p.table), T.noRecord, { template: 'grey' })); }
    return confirm(G, p, row, cols, presser.open_id, c);
  }
  if (action !== 'write') return;
  // Before-value drift: read the row again; a moved value redraws the card and writes nothing.
  const row = await G.pw.get(p.slug, p.table_id, p.record).catch(() => null);
  if (!row) { c.state = 'failed'; G.store.save(); return G.paint(c, doneCard(T.changeTitle(p.table), T.noRecord, { template: 'red' })); }
  const moved = Object.keys(p.set).some((k) => cellText(row.fields[k], cols.find((x) => x.name === k) || {}) !== p.before[k]);
  if (moved) {
    G.log('change.before-moved', { card: c.id });
    await confirm(G, p, row, cols, presser.open_id, c);
    await G.tellPrivate(presser.open_id, T.beforeMoved);
    return;
  }
  const V = await G.fresh();
  const entry = V.table(p.table);
  if (!entry) { c.state = 'failed'; G.store.save(); return G.paint(c, doneCard(T.changeTitle(p.table), T.failed(T.lineOff(p.table, 'not in the Table Registry')), { template: 'red' })); }
  if (levelOf(G, V, entry, cols, p.set) === 2) return toApprover(G, c, entry);
  const res = await G.pw.change(p.slug, { table_id: p.table_id, table: p.table, record: p.record }, p.set, login, { modifiedBy: true });
  if (res.state === 'changed') {
    c.state = 'done';
    G.ledger.addWrite({ ref: `gate:${p.chat}:${p.msg}:change`, record: p.record, table: p.table, table_id: p.table_id, by: presser.open_id, slug: p.slug, level: 1, kind: 'change', before: p.before, after: p.set, card: c.id, undone: false });
    G.store.save();
    return G.paint(c, doneCard(T.changeTitle(p.table), `${T.changed(p.link)}\n${T.writtenNote}`, { undo: { c: c.id, a: 'undo' }, T }));
  }
  if (res.state === 'failed' && res.refused) { G.log('change.refused', { card: c.id, code: res.code ?? null }); return toApprover(G, c, entry); }
  if (res.state === 'login') { G.people.dead(p.slug); await G.ensureLogin(p.speaker, null); c.state = 'pending'; G.store.save(); return; }
  if (res.state === 'retry') { c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmChangeCard(T, c), markdown: `${T.retry(res.why)}\n\n${confirmChangeCard(T, c).markdown}` }); }
  c.state = res.state; G.store.save();
  return G.paint(c, doneCard(T.changeTitle(p.table), res.state === 'unconfirmed' ? T.unconfirmed(res.why) : T.failed(res.why), { template: 'red' }));
}

async function toApprover(G, c, entry) {
  const T = G.T;
  const p = c.payload;
  const r = await raiseCR(G, { kind: 'change', entry, fields: p.set, record: p.record, before: p.before, speaker: p.speaker, msg: p.msg, chat: p.chat, speakerCard: c.id });
  if (!r.ok) { c.state = 'pending'; G.store.save(); return G.paint(c, { ...confirmChangeCard(T, c), markdown: `${T.failed(r.why)}\n\n${confirmChangeCard(T, c).markdown}` }); }
  c.state = 'submitted'; G.store.save();
  return G.paint(c, doneCard(T.changeTitle(p.table), T.submitted(r.approverName || T.approverUnknown), { template: 'blue' }));
}

