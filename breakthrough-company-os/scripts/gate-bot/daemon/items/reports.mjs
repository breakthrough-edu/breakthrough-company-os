// `reports`: report a problem. Two ways in:
//   the "report a problem" button under one of this bot's cards in the group: any Active roster member
//     may press it, and the press is the confirmation, no second card;
//   a typed report the routing run recognises: a Confirmation Card with their words, then the row.
// The bot's own app writes the Requests row (Kind System problem, Open, Raised by the presser,
// Assigned to the Super Admin from the roster, Raised through, Message ID of the bot message concerned,
// Ref problem:<message id>:<presser>) and reads it back. The Support bot carries it on; the
// Gate bot sends nothing to another bot.

import { now } from '#shared/util.mjs';
import { confirmWordsCard, doneCard, fingerprint } from '../cards.mjs';
import { CONFIRM_MS } from './creates.mjs';

async function raise(G, { words, messageId, presser }) {
  const sa = G.V().superAdmin();
  return G.requests.raise({
    kind: 'System problem', request: words || `${G.cfg.name}: a person reported a problem with one of its messages`,
    ref: `problem:${messageId}:${presser.open_id}`, raisedBy: presser.open_id, assignedTo: sa?.open_id || null, messageId,
  });
}

export async function fromButton(G, card, presser) {
  try {
    const r = await raise(G, { words: null, messageId: card.messageId || card.payload?.msg, presser });
    G.log('report.raised', { card: card.id, state: r.state });
    await G.tellPrivate(presser.open_id, G.T.reported);
  } catch (err) {
    G.log('report.failed', { kind: err.kind || 'other' });
    await G.tellPrivate(presser.open_id, G.T.failed('Requests'));
  }
}

export async function start(G, job) {
  const T = G.T;
  const sa = G.V().superAdmin();
  const c = G.store.add({ item: 'reports', kind: 'confirm', to: [job.person.open_id], expiresAt: now() + CONFIRM_MS,
    payload: { kind: 'report', words: job.text, toName: sa?.name || '', speaker: job.person, msg: job.id, chat: job.chat } });
  c.fp = fingerprint({ w: job.text });
  G.store.save();
  await G.sendCard(c, confirmWordsCard(T, c), job.person.open_id);
  await G.replyGroup(job, T.sentPrivately);
  return {};
}

export async function press(G, c, action, ev, presser) {
  const T = G.T;
  const p = c.payload;
  if (action === 'discard') { c.state = 'discarded'; G.store.save(); return G.paint(c, doneCard(T.reportTitle, T.discarded, { template: 'grey' })); }
  if (action !== 'write') return;
  try {
    await raise(G, { words: p.words, messageId: p.msg, presser: p.speaker });
    c.state = 'done'; G.store.save();
    return G.paint(c, doneCard(T.reportTitle, T.reported));
  } catch (err) {
    G.log('report.failed', { kind: err.kind || 'other' });
    c.state = 'pending'; G.store.save();
    return G.paint(c, { ...confirmWordsCard(T, c), markdown: `${T.failed('Requests')}\n\n${confirmWordsCard(T, c).markdown}` });
  }
}
