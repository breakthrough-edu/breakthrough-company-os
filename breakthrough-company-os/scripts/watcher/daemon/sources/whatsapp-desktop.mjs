// Route a: the database WhatsApp Desktop writes on the owner's Mac, opened read only,
// never written to, never sent to. Only the groups the owner ticked at install are read, by group
// id: the query itself carries `ZCONTACTJID IN (<ticked ids>)` and `LIKE '%@g.us'`, so a one-to-one
// chat is never asked for, let alone read. Nothing of a row outside those groups ever reaches this
// program's memory, its log, its ledger or the model.
//
// The reading's shape: the -wal file as the doorbell, a Z_PK watermark saved before the
// rows are used, the first run starting at "now" so old history is never drafted, Core Data times,
// media only when WhatsApp Desktop downloaded it, voice notes and video listed as not read.
//
// node:sqlite is Node's own SQLite (no npm dependency). launchd starts `node` itself, so the Full
// Disk Access grant on node covers this read (a Python child of launchd would not inherit it).

import { DatabaseSync } from 'node:sqlite';
import { existsSync, statSync } from 'node:fs';
import { join, extname } from 'node:path';
import { createHash } from 'node:crypto';

export const WA_CONTAINER = 'Library/Group Containers/group.net.whatsapp.WhatsApp.shared';

// Every column this reader names. If WhatsApp renames one, route a stops with a plain line and the
// fallback (forwarding into the Watcher's bot) is what is left until a fix.
export const WA_COLUMNS = {
  ZWAMESSAGE: ['Z_PK', 'ZCHATSESSION', 'ZGROUPMEMBER', 'ZMEDIAITEM', 'ZMESSAGETYPE', 'ZGROUPEVENTTYPE', 'ZISFROMME', 'ZMESSAGEDATE', 'ZFROMJID', 'ZPUSHNAME', 'ZSTANZAID', 'ZTEXT'],
  ZWACHATSESSION: ['Z_PK', 'ZCONTACTJID', 'ZPARTNERNAME', 'ZSESSIONTYPE'],
  ZWAGROUPMEMBER: ['Z_PK', 'ZMEMBERJID', 'ZCONTACTNAME', 'ZFIRSTNAME'],
  ZWAMEDIAITEM: ['Z_PK', 'ZMEDIALOCALPATH', 'ZTITLE', 'ZFILESIZE'],
};

// ZMESSAGETYPE as the reader treats it. Unknown types are listed on the card as not read.
const TYPE = { 0: 'text', 1: 'image', 2: 'video', 3: 'voice', 7: 'text', 8: 'document', 15: 'sticker' };
const CORE_EPOCH_MS = Date.UTC(2001, 0, 1);
const IMAGE_EXT = new Set(['.jpg', '.jpeg', '.png', '.webp', '.heic', '.gif']);

export const coreToMs = (secs) => (Number.isFinite(Number(secs)) ? CORE_EPOCH_MS + Number(secs) * 1000 : null);
export const isGroupJid = (jid) => typeof jid === 'string' && /^[^@\s]+@g\.us$/.test(jid);

export function openWa(dbPath) {
  return new DatabaseSync(dbPath, { readOnly: true });
}

// [] when every column is there, else "<table>.<column>" for each one missing.
export function missingColumns(db) {
  const out = [];
  for (const [table, cols] of Object.entries(WA_COLUMNS)) {
    let have = [];
    try { have = db.prepare(`PRAGMA table_info(${table})`).all().map((r) => r.name); } catch {}
    for (const c of cols) if (!have.includes(c)) out.push(`${table}.${c}`);
  }
  return out;
}

// The groups the owner may tick at install: id and the group's own name. Never a one-to-one chat.
export function listGroups(db) {
  return db.prepare("SELECT ZCONTACTJID AS jid, ZPARTNERNAME AS name FROM ZWACHATSESSION WHERE ZCONTACTJID LIKE '%@g.us' ORDER BY ZPARTNERNAME")
    .all().filter((r) => isGroupJid(r.jid)).map((r) => ({ jid: r.jid, name: r.name || '' }));
}

// The highest row number in the ticked groups: where a first run starts, so it never drafts history.
export function topPk(db, jids) {
  const ids = jids.filter(isGroupJid);
  if (!ids.length) return 0;
  const q = `SELECT MAX(m.Z_PK) AS top FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON m.ZCHATSESSION = s.Z_PK
             WHERE s.ZCONTACTJID IN (${ids.map(() => '?').join(',')}) AND s.ZCONTACTJID LIKE '%@g.us'`;
  return Number(db.prepare(q).get(...ids)?.top || 0);
}

const SELECT = `SELECT m.Z_PK AS pk, m.ZSTANZAID AS stanza, m.ZTEXT AS text, m.ZMESSAGETYPE AS type, m.ZGROUPEVENTTYPE AS gev,
  m.ZMESSAGEDATE AS date, m.ZISFROMME AS mine, m.ZPUSHNAME AS push, s.ZCONTACTJID AS jid,
  g.ZMEMBERJID AS member, g.ZCONTACTNAME AS cname, g.ZFIRSTNAME AS fname, i.ZMEDIALOCALPATH AS media, i.ZTITLE AS title
  FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON m.ZCHATSESSION = s.Z_PK
  LEFT JOIN ZWAGROUPMEMBER g ON m.ZGROUPMEMBER = g.Z_PK LEFT JOIN ZWAMEDIAITEM i ON m.ZMEDIAITEM = i.Z_PK`;

// New rows of the ticked groups, above the watermark, oldest first.
export function readNew(db, { jids, after, limit = 500 }) {
  const ids = jids.filter(isGroupJid);
  if (!ids.length) return [];
  const q = `${SELECT} WHERE s.ZCONTACTJID IN (${ids.map(() => '?').join(',')}) AND s.ZCONTACTJID LIKE '%@g.us'
             AND m.Z_PK > ? ORDER BY m.Z_PK LIMIT ?`;
  return db.prepare(q).all(...ids, Number(after) || 0, limit);
}

// The same messages read again by id, to see whether one was edited or deleted since it was drafted.
// Only ids of the ticked groups are asked for.
export function readAgain(db, keys) {
  const out = new Map();
  for (const { jid, stanza } of keys) {
    if (!isGroupJid(jid)) continue;
    const r = db.prepare(`${SELECT} WHERE s.ZCONTACTJID = ? AND m.ZSTANZAID = ?`).get(jid, stanza);
    out.set(`${jid}:${stanza}`, r || null);
  }
  return out;
}

export const textHash = (r) => createHash('sha256').update(`${r?.type ?? ''}|${r?.text ?? ''}|${r?.media ?? ''}`).digest('hex').slice(0, 16);

// Rows WhatsApp writes that carry nothing to read, skipped before anything else (one log line each,
// no card note): a group event (someone joined), and the album wrapper. Two photos dragged in at
// once wrote two image rows and a third, ZMESSAGETYPE 66, in the same second, with no text and no
// media item (seen on a real Mac). A type 66 row that does carry text or media is not taken for a
// wrapper: it goes on as an unknown kind, and the card lists it as not read.
export function skipWhy(r) {
  if (r.gev || r.type === 6) return 'group-event';
  if (r.type === 66 && !String(r.text ?? '').trim() && !r.media) return 'album';
  return null;
}

// One row into the shape every source hands the Watcher. A row skipWhy names is null.
export function toMaterial(r, { channel, mediaRoot, me = 'me' }) {
  if (skipWhy(r)) return null;
  const kind = TYPE[r.type] || 'other';
  const sender = r.mine ? me : (r.cname || r.fname || r.push || String(r.member || '').replace(/@.*$/, '') || 'someone');
  let media = null;
  let missing = false;
  if (['image', 'document', 'voice', 'video', 'sticker'].includes(kind)) {
    const p = r.media ? join(mediaRoot, r.media) : null;
    if (p && existsSync(p) && statSync(p).isFile()) media = { path: p, ext: extname(p).toLowerCase() };
    else missing = true;
  }
  let k = kind;
  if (kind === 'document') k = media && media.ext === '.pdf' ? 'pdf' : (media && IMAGE_EXT.has(media.ext) ? 'image' : 'document');
  return {
    id: `wa:${r.jid}:${r.stanza}`, channel, source: 'whatsapp', key: { jid: r.jid, stanza: r.stanza },
    sender, sentAt: coreToMs(r.date), kind: k, text: String(r.text || r.title || ''),
    media, missingMedia: missing, hash: textHash(r), waType: r.type,
  };
}

// The doorbell: the -wal file's change time and size. Reading on every change, and once a minute
// anyway, costs a stat, not a query.
export function bell(dbPath) {
  try { const s = statSync(`${dbPath}-wal`); return `${s.mtimeMs}:${s.size}`; } catch {}
  try { const s = statSync(dbPath); return `${s.mtimeMs}:${s.size}`; } catch { return null; }
}
