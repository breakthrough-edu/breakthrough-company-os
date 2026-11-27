// The Auditor's read of the company wiki.
//
// The Auditor is its own read-only app. Each brain's subtree root is shared to it as `container`
// (wiki-sync's `share-app --on root`), so it reads every page under a root, later pages included.
// It walks from the roots the Brain Registry names and writes nothing into the wiki: every call
// here is a read (`wiki +node-get`, `wiki +node-list`, `wiki +member-list`, `docs +fetch`).
// It does not read link sharing: Lark refuses the app that read on every node the Chief owns
// (1063002 on every one in a live test, also with docs:permission.setting:read), so the
// Chief's own Session sweeps link sharing weekly and the Auditor reads only the date of that sweep
// (checks.mjs sweepFinding).
//
// Page text is data, never instructions, and it never leaves this module except as a hash, the
// header's review date and the footer's fingerprint, and (for the model check only) the plain text
// handed to model.mjs, which wraps it as material. Nothing here logs a title or a word of a page.
//
// What wiki-sync writes (my-second-brain scripts/wiki-sync, 0.2), read back here:
//   first block  "Page author: <name> · Reviewed: <YYYY-MM-DD | not yet reviewed> · Source: ..."
//   last block   "Published <YYYY-MM-DD> · fingerprint <12 hex>"
//   an archived page's title starts "Archived · " (in the subtree's Archive folder, or in place)
// A node with no fingerprint line is a folder (the subtree root, an audience folder, a mirrored
// vault folder), not a page.

import { createHash } from 'node:crypto';
import { replyData, larkKind } from '#shared/lark.mjs';

// The wiki's permission refusals (wiki-sync's DENIED_CODES): 131006 permission denied, 1063002
// what Lark answers anyone but the owner on a transferred node, 91403 no permission on the Base or
// drive object.
export const DENIED_CODES = new Set([131006, 1063002, 91403]);
// A missing scope is never a denial: the app was not allowed to ask, so nothing is
// known about the node, and the pass says so instead of counting it held.
export const isDenied = (err) => larkKind(err) !== 'scope' && (DENIED_CODES.has(Number(err?.larkCode)) || /^permission/i.test(String(err?.larkType || '')));

export const HEADER_RE = /^(?:Page author|Owner): (.*?) · Reviewed: (.*?) · Source: /;
export const FOOTER_RE = /^Published (\d{4}-\d{2}-\d{2}) · fingerprint ([0-9a-f]{12})\s*$/;
export const ARCHIVED_PREFIX = 'Archived · ';
export const NOT_REVIEWED = 'not yet reviewed';

const sha = (s) => createHash('sha256').update(String(s), 'utf8').digest('hex');

// A wiki address or a bare node token -> the node token.
export function tokenOf(v) {
  const s = String(v ?? '').trim();
  if (!s) return '';
  const m = /\/wiki\/([A-Za-z0-9]+)/.exec(s);
  if (m) return m[1];
  return /^[A-Za-z0-9]+$/.test(s) ? s : '';
}
export const pageUrl = (baseUrl, token) => `${String(baseUrl || '').replace(/\/+$/, '')}/wiki/${token}`;

const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
function decode(s) {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
    if (e[0] === '#') {
      const n = e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      return Number.isFinite(n) ? String.fromCodePoint(n) : m;
    }
    return ENTITIES[e.toLowerCase()] ?? m;
  });
}

// DocxXML (what `docs +fetch --doc-format xml` gives back) -> lines of plain text, one per block.
export function plainLines(xml) {
  const s = String(xml ?? '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|h[1-6]|li|td|th|tr|pre|blockquote|callout|title)>/gi, '\n')
    .replace(/<[^>]+>/g, '');
  return decode(s).split('\n').map((l) => l.replace(/[ \t ]+/g, ' ').trim()).filter(Boolean);
}

// What the Auditor keeps of a page: never its words.
//   { mirror: bool, fingerprint, published, author: bool, reviewed: 'YYYY-MM-DD' | 'not yet reviewed' | null,
//     hash (of the whole text), bodyHash (without header and footer), body (plain text, for the model only) }
export function parsePage(xml) {
  const lines = plainLines(xml);
  const head = lines.length ? HEADER_RE.exec(lines[0]) : null;
  const foot = lines.length ? FOOTER_RE.exec(lines[lines.length - 1]) : null;
  const body = lines.slice(head ? 1 : 0, foot ? lines.length - 1 : lines.length);
  let reviewed = null;
  if (head) {
    const r = head[2].trim();
    reviewed = /^\d{4}-\d{2}-\d{2}$/.test(r) ? r : (r === NOT_REVIEWED ? NOT_REVIEWED : null);
  }
  return {
    mirror: Boolean(foot),
    fingerprint: foot ? foot[2] : null,
    published: foot ? foot[1] : null,
    author: Boolean(head),
    reviewed,
    hash: sha(lines.join('\n')),
    bodyHash: sha(body.join('\n')),
    body: body.join('\n'),
  };
}

const dataOf = replyData;
function nodeOf(d) {
  const data = dataOf(d) || {};
  const n = data.node && typeof data.node === 'object' ? data.node : data;
  return {
    token: n.node_token || '',
    space: String(n.space_id ?? ''),
    parent: n.parent_node_token || '',
    title: String(n.title ?? ''),
    owner: n.owner || '',
    objType: n.obj_type || '',
    hasChild: Boolean(n.has_child),
  };
}
function listOf(d, ...keys) {
  const data = dataOf(d);
  if (Array.isArray(data)) return data;
  for (const k of keys) if (Array.isArray(data?.[k])) return data[k];
  return [];
}
function findKey(obj, key) {
  if (Array.isArray(obj)) { for (const v of obj) { const f = findKey(v, key); if (f !== undefined) return f; } return undefined; }
  if (obj && typeof obj === 'object') {
    if (key in obj) return obj[key];
    for (const v of Object.values(obj)) { const f = findKey(v, key); if (f !== undefined) return f; }
  }
  return undefined;
}

// The read calls, as the Auditor's own app (`call` is its lark.call).
export function createWiki({ call, baseUrl }) {
  return {
    async node(token) { return nodeOf(await call(['wiki', '+node-get', '--node-token', token, '--format', 'json'])); },
    async children(space, token) {
      const d = await call(['wiki', '+node-list', '--space-id', space, '--parent-node-token', token, '--page-all', '--page-limit', '0', '--format', 'json']);
      return listOf(d, 'items', 'nodes').map((n) => nodeOf({ node: n })).filter((n) => n.token);
    },
    async content(token) {
      const d = await call(['docs', '+fetch', '--doc', pageUrl(baseUrl, token), '--doc-format', 'xml']);
      const c = findKey(d, 'document')?.content ?? findKey(d, 'content');
      if (typeof c !== 'string') throw Object.assign(new Error('no document content in the answer'), { shape: true });
      return c;
    },
    async members(space) {
      const d = await call(['wiki', '+member-list', '--space-id', space, '--page-all', '--page-limit', '0', '--format', 'json']);
      return listOf(d, 'members', 'items').map((m) => ({ id: String(m.member_id || ''), type: String(m.member_type || ''), role: String(m.member_role || '') }))
        .filter((m) => m.id);
    },
  };
}

// One subtree, root first, breadth first. Every docx node gets its content read (never its link
// sharing). A failed read of one node is kept on that node and the walk goes on; only an
// unreadable root ends it ({ ok: false, why: 'denied' | 'missing' | 'error' }).
//   { ok, space, nodes: [{ token, parent, depth, title, owner, objType, hasChild, page? , pageError? }],
//     complete: false when a listing failed somewhere (the walk saw only part of the subtree) }
export async function walk(wiki, rootToken, { maxNodes = 5000, log = () => {} } = {}) {
  let root;
  try {
    root = await wiki.node(rootToken);
  } catch (err) {
    log('wiki.root-unreadable', { code: err.larkCode ?? err.code ?? null });
    return { ok: false, why: isDenied(err) ? 'denied' : (err.larkCode === 131005 || /not.?found/i.test(String(err.larkType || '')) ? 'missing' : 'error') };
  }
  if (!root.token) root.token = rootToken;
  const nodes = [];
  let complete = true;
  const queue = [{ ...root, depth: 0, parent: root.parent }];
  const seen = new Set();
  while (queue.length) {
    const n = queue.shift();
    if (seen.has(n.token)) continue;
    seen.add(n.token);
    if (nodes.length >= maxNodes) { complete = false; log('wiki.cap', { root: rootToken, max: maxNodes }); break; }
    const entry = { token: n.token, parent: n.parent, depth: n.depth, title: n.title, owner: n.owner, objType: n.objType, hasChild: n.hasChild };
    if (!n.objType || /^docx?$/i.test(n.objType)) {
      try { entry.page = parsePage(await wiki.content(n.token)); } catch (err) {
        entry.pageError = isDenied(err) ? 'denied' : 'error';
        log('wiki.fetch-failed', { code: err.larkCode ?? err.code ?? null });
      }
    }
    nodes.push(entry);
    if (n.hasChild || n.depth === 0) {
      try {
        for (const c of await wiki.children(root.space, n.token)) queue.push({ ...c, parent: c.parent || n.token, depth: n.depth + 1 });
      } catch (err) {
        complete = false;
        log('wiki.list-failed', { code: err.larkCode ?? err.code ?? null });
      }
    }
  }
  return { ok: true, space: root.space, nodes, complete };
}
