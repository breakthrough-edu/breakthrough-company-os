// `suggests`: raise a knowledge CR. The bot never writes the wiki.
//
// The page: when the message replies to an answer card (or came from its "suggest a change" button),
// the answer's first source; otherwise one model run picks one label from the page index, or none.
// The Confirmation Card in the speaker's private chat shows their own words exactly as sent, the page
// title, and who it goes to: the brain's Person from the Brain Registry, the Caretaker when that brain
// is Left, the Chief when the page is not known. On their press the bot's own app writes the Requests
// row (Kind Knowledge CR, their words, the page's link, Raised by, Assigned to, Message ID, a Ref) and
// reads it back. No Base login is needed, so this works for a person who never authorized.

import { now } from '#shared/util.mjs';
import { confirmWordsCard, textFormCard, doneCard, fingerprint } from '../cards.mjs';
import { labelled, pickPages } from './answers.mjs';
import { CONFIRM_MS } from './creates.mjs';

// Who a page's change goes to: the brain's Person, its Caretaker when the Person is Left, else the Chief.
export function ownerOf(G, source) {
  const V = G.V();
  if (source) {
    const b = V.brainOf(source.brain);
    if (b && b.status === 'Active' && b.person) return { open_id: b.person, name: V.byOpen(b.person)?.name || source.brain };
    if (b && b.status === 'Left' && b.caretaker) return { open_id: b.caretaker, name: V.byOpen(b.caretaker)?.name || '' };
  }
  const f = V.founder();
  return f ? { open_id: f.open_id, name: f.name } : null;
}

async function confirm(G, { speaker, words, source, msg, chat, existing = null }) {
  const T = G.T;
  const owner = ownerOf(G, source);
  const payload = { kind: 'suggest', words, pageTitle: source?.title || null, link: source?.link || null, to: owner?.open_id || null, toName: owner?.name || '', speaker, msg, chat };
  const c = existing || G.store.add({ item: 'suggests', kind: 'confirm', to: [speaker.open_id], expiresAt: now() + CONFIRM_MS, payload });
  if (existing) { c.kind = 'confirm'; c.payload = payload; c.state = 'pending'; }
  c.fp = fingerprint({ words, link: payload.link });
  G.store.save();
  if (existing) await G.paint(c, confirmWordsCard(T, c)); else await G.sendCard(c, confirmWordsCard(T, c), speaker.open_id);
}

export async function start(G, job) {
  let source = null;
  const parentCard = job.parent ? G.store.all().find((x) => x.item === 'answers' && x.messageId === job.parent) : null;
  if (parentCard) source = parentCard.payload.sources[0] || null;
  else if (G.V().folders.length) {
    const pages = await labelled(G);
    if (pages.length) {
      const pick = await pickPages(G, job.text, pages, 1);
      if (!pick.ok) return { model: pick };
      const p = pick.picked[0];
      if (p) source = { title: p.title, node: p.node, brain: p.brain, link: `${G.web}/wiki/${p.node}` };
    }
  }
  await confirm(G, { speaker: job.person, words: job.text, source, msg: job.id, chat: job.chat });
  await G.replyGroup(job, G.T.sentPrivately);
  return {};
}

// The "suggest a change" button under an answer: a small form in the presser's private chat.
export async function fromAnswer(G, answer, presser) {
  const T = G.T;
  const c = G.store.add({ item: 'suggests', kind: 'form', to: [presser.open_id], expiresAt: now() + CONFIRM_MS,
    payload: { source: answer.payload.sources[0] || null, msg: answer.messageId || answer.payload.msg, chat: answer.payload.chat, speaker: presser } });
  c.fp = fingerprint({ f: c.id });
  G.store.save();
  await G.sendCard(c, textFormCard(T, c, { title: T.suggestTitle, label: T.suggestAsk }), presser.open_id);
}

export async function press(G, c, action, ev, presser) {
  const T = G.T;
  const p = c.payload;
  if (action === 'discard') { c.state = 'discarded'; G.store.save(); return G.paint(c, doneCard(T.suggestTitle, T.discarded, { template: 'grey' })); }
  if (action === 'submit' && c.kind === 'form') {
    const words = String(ev.form_value?.words ?? '').trim().slice(0, 2000);
    if (!words) { c.state = 'pending'; G.store.save(); return; }
    return confirm(G, { speaker: presser, words, source: p.source, msg: `${p.msg}:${c.id}`, chat: p.chat, existing: c });
  }
  if (action !== 'write' || c.kind !== 'confirm') return;
  try {
    const r = await G.requests.raise({ kind: 'Knowledge CR', request: p.words, ref: `suggest:${p.chat}:${p.msg}`, raisedBy: p.speaker.open_id, assignedTo: p.to, link: p.link, messageId: String(p.msg).split(':')[0] });
    c.state = 'done'; G.store.save();
    G.log('suggest.raised', { card: c.id, state: r.state });
    return G.paint(c, doneCard(T.suggestTitle, T.crRaised(p.toName || '?')));
  } catch (err) {
    G.log('suggest.failed', { kind: err.kind || 'other' });
    c.state = 'pending'; G.store.save();
    return G.paint(c, { ...confirmWordsCard(T, c), markdown: `${T.failed('Requests')}\n\n${confirmWordsCard(T, c).markdown}` });
  }
}
