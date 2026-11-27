// The Auditor's program checks:
// the ones a program decides alone, with no model. Pure functions over what auditor.mjs read, so
// dev/fixtures/auditor/unit.mjs tests them without Lark.
//
// A finding says which page or row and what kind of problem, with a link, and never a word of the
// page or the row: a page is named by its node token and its brain, a row by its table
// and record id. A finding is
//   { check, scope, key, ref, type, assignee, link, table, record, vars }
// ref       `auditor:<check>:<scope>:<key>`, the Requests dedupe key
// type      'condition': raised while it is seen, closed Done by the Auditor once it is not seen in a
//           scope it read in full; a person's Declined is never raised again for the same ref.
//           'event': raised once, never again for the same ref, never closed by the Auditor.
// scope     what one read covers (a subtree root, a table, the registry), so a scope that could not
//           be read in full closes nothing.

import { createHash } from 'node:crypto';
import { textOf, first, roleName, parseActions } from '#shared/registry.mjs';
import { ARCHIVED_PREFIX, NOT_REVIEWED, pageUrl } from './wiki.mjs';

export const PROGRAM_CHECKS = Object.freeze({
  drift: 'condition', review: 'condition',
  'missing-root': 'condition', 'no-root': 'condition', 'missing-page': 'event', frozen: 'event', member: 'condition',
  successor: 'condition', owner: 'condition', 'pipe-actions': 'condition', 'pipe-row': 'condition',
  'missing-table': 'condition', rows: 'condition', sweep: 'condition',
});
// The Auditor no longer reads link sharing. An Open Request of one of these
// checks, raised by an earlier version, is closed Done once with words that say why (never left Open).
export const RETIRED_CHECKS = Object.freeze(['sharing', 'sharing-unread', 'sharing-unchecked']);
export const MODEL_CHECKS = Object.freeze({ conflict: 'event', money: 'event' });
export const typeOf = (check) => PROGRAM_CHECKS[check] || MODEL_CHECKS[check] || 'event';

// Lark's per-table row limits, as my-second-brain's registry.py holds them (ROW_LIMITS): Starter
// 2,000 (the lower of the two figures Lark publishes), Pro and Enterprise 20,000. A plan not given
// counts as Starter.
export const ROW_LIMITS = Object.freeze({ starter: 2000, pro: 20000, enterprise: 20000 });
export const ROW_WARN = 0.8;

const DAY = 86_400_000;
const norm = (s) => String(s ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();
export const short = (s, n = 8) => createHash('sha256').update(String(s), 'utf8').digest('hex').slice(0, n);
export const refOf = (check, scope, key) => `auditor:${check}:${scope}:${key}`;
export function parseRef(ref) {
  const m = /^auditor:([a-z-]+):([^:]+):(.+)$/.exec(String(ref || ''));
  return m ? { check: m[1], scope: m[2], key: m[3] } : null;
}

export function finding(check, scope, key, { assignee = null, link = null, table = null, record = null, vars = {} } = {}) {
  return { check, scope, key, ref: refOf(check, scope, key), type: typeOf(check), assignee, link, table, record, vars };
}

// A date cell (ms, 'YYYY-MM-DD', 'YYYY-MM-DD HH:mm') -> ms at local midnight of that day, or null.
export function dayMs(v) {
  const c = first(v);
  if (c === null || c === undefined || c === '') return null;
  let d;
  if (typeof c === 'number' || /^\d{12,}$/.test(String(c))) d = new Date(Number(c));
  else {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(textOf(c)).trim());
    if (!m) return null;
    d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  }
  return Number.isFinite(d.getTime()) ? new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() : null;
}
export const dayText = (ms) => {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

// User cells: the open_ids in them.
export function userIds(v) {
  const list = Array.isArray(v) ? v : (v ? [v] : []);
  return list.map((x) => (x && typeof x === 'object' ? x.id || x.open_id || x.user_id || null : (typeof x === 'string' ? x : null))).filter(Boolean);
}
// A user cell that names an app rather than a person: how a row written by a Pipe (as its own app)
// shows in Created by / Last modified by. ⚠️ The exact shape is a live test owed (hand-over note):
// an id starting cli_, or an entry typed app or bot.
export function appIn(v) {
  const list = Array.isArray(v) ? v : (v ? [v] : []);
  return list.some((x) => x && typeof x === 'object'
    && (/^cli_/.test(String(x.id || x.open_id || '')) || /^(app|bot)$/i.test(String(x.type || x.user_type || x.entity_type || ''))));
}

// [the registry]

// A url cell: Lark keeps { link, text }, and the text may be a display title, so the link comes first.
export function urlOf(v) {
  const c = first(v);
  if (c && typeof c === 'object') return String(c.link || c.url || c.text || '').trim();
  return textOf(c).trim();
}

export function brainsOf(rows) {
  return rows.map((r) => {
    const f = r.fields || r;
    return {
      id: r.id, name: textOf(f.Brain).trim(), person: userIds(f.Person)[0] || null, role: roleName(f.Role),
      root: urlOf(f['Subtree root']), status: textOf(first(f.Status)).trim() || 'Active',
      leftOn: dayMs(f['Left on']), caretaker: userIds(f.Caretaker)[0] || null, due: dayMs(f['Successor due']),
    };
  }).filter((b) => b.name || b.root);
}

// The Chief's open_id: the Active Chief row of the Staff Roster, else the Chief row of the Brain
// Registry, else what configure was given.
export function founderOf(staffRows, brains, fallback = null) {
  for (const r of staffRows || []) {
    const f = r.fields || r;
    if (roleName(f.Role) === 'Chief' && textOf(first(f.Status)).trim() !== 'Left') {
      const id = userIds(f.Person)[0];
      if (id) return id;
    }
  }
  const b = (brains || []).find((x) => x.role === 'Chief' && x.person);
  return b ? b.person : fallback;
}
// Everyone the Staff Roster holds as Staff (any Status: a row created while they were staff is theirs).
export function staffIds(staffRows) {
  const out = new Set();
  for (const r of staffRows || []) {
    const f = r.fields || r;
    if (textOf(first(f.Role)).trim() === 'Staff') for (const id of userIds(f.Person)) out.add(id);
  }
  return out;
}

export function tablesOf(rows) {
  return rows.map((r) => {
    const f = r.fields || r;
    return {
      id: textOf(f['Table ID']).trim(), name: textOf(f.Table).trim(), role: textOf(first(f.Role)).trim(),
      pipe: textOf(f.Pipe).trim(), dataOwner: userIds(f['Data Owner'])[0] || null,
    };
  }).filter((t) => t.id || t.name);
}

// Brains whose successor is overdue: Left, and the due day (Successor due, else Left on + 30 days)
// has come. The contract: "on that day the Auditor opens a Request asking the Chief".
export function successorFindings(brains, nowMs, founder) {
  const out = [];
  for (const b of brains) {
    if (b.status !== 'Left') continue;
    const due = b.due ?? (b.leftOn !== null ? b.leftOn + 30 * DAY : null);
    if (due === null || nowMs < due) continue;
    out.push(finding('successor', b.id || short(b.name), dayText(due), {
      assignee: founder, vars: { brain: b.name, left: b.leftOn !== null ? dayText(b.leftOn) : '?', due: dayText(due) },
    }));
  }
  return out;
}

// A Pipe's Actions may name only Mirror tables the Table Registry says this Pipe fills.
export function pipeActionFindings(machineRows, tables, schema, founder) {
  const out = [];
  for (const r of machineRows) {
    const f = r.fields || r;
    if (textOf(first(f.Kind)).trim() !== 'Pipe' || textOf(f['Removed on']).trim()) continue;
    const name = textOf(f.Name).trim();
    const { grants } = parseActions(textOf(f.Actions), 'Pipe', schema, tables.map((x) => x.name));
    for (const g of grants) {
      const t = tables.find((x) => norm(x.name) === norm(g.table));
      if (t && t.role === 'Mirror' && norm(t.pipe) === norm(name)) continue;
      out.push(finding('pipe-actions', 'registry', `${short(name)}-${t ? t.id : short(g.table)}`, {
        assignee: founder, table: t ? t.name : g.table,
        vars: { pipe: name, table: t ? t.name : g.table, why: !t ? 'unregistered' : (t.role !== 'Mirror' ? 'source' : 'other-pipe') },
      }));
    }
  }
  return out;
}

// Table Registry against the Data Hub: a registered table that is not there; a table near the row limit.
export function tableFindings(tables, hubTables, counts, { plan = 'starter', warn = ROW_WARN, founder, link }) {
  const out = [];
  const have = new Set(hubTables.map((t) => t.id));
  const limit = ROW_LIMITS[plan] || ROW_LIMITS.starter;
  for (const t of tables) {
    if (t.id && !have.has(t.id)) {
      out.push(finding('missing-table', 'hub', t.id, { assignee: founder, table: t.name, vars: { table: t.name, id: t.id } }));
      continue;
    }
    const n = counts[t.id];
    if (typeof n === 'number' && n >= warn * limit) {
      out.push(finding('rows', 'hub', t.id, {
        assignee: t.dataOwner || founder, table: t.name, link: link(t.id),
        vars: { table: t.name, n, limit, plan, pct: Math.floor((100 * n) / limit) },
      }));
    }
  }
  return out;
}

// One Source table's rows: Owner differs from Created by where the creator is staff (the K hole fix:
// Lark cannot stop staff filling Owner when they add a row); a row an app wrote (only a Pipe writes as
// its own app, and a Pipe writes only into its Mirror table).
export function rowFindings(table, rows, { staff, founder, link }) {
  const out = [];
  if (table.role !== 'Source') return out;
  for (const r of rows) {
    const f = r.fields || {};
    const owners = userIds(f.Owner);
    const creator = userIds(f['Created by'])[0] || null;
    if (creator && owners.length && !owners.includes(creator) && staff.has(creator)) {
      out.push(finding('owner', table.id, r.id, { assignee: table.dataOwner || founder, table: table.name, record: r.id, link: link(table.id, r.id), vars: { table: table.name, record: r.id } }));
    }
    if (appIn(f['Created by']) || appIn(f['Last modified by'])) {
      out.push(finding('pipe-row', table.id, r.id, { assignee: table.dataOwner || founder, table: table.name, record: r.id, link: link(table.id, r.id), vars: { table: table.name, record: r.id } }));
    }
  }
  return out;
}

// [the wiki]

// Who a page finding goes to: the page author while they are here, their caretaker (else the Chief)
// once they have left.
export const authorOf = (brain, founder) => (brain.status === 'Left' ? brain.caretaker || founder : brain.person || founder);

// One subtree's walk against what the Auditor saw before. Returns { findings, pages, counts }:
// pages is the new state entry of every mirror page seen ({ root, fp, hash, archived, seen }),
// counts small numbers for the status file. prev is state.pages.
export function pageFindings(brain, rootToken, nodes, prev, { founder, reviewDays, nowMs, baseUrl }) {
  const findings = [];
  const pages = {};
  const counts = { nodes: nodes.length, pages: 0, unread: 0 };
  const today = dayText(nowMs);
  for (const n of nodes) {
    const link = pageUrl(baseUrl, n.token);
    if (n.pageError) { counts.unread += 1; continue; }
    const p = n.page;
    if (!p || !p.mirror) continue;
    counts.pages += 1;
    const archived = String(n.title || '').startsWith(ARCHIVED_PREFIX);
    const before = prev[n.token];
    let entry = { root: rootToken, fp: p.fingerprint, hash: p.hash, archived, seen: today };
    // Drift: same fingerprint, different text. A new fingerprint is a new push and a new baseline;
    // a page newly archived (retire, or archive on removal) is rewritten with its banner by wiki-sync,
    // so it is a new baseline too.
    if (before && before.fp === p.fingerprint && !(archived && !before.archived)) {
      entry = { ...entry, hash: before.hash };
      if (before.hash !== p.hash) {
        findings.push(finding('drift', rootToken, `${n.token}-${p.hash.slice(0, 8)}`, {
          assignee: authorOf(brain, founder), link, vars: { brain: brain.name, token: n.token, fp: p.fingerprint },
        }));
      }
    }
    pages[n.token] = entry;
    // Review date: a dated review older than reviewDays. "not yet reviewed" is not reported (every
    // page pushed before its first review would be), and an archived page is not reviewed any more.
    if (!archived && p.reviewed && p.reviewed !== NOT_REVIEWED) {
      const r = dayMs(p.reviewed);
      if (r !== null && nowMs - r > reviewDays * DAY) {
        findings.push(finding('review', rootToken, n.token, {
          assignee: authorOf(brain, founder), link, vars: { brain: brain.name, token: n.token, date: p.reviewed, days: reviewDays },
        }));
      }
    }
  }
  return { findings, pages, counts };
}

// [the Chief's link sharing sweep] The Chief's own Session sweeps link
// sharing weekly (my-second-brain `registry.py sharing-sweep`, run in maintenance) and writes one row per
// sweep into the Operations Base; the schema says where and how often. The Auditor reads only the newest
// date. It never reads a page for this. Schema keys read (my-second-brain's registry-schema.json, synced):
//   sharing_sweep.table             a key of operations_tables ('sweeps'), whose table_name is the table
//   sharing_sweep.date_field        the date column ('Swept at', epoch ms)
//   sharing_sweep.cadence_days      how often (7), and sharing_sweep.overdue_cadences (2): when to ask
//   operations_tables.<table>.table_name  the table's name, by which an Operations Base made before it is read
export const SWEEP_DEFAULTS = Object.freeze({ key: 'sweeps', table: 'Sharing Sweeps', field: 'Swept at', cadenceDays: 7, overdueCadences: 2 });
export function sweepRule(schema) {
  const s = schema?.sharing_sweep || {};
  const key = String(s.table || SWEEP_DEFAULTS.key);
  const pos = (v, d) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : d; };
  return {
    key,
    table: String(schema?.operations_tables?.[key]?.table_name || SWEEP_DEFAULTS.table),
    field: String(s.date_field || SWEEP_DEFAULTS.field),
    cadenceDays: pos(s.cadence_days, SWEEP_DEFAULTS.cadenceDays),
    overdueCadences: pos(s.overdue_cadences, SWEEP_DEFAULTS.overdueCadences),
  };
}
// The newest sweep day in that table's rows (a date cell in any of Lark's shapes), or null.
export function lastSweepMs(rows, field) {
  let last = null;
  for (const r of rows || []) {
    const d = dayMs((r.fields || r)[field]);
    if (d !== null && (last === null || d > last)) last = d;
  }
  return last;
}
// One Request to the Chief when the last sweep is older than overdueCadences cadences (two), or when
// there is none. Its key is the day of the last sweep ('never' when none), so it is raised once while it
// stays Open, and a later sweep closes it (the condition is no longer seen) instead of piling up a second.
export function sweepFinding(lastMs, nowMs, cadenceDays, founder, overdueCadences = 2) {
  const limit = overdueCadences * cadenceDays;
  // Whole days between the sweep's day and today's, so the hour of the pass does not move the line.
  if (lastMs !== null && Math.round((dayMs(nowMs) - dayMs(lastMs)) / DAY) <= limit) return null;
  const last = lastMs === null ? null : dayText(lastMs);
  return finding('sweep', 'operations', last || 'never', { assignee: founder, vars: { last, cadence: cadenceDays, limit } });
}

// Pages seen before under a root read in full this run, and now under no root at all.
export function missingFindings(prevPages, seenTokens, fullRoots, brainsByRoot, { founder, baseUrl }) {
  const out = [];
  for (const [token, e] of Object.entries(prevPages)) {
    if (seenTokens.has(token) || !fullRoots.has(e.root)) continue;
    const b = brainsByRoot.get(e.root);
    out.push(finding('missing-page', e.root, token, { assignee: founder, link: pageUrl(baseUrl, token), vars: { brain: b ? b.name : '?', token, date: e.seen || '?' } }));
  }
  return out;
}

// A Left brain's subtree is frozen: the first walk after Left keeps a snapshot; afterwards a
// new node, or a node whose text changed, is reported. Two changes are the hand-over's own and are
// not: a node that left the subtree (adopted, seen under another root) and a node newly titled
// "Archived · " (retired in place), which becomes the new snapshot.
export function frozenFindings(brain, rootToken, nodes, snap, { founder, baseUrl, nowMs }) {
  const now = { at: dayText(nowMs), nodes: {} };
  for (const n of nodes) now.nodes[n.token] = { hash: n.page ? n.page.hash : null, archived: String(n.title || '').startsWith(ARCHIVED_PREFIX) };
  if (!snap) return { findings: [], snap: now };
  const findings = [];
  const next = { at: snap.at, nodes: { ...snap.nodes } };
  for (const [token, cur] of Object.entries(now.nodes)) {
    const old = snap.nodes[token];
    if (old && (old.hash === cur.hash || (cur.archived && !old.archived))) { next.nodes[token] = cur; continue; }
    if (old && cur.hash === null) continue; // unread this run: not a change
    findings.push(finding('frozen', rootToken, `${token}-${cur.hash ? cur.hash.slice(0, 8) : 'new'}`, {
      assignee: founder, link: pageUrl(baseUrl, token), vars: { brain: brain.name, token, since: snap.at, isNew: !old },
    }));
    next.nodes[token] = cur;
  }
  return { findings, snap: next };
}

// The wiki space's members: a brain's pages are reached through shares on its subtree, so any member
// but the Chief is reported. Apps count too.
export function memberFindings(space, members, brainName, founder) {
  return members.filter((m) => m.id !== founder).map((m) => finding('member', space, `${m.type || 'member'}-${m.id}`, {
    assignee: founder, vars: { brain: brainName, mtype: m.type || '?', mid: m.id, role: m.role || '?' },
  }));
}

// [the words of a Request] which page or row, what kind of problem; never a word of the page or row.

const KIND_WORDS = {
  en: { facts: 'different facts', steps: 'different steps', numbers: 'different numbers', duplicate: 'possibly the same transaction twice',
    amount: 'an unusual amount', date: 'an unusual date', mismatch: 'figures that do not add up',
    unregistered: 'not in the Table Registry', source: 'a Source table', 'other-pipe': 'a Mirror filled by another Pipe' },
  zh: { facts: '事实对不上', steps: '步骤对不上', numbers: '数字对不上', duplicate: '疑似同一笔记了两次',
    amount: '金额异常', date: '日期异常', mismatch: '数字加起来不对',
    unregistered: '不在 Table Registry 里', source: '是 Source table', 'other-pipe': '是别的 Pipe 填的 Mirror' },
};

const SAY = {
  en: {
    drift: (v) => `Wiki page ${v.token} in ${v.brain}'s brain was changed in the wiki: its text no longer matches what the brain published (fingerprint ${v.fp}). The page author pushes it again from their brain, or takes the change into the brain first.`,
    review: (v) => `Wiki page ${v.token} in ${v.brain}'s brain was last reviewed on ${v.date}, more than ${v.days} days ago.`,
    sweep: (v) => `${v.last ? `The Chief's link sharing sweep last ran on ${v.last}, more than ${v.limit} days ago` : "The Chief's link sharing sweep has never run"} (it runs every ${v.cadence} days, from the Chief's own Session in the weekly maintenance). Until it runs, a page or Base opened to link sharing is not found. The Chief runs the weekly maintenance.`,
    'missing-root': (v) => `The Auditor cannot read ${v.brain}'s subtree root (${v.why}): it is gone, or it is not shared to the Auditor app.`,
    'no-root': (v) => `${v.brain} has no Subtree root in the Brain Registry, so the Auditor reads none of their pages.`,
    'missing-page': (v) => `Wiki page ${v.token}, last seen in ${v.brain}'s brain on ${v.date}, is no longer under any subtree the Auditor reads.`,
    frozen: (v) => `${v.brain} has left and their subtree is frozen since ${v.since}, but ${v.isNew ? 'a new page' : 'the text of page'} ${v.token} ${v.isNew ? 'appeared in it' : 'changed'}.`,
    member: (v) => `The wiki space of ${v.brain}'s brain has a member other than the Chief (${v.mtype} ${v.mid}, role ${v.role}). Pages are reached through shares on the subtree, never through space membership.`,
    successor: (v) => `${v.brain} left on ${v.left}; a successor was due on ${v.due} and none is named. The Chief names one, or extends the date (org.py caretaker --due).`,
    owner: (v) => `Table ${v.table}, record ${v.record}: a staff member created this row and its Owner names someone else, so the row may be visible to the wrong person.`,
    'pipe-actions': (v) => `Pipe ${v.pipe} may write to table ${v.table}, which is ${KIND_WORDS.en[v.why]}: a Pipe writes only into the Mirror table the Table Registry says it fills.`,
    'pipe-row': (v) => `Table ${v.table}, record ${v.record}: an app wrote this row, but ${v.table} is a Source table, and only a Pipe writes as its own app, into its own Mirror table.`,
    'missing-table': (v) => `Table ${v.table} (${v.id}) is in the Table Registry but not in the Data Hub.`,
    rows: (v) => `Table ${v.table} holds ${v.n} rows, ${v.pct}% of the ${v.plan} plan's limit of ${v.limit} rows per table.`,
    conflict: (v) => `Wiki pages ${v.a} and ${v.b} may contradict each other (${KIND_WORDS.en[v.kind]}). Their page authors read both and settle which is right.`,
    money: (v) => `Table ${v.table}: record${v.records.includes(',') ? 's' : ''} ${v.records} look${v.records.includes(',') ? '' : 's'} wrong to the Auditor's money check (${KIND_WORDS.en[v.kind]}). The Data Owner looks at ${v.records.includes(',') ? 'them' : 'it'}.`,
  },
  zh: {
    drift: (v) => `${v.brain} 的脑在 wiki 的页面 ${v.token} 被人在 wiki 里改过: 内容和脑推上去的版本 (fingerprint ${v.fp}) 对不上。请写这页的人从自己的脑重推一次, 或先把改动收进脑里。`,
    review: (v) => `${v.brain} 的脑在 wiki 的页面 ${v.token} 最后复查是 ${v.date}, 已超过 ${v.days} 天。`,
    sweep: (v) => `${v.last ? `Chief 的连结分享巡查上次是 ${v.last}, 已超过 ${v.limit} 天` : 'Chief 的连结分享巡查还没跑过'} (应该每 ${v.cadence} 天在 Chief 自己的 Session 里, 跟每周 maintenance 一起跑)。没跑之前, 被打开连结分享的页或 Base 不会被发现。请 Chief 跑一次每周 maintenance。`,
    'missing-root': (v) => `稽核员读不到 ${v.brain} 的子树根 (${v.why}): 根不见了, 或没分享给稽核员的 app。`,
    'no-root': (v) => `Brain Registry 里 ${v.brain} 没有填 Subtree root, 稽核员读不到这个脑的任何一页。`,
    'missing-page': (v) => `wiki 页面 ${v.token} 上次在 ${v.date} 出现在 ${v.brain} 的脑, 现在稽核员读的子树里都找不到了。`,
    frozen: (v) => `${v.brain} 已离开, 子树自 ${v.since} 起冻结, 但${v.isNew ? '里面多了一页' : '页面'} ${v.token}${v.isNew ? '' : ' 的内容变了'}。`,
    member: (v) => `${v.brain} 的脑所在的 wiki 空间有 Chief 以外的成员 (${v.mtype} ${v.mid}, 角色 ${v.role})。页面应该靠子树的分享读到, 不靠空间成员。`,
    successor: (v) => `${v.brain} 在 ${v.left} 离开, 原定 ${v.due} 前指定接手人, 到现在还没有。请 Chief 指定接手人, 或延后日期 (org.py caretaker --due)。`,
    owner: (v) => `table ${v.table} 的记录 ${v.record}: 这行是员工新增的, Owner 却填了别人, 可能被不该看的人看到。`,
    'pipe-actions': (v) => `Pipe ${v.pipe} 可以写 table ${v.table}, 但它${KIND_WORDS.zh[v.why]}: Pipe 只写 Table Registry 写明由它填的 Mirror table。`,
    'pipe-row': (v) => `table ${v.table} 的记录 ${v.record}: 这行是 app 写的, 但 ${v.table} 是 Source table; 只有 Pipe 用自己的 app 写, 而且只写自己的 Mirror table。`,
    'missing-table': (v) => `table ${v.table} (${v.id}) 在 Table Registry 里, Data Hub 里却没有。`,
    rows: (v) => `table ${v.table} 有 ${v.n} 行, 已到 ${v.plan} 方案每张 table 上限 ${v.limit} 行的 ${v.pct}%。`,
    conflict: (v) => `wiki 页面 ${v.a} 和 ${v.b} 可能互相打架 (${KIND_WORDS.zh[v.kind]})。请两页的作者都读一读, 定哪页对。`,
    money: (v) => `table ${v.table} 的记录 ${v.records} 在稽核员的金额检查里看起来不对 (${KIND_WORDS.zh[v.kind]})。请 Data Owner 看一下。`,
  },
};

export function requestText(f, lang = 'zh') {
  const say = (SAY[lang] || SAY.zh)[f.check];
  return say ? say(f.vars) : `${f.check}: ${f.key}`;
}
export const kindWords = (lang = 'zh') => KIND_WORDS[lang] || KIND_WORDS.zh;
