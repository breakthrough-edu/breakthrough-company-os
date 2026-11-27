// A problem report from a private chat: someone on the Staff Roster
// writes to the Support bot; their words come back to them on a card, as they are; only their own
// press of Send puts the words into Requests (so a stray "hi" never becomes a ticket). Nothing is
// taken in a group, and nobody off the roster gets a card.
//
// One open card per person: what they write while it waits is added to it (a problem typed over
// three messages is one ticket). The card expires 24 hours after its last words (as a speaker's own
// card does on a Gate bot); an expired or cancelled card sends nothing.
//
// The state file (state/tickets.json, 0600) holds the words of a card that is still open, because
// the card has to be redrawn with them; they are cleared from it once the card is sent, cancelled
// or expired (the Requests row holds them from then on). The log never holds them.
//
//   createTickets({ cfg, paths, lark, log, w, hooks, limits })
//     hooks.route()            -> { open_id, name } the Super Admin (or the Chief), or null
//     hooks.member(open_id)    -> the person's Active roster row, or null (checked again on the press)
//     hooks.raise(ticket)      -> { state, record }   the Requests row (requests.mjs raise)
//     hooks.announce(record)   -> Promise             tell the Super Admin, link only
//   handleMessage(person, msg) person { open_id, name, chat_id }; msg from shared/material.mjs normalise
//   handlePress(ev)            -> { status }
//   sweep()                    expire and prune
//   pending(), settled(), state, save

import { join } from 'node:path';
import { readJson, writeJsonAtomic, now, newId } from '#shared/util.mjs';
import { admitPress, claim, paintCard, createInflight, recoverClaimed } from '#shared/card-core.mjs';

export const TICKET_LIMITS = {
  TTL_MS: 24 * 3600_000,
  KEEP_MS: 30 * 24 * 3600_000,
  MAX_CHARS: 4000,
  TAPS_KEPT: 500,
};

// The words of a text or rich-text message; null for anything else (an image, a file, a sticker).
export function wordsOf(msg) {
  const type = msg.message_type;
  if (type !== 'text' && type !== 'post') return null;
  let c = msg.content;
  try {
    const o = JSON.parse(c);
    if (o && typeof o === 'object') {
      if (typeof o.text === 'string') c = o.text;
      else {
        const blocks = o.content || o.zh_cn?.content || o.en_us?.content || [];
        c = [o.title, ...blocks.map((line) => (Array.isArray(line) ? line.map((x) => x.text || '').join('') : ''))].filter(Boolean).join('\n');
      }
    }
  } catch {}
  const t = String(c ?? '').trim();
  return t || null;
}

export function createTickets({ cfg, paths, lark, log, w, hooks, limits = {} }) {
  const L = { ...TICKET_LIMITS, ...limits };
  const file = join(paths.state, 'tickets.json');
  const S = readJson(file, null) || {};
  S.tickets ||= {};
  S.taps ||= [];
  S.chats ||= {};
  const save = () => {
    if (S.taps.length > L.TAPS_KEPT) S.taps.splice(0, S.taps.length - L.TAPS_KEPT);
    writeJsonAtomic(file, S);
  };
  const inflight = createInflight();

  const card = (t) => {
    if (t.state === 'sent') return { title: w.sentTitle, markdown: w.sent(t.to_name || '?'), template: 'green' };
    if (t.state === 'cancelled') return { title: w.cancelledTitle, markdown: w.cancelled, template: 'grey' };
    if (t.state === 'expired') return { title: w.expiredTitle, markdown: w.expired, template: 'grey' };
    const body = w.ticketBody(t.text, t.to_name || '?') + (t.lastError ? `\n\n${w.failed}` : '');
    return {
      title: t.lastError ? w.failedTitle : w.ticketTitle, markdown: body, template: 'orange',
      buttons: [
        { text: w.send, type: 'primary', value: { t: t.id, a: 'send' } },
        { text: w.cancel, value: { t: t.id, a: 'cancel' } },
      ],
    };
  };
  const paint = (t) => paintCard({ lark, item: t, card: () => card(t), save, log, logKey: 'ticket.repaint-failed', idField: 'ticket' });
  const live = (t) => t.state === 'pending' && now() - t.updatedAt < L.TTL_MS;
  // Only a card he can see takes more words: a ticket whose card never landed is left alone.
  const openFor = (openId) => Object.values(S.tickets).find((t) => t.from === openId && live(t) && t.cardId) || null;
  // Once a card is closed its words are not kept here: the Requests row (when sent) holds them.
  const forget = (t) => { t.text = null; };

  async function handleMessage(person, msg) {
    S.chats[person.open_id] = { chat_id: person.chat_id, last: Math.max(S.chats[person.open_id]?.last || 0, msg.create_time || now()) };
    const words = wordsOf(msg);
    if (!words) {
      save();
      log('ticket.not-words', { msg: msg.message_id, type: msg.message_type || 'unknown' });
      try { await lark.send(w.wordsOnly, { to: { chat_id: person.chat_id }, idempotencyKey: `words:${msg.message_id}` }); } catch (err) { log('ticket.reply-failed', { code: err.code }); }
      return { status: 'not-words' };
    }
    const to = hooks.route();
    if (!to) {
      save();
      log('ticket.no-route', { msg: msg.message_id });
      try { await lark.send(w.noRoute, { to: { chat_id: person.chat_id }, idempotencyKey: `noroute:${msg.message_id}` }); } catch (err) { log('ticket.reply-failed', { code: err.code }); }
      return { status: 'no-route' };
    }
    const open = openFor(person.open_id);
    if (open && open.text !== null && (open.text.length + words.length) < L.MAX_CHARS) {
      open.text = `${open.text}\n${words}`;
      open.message_ids.push(msg.message_id);
      open.updatedAt = now();
      Object.assign(open, { to: to.open_id, to_name: to.name });
      save();
      await paint(open);
      log('ticket.added', { ticket: open.id, msg: msg.message_id, parts: open.message_ids.length });
      return { status: 'added', ticket: open.id };
    }
    const t = {
      id: newId('t'), from: person.open_id, name: person.name || null, chat_id: person.chat_id, message_ids: [msg.message_id],
      text: words.slice(0, L.MAX_CHARS), at: now(), updatedAt: now(), state: 'pending', to: to.open_id, to_name: to.name, seq: 1,
    };
    S.tickets[t.id] = t;
    save();
    try {
      const sent = await lark.sendCard(card(t), { to: { chat_id: person.chat_id }, idempotencyKey: `ticket:${t.id}` });
      Object.assign(t, { cardId: sent.cardId, messageId: sent.messageId });
      save();
      log('ticket.card', { ticket: t.id, msg: msg.message_id });
      return { status: 'card', ticket: t.id };
    } catch (err) {
      // No card, nothing to press: the ticket is dropped and he is told nothing went out.
      t.state = 'cancelled';
      forget(t);
      save();
      log('ticket.card-failed', { ticket: t.id, code: err.code });
      return { status: 'card-failed' };
    }
  }

  function handlePress(ev) {
    const admitted = admitPress(ev, { isOperator: (op) => Boolean(op && hooks.member(op)), taps: S.taps, save, log });
    if (admitted.status) return { status: admitted.status };
    const v = admitted.value || {};
    const t = S.tickets[v.t];
    if (!t) { log('ticket.press-unknown', {}); return { status: 'unknown' }; }
    if (ev.operator_id !== t.from) { log('card.press-refused', { why: 'not-the-reporter', ticket: t.id }); return { status: 'wrong-operator' }; }
    if (ev.chat_id && ev.chat_id !== t.chat_id) { log('card.press-refused', { why: 'chat', ticket: t.id }); return { status: 'wrong-chat' }; }
    if (ev.message_id && t.messageId && ev.message_id !== t.messageId) { log('card.press-refused', { why: 'message', ticket: t.id }); return { status: 'wrong-message' }; }
    if (t.state !== 'pending') { log('ticket.press-late', { ticket: t.id, state: t.state }); return { status: t.state }; }
    if (!live(t)) {
      t.state = 'expired';
      forget(t);
      save();
      inflight.track(async () => { await paint(t); });
      return { status: 'expired' };
    }
    if (v.a === 'cancel') {
      t.state = 'cancelled';
      forget(t);
      save();
      log('ticket.cancelled', { ticket: t.id });
      inflight.track(async () => { await paint(t); });
      return { status: 'cancelled' };
    }
    if (v.a !== 'send') return { status: 'unknown-action' };
    // Single use, on disk before anything runs (card-core): a second press finds it claimed.
    claim(t, save);
    inflight.track(async () => {
      try {
        const r = await hooks.raise(t);
        Object.assign(t, { state: 'sent', record: r.record, sentAt: now(), lastError: null });
        forget(t);
        save();
        log('ticket.sent', { ticket: t.id, record: r.record, how: r.state });
        await paint(t);
        try { await hooks.announce(r.record); } catch (err) { log('ticket.announce-failed', { record: r.record, code: err.code ?? err.kind ?? null }); }
      } catch (err) {
        Object.assign(t, { state: 'pending', lastError: err.kind || err.code || err.name });
        save();
        log('ticket.raise-failed', { ticket: t.id, kind: err.kind || null, code: err.code ?? null });
        await paint(t);
      }
    });
    return { status: 'sending' };
  }

  async function sweep() {
    const t0 = now();
    for (const t of Object.values(S.tickets)) {
      if (t.state === 'pending' && t0 - t.updatedAt >= L.TTL_MS) {
        t.state = 'expired';
        forget(t);
        save();
        log('ticket.expired', { ticket: t.id });
        await paint(t);
      } else if (['sent', 'cancelled', 'expired'].includes(t.state) && t0 - t.updatedAt >= L.KEEP_MS) {
        delete S.tickets[t.id];
        save();
      }
    }
  }

  // At start: a ticket left claimed means the daemon died while raising it. It goes back to
  // pending and waits for a new press; the Ref finds a row that did land, so it is never doubled.
  const recovered = recoverClaimed(Object.values(S.tickets), null, save);

  return {
    state: S, save, handleMessage, handlePress, sweep, recovered,
    pending: () => Object.values(S.tickets).filter((t) => t.state === 'pending').length,
    settled: inflight.settled,
  };
}
