// The small core every card daemon shares: the checks
// at the top of a press, the single-use claim written to disk before anything runs, the repaint
// that never throws, the inflight set that `settled()` waits on, and the startup recovery of a
// claim the daemon died holding. Lifted out of the Remote Port's cards.mjs when the Watcher's
// batch cards became the second user; the Remote Port's behaviour is unchanged (its suite is
// re-run in the same commit).
//
// Ported from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/approval.mjs): the press
// checks, the claim before the run, the repaint that never throws.

import { iso } from './util.mjs';

// Lark sometimes hands action_value over as a string, and sometimes as a string of a string.
export function parseActionValue(v) {
  if (typeof v === 'string') { try { v = JSON.parse(v); } catch { v = null; } }
  if (typeof v === 'string') { try { v = JSON.parse(v); } catch { v = null; } }
  return v && typeof v === 'object' ? v : null;
}

// The checks that come before anything about the card itself: who pressed, in which chat, and
// whether this exact tap was seen before (Lark redelivers). A tap is remembered before it is
// acted on, so a redelivery during a slow write is refused.
//   isOperator(open_id) -> bool     chatOk(chat_id) -> bool (or null: any chat)
// Returns { status } when refused, else { value } (the parsed action_value, or null).
export function admitPress(ev, { isOperator, chatOk = null, taps, save, log }) {
  if (!ev || !isOperator(ev.operator_id)) { log('card.press-refused', { why: 'operator' }); return { status: 'wrong-operator' }; }
  if (ev.chat_id && chatOk && !chatOk(ev.chat_id)) { log('card.press-refused', { why: 'chat' }); return { status: 'wrong-chat' }; }
  if (ev.event_id && taps.includes(ev.event_id)) { log('card.press-duplicate', {}); return { status: 'duplicate-tap' }; }
  if (ev.event_id) { taps.push(ev.event_id); save(); }
  return { value: parseActionValue(ev.action_value) };
}

// The claim: single use, on disk before anything runs. The caller must not await between its
// own checks and this call, so a second press finds the item claimed.
export function claim(item, save, extra = {}) {
  Object.assign(item, { state: 'claimed', claimedAt: iso(), attempts: (item.attempts || 0) + 1, ...extra });
  save();
  return item.attempts;
}

// Repaint a sent card in place (`card` is the card, or a function that renders it inside the
// try). Never throws: a card that could not be repainted is logged, and the state on disk stays
// the truth.
export async function paintCard({ lark, item, card, save, log, logKey = 'card.repaint-failed', idField = 'draft' }) {
  if (!item.cardId) return false;
  item.seq = (item.seq || 1) + 1;
  save();
  try { await lark.updateCard(item.cardId, typeof card === 'function' ? card() : card, item.seq); return true; } catch (err) { log(logKey, { [idField]: item.id, code: err.code }); return false; }
}

// Every press runs inside this set; `settled()` lets a shutdown or a test wait for them all.
// `run` must never reject (the caller turns errors into a status).
export function createInflight() {
  const inflight = new Set();
  return {
    track(run) {
      const p = run();
      inflight.add(p); p.finally(() => inflight.delete(p));
      return p;
    },
    settled: () => Promise.allSettled([...inflight]),
  };
}

// At startup: an item left `claimed` means the daemon died while acting on it. It goes back to
// `pending` with the caller's words, and is never acted on again without a new press.
export function recoverClaimed(items, lastError, save) {
  const touched = [];
  for (const d of items) {
    if (d.state === 'claimed') { Object.assign(d, { state: 'pending', lastError }); touched.push(d); }
  }
  if (touched.length) save();
  return touched;
}
