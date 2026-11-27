// Route d (the fallback): a paired person forwards text, photos, PDFs or a merged
// forward into the Watcher bot's private chat, and it is drafted like a WhatsApp message, on the
// same batch card. Only the private chat of a paired person counts; anything else the bot hears
// (a group, a stranger, another app) is dropped and counted, never read.
//
// Identity: `lark:<message_id>` (a merged forward's images get `:<n>` after it).

import { join } from 'node:path';
import { mkdirSync, existsSync, statSync } from 'node:fs';
import { extname } from 'node:path';
import { normalise, resourceKeys } from '#shared/material.mjs';
import { createHash } from 'node:crypto';

const IMAGE_EXT = new Set(['.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic']);
const hash = (s) => createHash('sha256').update(String(s)).digest('hex').slice(0, 16);

// Which paired person sent this, in their own private chat with the bot; null for anything else.
export function senderOf(raw, people) {
  const m = normalise(raw, { chat_id: null });
  if (!m.message_id || m.chat_type !== 'p2p') return null;
  if (m.sender_type && m.sender_type !== 'user') return null;
  const hit = Object.entries(people || {}).find(([, p]) => p.open_id && p.open_id === m.sender_id && p.chat_id && p.chat_id === m.chat_id);
  return hit ? { slug: hit[0], person: hit[1], msg: m } : null;
}

const kindOfFile = (name) => {
  const ext = extname(String(name || '')).toLowerCase();
  if (ext === '.pdf') return 'pdf';
  if (IMAGE_EXT.has(ext)) return 'image';
  return 'document';
};

const textFromPost = (content) => {
  try {
    const o = JSON.parse(content);
    const blocks = o.content || o.zh_cn?.content || o.en_us?.content || [];
    const lines = blocks.map((line) => (Array.isArray(line) ? line.map((x) => x.text || '').join('') : '')).filter(Boolean);
    return [o.title, ...lines].filter(Boolean).join('\n');
  } catch { return content; }
};

// One Lark message into material items. Downloads land in media/lark/<message_id>/.
export async function toMaterialFromLark(msg, { channel, sender, lark, paths, log }) {
  const id = `lark:${msg.message_id}`;
  const base = { channel, source: 'lark', key: { message_id: msg.message_id }, sender, sentAt: msg.create_time || null, media: null, missingMedia: false };
  const dir = join(paths.media, 'lark', msg.message_id.replace(/[^\w-]/g, '_'));
  const fetch = async (key, type, name) => {
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    try {
      await lark.download(msg.message_id, key, type, name, dir);
      const p = join(dir, name);
      if (existsSync(p) && statSync(p).isFile()) return { path: p, ext: extname(p).toLowerCase() };
    } catch (err) { log('lark.download-failed', { msg: msg.message_id, type, code: err.code }); }
    return null;
  };
  const type = msg.message_type;
  if (type === 'text') return [{ ...base, id, kind: 'text', text: msg.content, hash: hash(msg.content) }];
  if (type === 'post') {
    const text = textFromPost(msg.content);
    const out = [{ ...base, id, kind: 'text', text, hash: hash(text) }];
    let n = 0;
    for (const k of resourceKeys(msg.raw).filter((x) => x.type === 'image')) {
      n += 1;
      const media = await fetch(k.key, 'image', `image-${n}.png`);
      out.push({ ...base, id: `${id}:${n}`, kind: 'image', text: '', media, missingMedia: !media, hash: hash(`${id}:${n}`) });
    }
    return out;
  }
  if (type === 'image' || type === 'file') {
    let keys = resourceKeys(msg.raw);
    if (!keys.length) { try { keys = resourceKeys((await lark.mget([msg.message_id]))[0] || {}); } catch {} }
    const k = keys[0];
    if (!k) return [{ ...base, id, kind: type === 'image' ? 'image' : 'document', text: '', missingMedia: true, hash: hash(id) }];
    const name = k.type === 'image' ? 'image.png' : String(k.name || 'file').replace(/[^\w.\-一-鿿]/g, '_').replace(/^\.+/, '').slice(0, 80) || 'file';
    const media = await fetch(k.key, k.type, name);
    return [{ ...base, id, kind: k.type === 'image' ? 'image' : kindOfFile(name), text: k.name || '', media, missingMedia: !media, hash: hash(`${id}:${name}`) }];
  }
  if (type === 'merge_forward') {
    let got = [];
    try { got = await lark.mget([msg.message_id]); } catch (err) { log('lark.mget-failed', { msg: msg.message_id, code: err.code }); }
    const self = got.find((c) => (c.message_id || c.id) === msg.message_id);
    const kids = got.filter((c) => (c.message_id || c.id) !== msg.message_id);
    const text = kids.length
      ? kids.map((c) => `${c.sender?.name || 'someone'}: ${typeof c.content === 'string' ? c.content : JSON.stringify(c.content ?? '')}`).join('\n')
      : (self && typeof self.content === 'string' ? self.content : msg.content);
    const out = [{ ...base, id, kind: 'text', text, hash: hash(text) }];
    let n = 0;
    for (const c of kids.length ? kids : (self ? [self] : [])) {
      for (const k of resourceKeys(c).filter((x) => x.type === 'image')) {
        n += 1;
        const media = await fetch(k.key, 'image', `image-${n}.png`);
        out.push({ ...base, id: `${id}:${n}`, kind: 'image', text: '', media, missingMedia: !media, hash: hash(`${id}:${n}`) });
      }
    }
    return out;
  }
  if (type === 'audio') return [{ ...base, id, kind: 'voice', text: '', hash: hash(id) }];
  if (type === 'media') return [{ ...base, id, kind: 'video', text: '', hash: hash(id) }];
  return [{ ...base, id, kind: 'other', text: '', hash: hash(id) }];
}
