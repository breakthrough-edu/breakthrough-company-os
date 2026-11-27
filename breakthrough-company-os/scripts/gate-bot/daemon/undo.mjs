// Undo: first-level writes only (a create or a change the speaker
// made themselves, never one that went through an Approver), only the person who pressed, once, within 24
// hours.
//   a create: Void is ticked on the row as the presser, read back; the row is never deleted;
//   a change: the value the cell held before, recorded at write time, is put back as the presser, read
//     back. If the cell changed again since (it no longer holds what was written), the undo is refused
//     and the person is told to raise a CR.
// If Lark refuses the undo, it falls back to a Data CR. The ledger entry is
// marked undone once, on disk, before the card is repainted.

import { now } from '#shared/util.mjs';
import { cellMatches, toCell } from '#shared/person-base.mjs';
import { doneCard } from './cards.mjs';
import { raiseCR } from './approvals.mjs';

export const UNDO_MS = 24 * 3600_000;

export function undoProblem(T, w, presserOpenId, t = now()) {
  if (!w) return T.staleCard;
  if (w.level !== 1) return T.undoNotFirst;
  if (w.by !== presserOpenId) return T.undoNotYours;
  if (w.undone) return T.undoUsed;
  if (t - w.at >= UNDO_MS) return T.undoTooLate;
  return null;
}

export async function press(G, c, presser) {
  const T = G.T;
  const title = c.item === 'changes' ? T.changeTitle(c.payload.table) : T.createTitle(c.payload.table);
  const w = G.ledger.raw.writes.find((x) => x.card === c.id && x.level === 1);
  const why = undoProblem(T, w, presser.open_id);
  if (why) {
    G.log('undo.refused', { card: c.id, level: w?.level ?? null, used: Boolean(w?.undone), late: Boolean(w && now() - w.at >= UNDO_MS), other: Boolean(w && w.by !== presser.open_id) });
    c.state = 'done'; G.store.save();
    await G.tellPrivate(presser.open_id, T.undoRefused(why));
    // Repainted without the button once it can never be used again.
    if (w && (w.undone || now() - w.at >= UNDO_MS)) await G.paint(c, doneCard(title, T.undoRefused(why), { template: 'grey' }));
    return;
  }
  const login = G.loginOf(w.slug);
  if (!login) { c.state = 'done'; G.store.save(); await G.ensureLogin(presser, null); return; }
  const target = { table_id: w.table_id, table: w.table, record: w.record };
  let res;
  if (w.kind === 'create') {
    res = await G.pw.change(w.slug, target, { Void: true }, login, { allowStamps: ['Void'], modifiedBy: true });
  } else {
    const cols = await G.pw.columns(w.slug, w.table_id).catch(() => []);
    const row = await G.pw.get(w.slug, w.table_id, w.record).catch(() => null);
    const same = row && Object.entries(w.after).every(([k, v]) => {
      const col = cols.find((x) => x.name === k) || {};
      return cellMatches(toCell(v, col), row.fields[k], col);
    });
    if (!same) {
      c.state = 'done'; G.store.save();
      await G.tellPrivate(presser.open_id, T.undoRefused(T.undoChanged));
      return G.paint(c, doneCard(title, T.undoRefused(T.undoChanged), { template: 'grey' }));
    }
    res = await G.pw.change(w.slug, target, w.before, login, { modifiedBy: true });
  }
  if (res.state === 'changed') {
    w.undone = true; w.undoneAt = now(); G.ledger.save();
    c.state = 'undone'; G.store.save();
    G.log('undo.done', { card: c.id, kind: w.kind });
    return G.paint(c, doneCard(title, w.kind === 'create' ? `${T.undone} ${T.undoVoid}` : T.undone, { template: 'grey' }));
  }
  if (res.state === 'failed' && res.refused) {
    const entry = G.V().table(w.table);
    const fields = w.kind === 'create' ? { Void: 'true' } : w.before;
    const r = entry ? await raiseCR(G, { kind: 'change', entry, fields, record: w.record, before: w.kind === 'create' ? { Void: '' } : w.after, speaker: presser, msg: `undo-${c.id}`, chat: c.payload.chat }) : { ok: false };
    w.undone = true; w.undoneAt = now(); w.undoCR = r.record || null; G.ledger.save();
    c.state = 'done'; G.store.save();
    return G.paint(c, doneCard(title, r.ok ? T.submitted(r.approverName || T.approverUnknown) : T.failed(res.why), { template: r.ok ? 'blue' : 'red' }));
  }
  c.state = 'done'; G.store.save();
  await G.tellPrivate(presser.open_id, res.state === 'unconfirmed' ? T.unconfirmed(res.why) : T.failed(res.why));
}
