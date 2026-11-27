// The life of a Data CR: a write Lark or the Table
// Registry will not let the speaker make themselves.
//
// One Requests row under the bot's own app (Kind Data CR, Open, Raised by the speaker, Assigned to the
// Approver, or the Data Owner when the table has none; Record blank for a new row), read back;
// then an approval card to that person's private chat. On their press the program writes as them (a new
// row carries Owner = the speaker and the same Source Ref), reads it back, closes the Requests row
// Done and reads that back, and tells the speaker. Decline closes it Declined with their reason. At the
// table's Overdue hours they are reminded; at twice that the same card also goes to the Backup approver
// and the first press wins; after 7 days it closes Expired and the speaker is told. It is never
// approved by itself.

import { now } from '#shared/util.mjs';
import { approveCard, doneCard, fingerprint } from './cards.mjs';

export const APPROVAL_LIMITS = { EXPIRE_MS: 7 * 24 * 3600_000 };

const changeLines = (fields) => Object.entries(fields).map(([k, v]) => `${k}: ${String(v).replace(/[\r\n]+/g, ' ')}`).join('\n');

// Raise the row and send the card. kind: 'create' | 'change'. Returns { ok, approverName, record } or
// { ok: false, why }.
// speakerCard: the speaker's own card (their Confirmation Card, or the Undo card), repainted on the decision
// The Requests row's Link is the record's own link, or the table's for a new row.
export async function raiseCR(G, { kind, entry, fields, record = null, before = null, speaker, msg, chat, n = 0, speakerCard = null }) {
  const V = G.V();
  const who = V.approvers(entry);
  if (!who.main) return { ok: false, why: `${entry.table} has no Approver and no Data Owner` };
  const ref = `cr:${chat}:${msg}:${n}`;
  let r;
  try {
    r = await G.requests.raise({
      kind: 'Data CR', request: kind === 'create' ? `${entry.table}: a new row` : `${entry.table}: change ${Object.keys(fields).join(', ')}`,
      ref, raisedBy: speaker.open_id, assignedTo: who.main, table: entry.table, record, change: changeLines(fields), messageId: msg,
      link: G.link(entry.table_id, record || null),
    });
  } catch (err) {
    G.log('cr.raise-failed', { kind: err.kind || 'other' });
    return { ok: false, why: 'the Requests row could not be written' };
  }
  const approver = V.byOpen(who.main);
  const payload = {
    cr: r.record, ref, kind, table: entry.table, table_id: entry.table_id, fields, record, before,
    speaker, speakerName: speaker.name, approver: who.main, backup: who.backup, overdueHours: who.overdueHours,
    sourceRef: `gate:${chat}:${msg}:${n}`, sentAt: now(), reminded: false, backupSent: false, speakerCard,
  };
  // An Open row with this Ref was there already: its card was sent then; nothing is sent twice.
  const already = G.store.all().find((c) => c.item === 'approval' && c.payload.cr === r.record && !c.payload.main);
  if (already) return { ok: true, approverName: approver?.name || '', record: r.record, again: true };
  const c = G.store.add({ item: 'approval', kind: 'approve', to: [who.main], payload, expiresAt: now() + APPROVAL_LIMITS.EXPIRE_MS });
  c.fp = fingerprint({ cr: r.record, fields });
  G.store.save();
  await G.sendCard(c, approveCard(G.T, c), who.main);
  G.log('cr.raised', { card: c.id, cr: r.record, kind, by: speaker.open_id, ref, table: entry.table_id, record });
  return { ok: true, approverName: approver?.name || '', record: r.record };
}

const mainOf = (G, c) => (c.payload.main ? G.store.get(c.payload.main) : c);
const allOf = (G, main) => G.store.all().filter((x) => x.id === main.id || x.payload?.main === main.id);

async function finishAll(G, main, rendered, state) {
  for (const x of allOf(G, main)) {
    x.state = state;
    await G.paint(x, rendered);
  }
  G.store.save();
}

// The speaker's own card said "sent, waiting for <approver>"; on the decision it says what happened.
async function repaintSpeaker(G, main, state, markdown, template) {
  const p = main.payload;
  const sc = p.speakerCard ? G.store.get(p.speakerCard) : null;
  if (!sc || sc.state !== 'submitted') return;
  sc.state = state;
  G.store.save();
  const title = p.kind === 'create' ? G.T.createTitle(p.table) : G.T.changeTitle(p.table);
  await G.paint(sc, doneCard(title, markdown, { template }));
  G.log('cr.speaker-card', { card: sc.id, state });
}
const nameOf = (G, openId, fallback) => G.V()?.byOpen?.(openId)?.name || fallback || G.T.approverUnknown;

// The card a press acts on: a Backup approver's copy acts on the first card, so the first press wins.
export const targetOf = (G, c) => mainOf(G, c);

// A press on an approval card (the Approver, or the Backup approver once they were sent it). `main` is the
// first card, already claimed by the dispatcher.
export async function press(G, main, action, ev, presser) {
  const T = G.T;
  const p = main.payload;
  if (action === 'decline') {
    const reason = String(ev.form_value?.reason ?? '').trim().slice(0, 500);
    try { await G.requests.close(p.cr, { status: 'Declined', outcome: reason || 'Declined by the approver', closedBy: presser.open_id }); } catch (err) { G.log('cr.close-failed', { kind: err.kind || 'other' }); main.state = 'pending'; G.store.save(); return; }
    G.log('decision.decline', { card: main.id, by: presser.open_id, cr: p.cr, ref: p.ref, table: p.table_id, record: p.record });
    await finishAll(G, main, doneCard(T.approveTitle(p.table), T.declined, { template: 'grey' }), 'declined');
    await repaintSpeaker(G, main, 'declined', T.cardDeclined(nameOf(G, presser.open_id, presser.name), reason), 'grey');
    await G.tellPrivate(p.speaker.open_id, T.toldDeclined(p.table, reason));
    return;
  }
  if (action !== 'approve') return;
  // A press that needs the approver's login first is kept, and acted on once it is made.
  const resume = { after: () => G.resumePress?.(main.id, 'approve', ev, presser) };
  const slug = await G.ensureLogin(presser, null, resume);
  if (!slug) { main.state = 'pending'; G.store.save(); return; }
  const login = G.loginOf(slug);
  let res;
  if (p.kind === 'create') {
    const row = { id: main.id, table_id: p.table_id, table: p.table, ref: p.sourceRef, fields: p.fields };
    res = await G.pw.write(slug, row, login, { extra: { Owner: [{ id: p.speaker.open_id }] } });
  } else {
    res = await G.pw.change(slug, { table_id: p.table_id, table: p.table, record: p.record }, p.fields, login, { modifiedBy: true, allowStamps: 'Void' in p.fields ? ['Void'] : [] });
  }
  if (res.state === 'login') { G.people.dead(slug); main.state = 'pending'; G.store.save(); await G.ensureLogin(presser, null, resume); return; }
  if (res.state === 'retry') { main.state = 'pending'; G.store.save(); return G.paint(main, { ...approveCard(T, main), markdown: `${T.retry(res.why)}\n\n${approveCard(T, main).markdown}` }); }
  if (res.state !== 'written' && res.state !== 'changed') {
    await finishAll(G, main, doneCard(T.approveTitle(p.table), res.state === 'unconfirmed' ? T.unconfirmed(res.why) : T.failed(res.why), { template: 'red' }), res.state);
    return;
  }
  G.log('decision.approve', { card: main.id, by: presser.open_id, cr: p.cr, ref: p.ref, table: p.table_id, record: res.record });
  const link = G.link(p.table_id, res.record);
  try { await G.requests.close(p.cr, { status: 'Done', outcome: `record ${res.record}`, closedBy: presser.open_id }); } catch (err) { G.log('cr.close-failed', { kind: err.kind || 'other' }); }
  G.ledger.addWrite({ ref: p.sourceRef, record: res.record, table: p.table, table_id: p.table_id, by: presser.open_id, level: 2, kind: p.kind, card: main.id });
  await finishAll(G, main, doneCard(T.approveTitle(p.table), T.approved(link)), 'done');
  await repaintSpeaker(G, main, 'approved', T.cardApproved(nameOf(G, presser.open_id, presser.name), link), 'green');
  await G.tellPrivate(p.speaker.open_id, T.toldApproved(p.table, link));
}

// Every tick: reminders, the Backup approver, expiry. Never an approval.
export async function tick(G) {
  const T = G.T;
  const t = now();
  for (const c of G.store.all()) {
    if (c.item !== 'approval' || c.payload.main || c.state !== 'pending') continue;
    const p = c.payload;
    const h = (p.overdueHours || 24) * 3600_000;
    if (t - p.sentAt >= APPROVAL_LIMITS.EXPIRE_MS) {
      try { await G.requests.close(p.cr, { status: 'Expired', outcome: 'Nobody approved it within 7 days' }); } catch (err) { G.log('cr.close-failed', { kind: err.kind || 'other' }); continue; }
      await finishAll(G, c, doneCard(T.approveTitle(p.table), T.expired, { template: 'grey' }), 'expired');
      await repaintSpeaker(G, c, 'expired', T.cardExpired, 'grey');
      await G.tellPrivate(p.speaker.open_id, T.toldExpired(p.table));
      G.log('cr.expired', { card: c.id });
      continue;
    }
    if (!p.reminded && t - p.sentAt >= h) {
      p.reminded = true; G.store.save();
      await G.tellPrivate(p.approver, T.reminder(p.table));
      G.log('cr.reminded', { card: c.id });
    }
    if (!p.backupSent && p.backup && t - p.sentAt >= 2 * h) {
      p.backupSent = true; G.store.save();
      const b = G.store.add({ item: 'approval', kind: 'approve', to: [p.backup], payload: { ...p, main: c.id }, expiresAt: c.expiresAt });
      b.fp = c.fp; G.store.save();
      c.to = [...new Set([...c.to, p.backup])];
      await G.sendCard(b, approveCard(T, b), p.backup);
      G.log('cr.backup-sent', { card: c.id });
    }
  }
}
