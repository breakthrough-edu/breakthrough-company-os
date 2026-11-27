// Who may speak to a Gate bot, decided by the program before any model sees a word (a hard gate the
// kit ships with). The order for one message: (1) the event is a group message in this bot's own Chat from a
// user; (2) it @mentions the bot or replies to a message the bot sent; (3) its id is new to the ledger,
// on disk before anything else (the caller); (4) the sender is Active on the Staff Roster; (5) the
// per-person hourly limit and the Claude circuit breaker; (6) the queue. A typed private message gets
// one fixed line naming the group; card presses in a private chat are not messages (cards.mjs).

import { readJson, writeJsonAtomic, now } from '#shared/util.mjs';

// The sender's ids, whatever lark-cli's event shape: a compact `sender_id` string (an open_id), an
// object with open_id / union_id, or the raw event's sender.sender_id.
export function senderIds(ev) {
  const s = ev?.sender_id ?? ev?.sender?.sender_id ?? ev?.event?.sender?.sender_id ?? null;
  const openId = typeof s === 'string' ? s : s?.open_id || ev?.sender_open_id || ev?.sender?.open_id || null;
  const unionId = (typeof s === 'object' && s?.union_id) || ev?.sender_union_id || ev?.union_id || null;
  return { openId, unionId };
}

// The open_ids a message @mentions (Lark's `mentions`, in either shape).
export function mentionedIds(ev) {
  const list = ev?.mentions ?? ev?.message?.mentions ?? ev?.event?.message?.mentions ?? [];
  return (Array.isArray(list) ? list : []).map((m) => (typeof m?.id === 'string' ? m.id : m?.id?.open_id || m?.open_id || null)).filter(Boolean);
}

// What the program does with one event, before the ledger: { act: 'drop'|'private'|'take', why }.
export function classify(ev, { chat, botOpenId, botMessages = new Set() }) {
  const type = ev?.chat_type || '';
  const senderType = ev?.sender_type || ev?.sender?.sender_type || '';
  const { openId } = senderIds(ev);
  if (senderType && senderType !== 'user') return { act: 'drop', why: 'sender' };
  if (!openId) return { act: 'drop', why: 'no-sender' };
  if (type === 'p2p') return { act: 'private', why: 'private' };
  if (ev?.chat_id !== chat) return { act: 'drop', why: 'chat' };
  if (type && type !== 'group') return { act: 'drop', why: 'chat-type' };
  const parent = ev?.parent_id || ev?.root_id || null;
  const toBot = (botOpenId && mentionedIds(ev).includes(botOpenId)) || (parent && botMessages.has(parent));
  if (!toBot) return { act: 'drop', why: 'mention' };
  return { act: 'take', why: null };
}

// The text a person typed, with the @mentions taken out, and whether that is all. lark-cli
// 1.0.97 renders a mention by its name ("@Sales Gate", a bare mention picked from Lark's list, as a live
// test showed), not only by its key (`@_user_1`), so each mention's name goes too.
export function typedText(msg, mentions = null) {
  let t = String(msg.content ?? '');
  try { const o = JSON.parse(t); if (o && typeof o.text === 'string') t = o.text; } catch {}
  const list = Array.isArray(mentions) ? mentions : (Array.isArray(msg?.raw?.mentions) ? msg.raw.mentions : []);
  const names = [...new Set(list.map((m) => String(m?.name || '').trim()).filter(Boolean))].sort((a, b) => b.length - a.length);
  for (const n of names) t = t.split(`@${n}`).join(' ');
  t = t.replace(/@_user_\d+/g, '').replace(/@_all/g, '').trim();
  return { text: t, onlyMention: t.length === 0 };
}

// The per-person hourly limit and the Claude circuit breaker (30 an hour; 5 failed runs in 10
// minutes), kept in state/rate.json so a restart does not reset them.
export function createLimits(file, { perHour = 30, breakerFailures = 5, breakerMinutes = 10 } = {}) {
  const S = readJson(file, null) || {};
  S.people ||= {};
  S.fails ||= [];
  S.told ||= {};
  const save = () => writeJsonAtomic(file, S);
  const hour = 3600_000;
  return {
    // true when this person may send one more message this hour; the message is counted.
    take(openId, t = now()) {
      const list = (S.people[openId] || []).filter((x) => t - x < hour);
      if (list.length >= perHour) { S.people[openId] = list; save(); return false; }
      list.push(t); S.people[openId] = list; save();
      return true;
    },
    // Once per key per window: the refusal lines are said once, never in a loop.
    once(key, windowMs, t = now()) {
      if (S.told[key] && t - S.told[key] < windowMs) return false;
      S.told[key] = t;
      for (const [k, v] of Object.entries(S.told)) if (t - v > 7 * 24 * hour) delete S.told[k];
      save();
      return true;
    },
    fail(t = now()) { S.fails = [...S.fails.filter((x) => t - x < breakerMinutes * 60_000), t]; save(); },
    ok() { if (S.fails.length) { S.fails = []; save(); } },
    open: (t = now()) => S.fails.filter((x) => t - x < breakerMinutes * 60_000).length >= breakerFailures,
    raw: S,
  };
}
