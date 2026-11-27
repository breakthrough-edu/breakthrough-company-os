// What the company registry says this Gate bot may do (gates 1, 2, 3, 7, 8),
// read as the bot's own app (view only on the registry Base) through shared/registry.mjs. Nothing
// about its menu, its group, the roster or the approvers lives on this computer: it is read on start,
// kept at most 60 seconds, and read fresh before any press is acted on (a person marked Left cannot
// press an old card).
//
//   createCompany({ call, cfg, schema, log, mirrorRule }) -> { refresh({ force }), view() }
//   view: { ok, problem?, me, chat, menu, bad, off: Map(line -> why), waiting: Map(line -> why), plan, free, freeRule, tables, roster, brains, folders }
//   freeRule is line_grammar.gate_free_plan as shared/registry.mjs freePlan reads it (its menuLine: cards.mjs waitsLine).
//   On the free plan (or a plan not known) the lines that act as the staff member in
//   the Data Hub wait for Pro (go-organization.md:23): they are off, kept apart from a line that is off by
//   a fault (`waiting`), and taken out of the menu.
//   helpers on the view: person({ unionId, openId }), byOpen(openId), table(name), approval(entry, cols),
//   approvers(entry), mirrorRead(entry, person), founder(), superAdmin(), brainOf(name), lineOn(grant)

import { readRegistry, readTable, textOf, first, roleName, personOf, staffMember, superAdmins, freePlan, waitsForPro } from '#shared/registry.mjs';
import { now } from '#shared/util.mjs';

const norm = (s) => String(s ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();
const userIds = (v) => (Array.isArray(v) ? v : [v]).map((x) => (x && typeof x === 'object' ? x.id || x.open_id : null)).filter(Boolean);
const statusOf = (r) => textOf(first((r.fields || r).Status)).trim();
const roleOf = (r) => roleName((r.fields || r).Role);
export const APPROVER_ROLES = ['Chief', 'Lead', 'Manager'];

// The Table Registry's Approval cell, one approval_line per line (line_grammar). A line that does not
// read makes every write of the table need approval. `creates ... when <formula>` cannot be told
// before the row exists, so through a Gate bot it always goes to the Approver (fail closed); a
// `changes <field> when <formula>` likewise covers that field on every row. A field named that the
// table does not have (when the columns are known) is a bad line.
export function parseApproval(text, cols = null) {
  const out = { creates: false, changes: new Set(), all: false, bad: [] };
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    let m = /^creates(?:\s+when\s+(\S.*))?$/.exec(line);
    if (m) { out.creates = true; continue; }
    m = /^changes(?:\s+(?!when\b)(.+?))?(?:\s+when\s+(\S.*))?$/.exec(line);
    if (m) {
      const f = m[1]?.trim();
      if (!f) { out.all = true; continue; }
      if (/^(any|all|\*)$/i.test(f) || /[,()]/.test(f) || (cols && !cols.some((c) => c.name === f))) { out.bad.push(line); continue; }
      out.changes.add(f);
      continue;
    }
    out.bad.push(line);
  }
  if (out.bad.length) { out.creates = true; out.all = true; }
  out.covers = (field) => out.all || out.changes.has(field);
  out.blank = !String(text || '').trim();
  return out;
}

// The Machine Registry's `Wiki folders` cell (written by my-second-brain's set-wiki-folders): one folder per
// line, "<brain> | <audience> | <node token>". A line that does not read is skipped and reported.
export function parseFolders(text) {
  const folders = [];
  const bad = [];
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const parts = line.split('|').map((x) => x.trim());
    if (parts.length !== 3 || parts.some((p) => !p) || !/^[A-Za-z0-9_-]{6,}$/.test(parts[2])) { bad.push(line); continue; }
    folders.push({ brain: parts[0], audience: parts[1], token: parts[2] });
  }
  return { folders, bad };
}

export function createCompany({ call, cfg, schema, log = () => {}, mirrorRule = { staff_opt_in: true, column: 'Staff may read' }, staleMs = 60_000 }) {
  let V = null;
  let at = 0;
  const reg = { base: cfg.registry.base, tables: cfg.registry.tables };

  async function refresh({ force = false } = {}) {
    if (!force && V && now() - at < staleMs) return V;
    let r;
    try {
      r = await readRegistry({ call, reg, schema, name: cfg.name, kind: 'Gate bot', dataHub: cfg.data_hub, staff: true });
    } catch (err) {
      log('company.read-failed', { code: err.code ?? null });
      if (V) return V;  // the last good view stands while Lark is away; a press reads fresh again
      return { ok: false, problem: { code: 'lark', exit: 3, why: 'the registry could not be read', next: 'check the app can read the registry Base (org.py share-to-app)' } };
    }
    if (!r.ok) { V = { ok: false, problem: r }; at = now(); return V; }
    const f = r.me.fields || {};
    const chat = textOf(f.Chat).trim();
    const machine = textOf(f.Machine).trim();
    if (!chat) { V = { ok: false, problem: { code: 'chat', exit: 2, why: `'${cfg.name}' has no Chat in the Machine Registry`, next: 'the Chief fills it: registry.py register-machine --chat oc_...' } }; at = now(); return V; }
    if (!/^oc_[A-Za-z0-9]+$/.test(chat)) { V = { ok: false, problem: { code: 'chat', exit: 2, why: `the Chat cell is not a group id (oc_...)`, next: 'the Chief corrects the row' } }; at = now(); return V; }
    if (norm(machine) !== norm(cfg.machine)) { V = { ok: false, problem: { code: 'machine', exit: 2, why: `the Machine Registry says '${cfg.name}' runs on ${machine || 'no computer'}, not ${cfg.machine}`, next: 'the Chief corrects the Machine cell, or configure this computer with that name' } }; at = now(); return V; }
    let brains = [];
    if (reg.tables.brain) { try { brains = await readTable(call, reg.base, reg.tables.brain); } catch (err) { log('company.brains-failed', { code: err.code ?? null }); } }
    const roster = r.staff || [];
    const tables = new Map();
    for (const t of r.tables) {
      const tf = t.fields || {};
      const name = textOf(tf.Table).trim();
      if (!name) continue;
      tables.set(norm(name), {
        record: t.id, table: name, table_id: textOf(tf['Table ID']).trim(), role: textOf(first(tf.Role)).trim(),
        approvalText: textOf(tf.Approval), approver: userIds(tf.Approver)[0] || null, backup: userIds(tf['Backup approver'])[0] || null,
        overdue: Number(textOf(tf['Overdue hours'])) || null, dataOwner: userIds(tf['Data Owner'])[0] || null,
        staffMayRead: [true, 'true', '1', 'yes'].includes(String(first(tf[mirrorRule.column]) ?? '').toLowerCase()),
      });
    }
    const wf = parseFolders(textOf(f['Wiki folders']));
    const fp = freePlan(schema);
    const free = waitsForPro(r.plan, schema);
    const menu = free ? Object.fromEntries(Object.entries(r.menu).map(([k, v]) => [k, fp.waits.includes(k) ? [] : v])) : r.menu;
    const view = {
      ok: true, me: r.me, chat, menu, plan: r.plan || 'unknown', free, freeRule: fp, bad: [...r.actions.bad, ...wf.bad.map((line) => ({ line, why: 'a Wiki folders line is "<brain> | <audience> | <node token>"' }))],
      grants: r.actions.grants, tables, roster, brains, folders: wf.folders, readAt: now(),
    };
    Object.assign(view, helpers(view, mirrorRule));
    view.off = new Map();
    view.waiting = new Map();
    for (const g of view.grants) {
      if (free && fp.waits.includes(g.verb)) {
        const why = `waits for Pro: the company's Lark plan is ${view.plan}, and this line acts as the staff member in the Data Hub, which needs Lark's staff roles (a Pro feature)`;
        view.off.set(g.line, why);
        view.waiting.set(g.line, why);
        continue;
      }
      const why = view.lineProblem(g);
      if (why) view.off.set(g.line, why);
    }
    V = view; at = now();
    return V;
  }
  return { refresh, view: () => V };
}

function helpers(V, mirrorRule) {
  const active = V.roster.filter((r) => statusOf(r) === 'Active');
  const byOpen = (openId) => {
    if (!openId) return null;
    const hit = active.filter((r) => personOf(r) === openId);
    return hit.length === 1 ? hit[0] : null;
  };
  const asPerson = (row) => (row ? { row: row.id, name: textOf((row.fields || {}).Name).trim(), role: roleOf(row), open_id: personOf(row), union_id: textOf((row.fields || {})['Union ID']).trim() } : null);
  const table = (name) => V.tables.get(norm(name)) || null;
  const approverOk = (id) => { const p = byOpen(id); return Boolean(p) && APPROVER_ROLES.includes(roleOf(p)); };
  const founderRow = active.find((r) => roleOf(r) === 'Chief') || null;

  return {
    // The speaker: by Union ID when the event carries one, else by this app's open_id in the
    // roster's Person cell (open_ids differ per app; the registry is read as this app, so its
    // Person cells are in this app's open_id space). Two Active rows for one id give nobody.
    person({ unionId = null, openId = null } = {}) {
      if (unionId) { const r = staffMember(V.roster, unionId); if (r) return { ...asPerson(r), open_id: openId || personOf(r) }; }
      const r = byOpen(openId);
      return r ? asPerson(r) : null;
    },
    byOpen: (openId) => asPerson(byOpen(openId)),
    table,
    approval: (entry, cols = null) => parseApproval(entry?.approvalText, cols),
    // Who approves: the Approver, else the Data Owner when the table has no Approver.
    approvers(entry) {
      const main = entry.approver || entry.dataOwner || null;
      return { main, backup: entry.backup || null, overdueHours: entry.overdue || 24 };
    },
    // The Chief opts each Mirror table in for Staff (daemon/mirror-rule.json): a Mirror read by a Staff
    // speaker is refused, unless the switch is on and the Chief ticked the table's opt-in column.
    mirrorRead(entry, person) {
      if (entry.role !== 'Mirror' || person.role !== 'Staff') return true;
      return Boolean(mirrorRule.staff_opt_in) && entry.staffMayRead;
    },
    founder: () => asPerson(founderRow),
    superAdmin: () => asPerson(superAdmins(V.roster)[0] || null),
    brainOf(name) {
      const b = V.brains.find((r) => norm(textOf((r.fields || {}).Brain)) === norm(name));
      if (!b) return null;
      const f = b.fields || {};
      return { name: textOf(f.Brain).trim(), person: userIds(f.Person)[0] || null, status: textOf(first(f.Status)).trim(), caretaker: userIds(f.Caretaker)[0] || null };
    },
    lineOn: (g) => !V.off.has(g.line),
    // Gates 7 and 8, the registry's half (the columns' half is read as the speaker at use).
    lineProblem(g) {
      if (['answers', 'suggests', 'reports'].includes(g.verb)) return null;
      const t = table(g.table);
      if (!t) return `${g.table} is not in the Table Registry`;
      if (!t.table_id) return `${g.table} has no Table ID in the Table Registry`;
      if (['creates', 'changes'].includes(g.verb)) {
        if (t.role !== 'Source') return `${g.table} is a ${t.role || 'table with no Role'}; a Gate bot adds and changes Source tables only`;
        const a = parseApproval(t.approvalText);
        if (!a.blank) {
          if (!t.approver || !t.backup || !t.overdue) return `${g.table} needs approval, and its Approver, Backup approver or Overdue hours is empty`;
          if (!approverOk(t.approver) || !approverOk(t.backup)) return `${g.table}'s Approver and Backup approver must be Active on the Staff Roster as Chief, Lead or Manager`;
        }
      }
      return null;
    },
  };
}
