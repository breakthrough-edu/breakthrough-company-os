// The company registry, read by a machine (registry contract, schema_version 1). Lifted out of the Pipe
// and the Watcher's Python readers so the Gate bot, the Support bot and the Auditor read the registry one way. The
// rules come from registry-schema.json (line_grammar, registries, registry_info), never from this
// file; shared/registry_rules.py is the same reader in Python, for the install verbs, and both are
// run over one set of cases (dev/fixtures/shared/registry-cases.json).
//
// A machine reads the registry Base as its own app (view only, `org.py share-to-app`). Nothing here
// writes. Every function that touches Lark takes `call`, the machine's own lark.call (shared/lark.mjs),
// so the identity is the caller's.
//
// Pure (no Lark):
//   textOf(v), first(v)                     a cell as text; the first of a multi-value cell
//   roleName(v)                             a Role cell as its name today: an old Founder reads as Chief, HOD as Lead
//   registryFromState(state)                the Chief's registry state file -> the ids every reader needs
//   checkInfo(infoRows, schema, { dataHub }) Registry Info against this code: null, or a problem
//   ownRow(machineRows, { name, kind })     the machine's one live Machine Registry row, or a problem
//   parseActions(text, kind, schema, tables) { grants, bad } (tables: registered names): the lines its Kind may use, each read
//   menuOf(grants)                          a Gate bot's menu: which of the seven items are on, and on what
//   staffMember(staffRows, unionId)         the Active Staff Roster row of that Union ID, or null
//   superAdmins(staffRows)                  the Active rows with Super Admin ticked (the contract says one)
//   planOf(infoRows, schema)                the company's Lark plan from Registry Info: starter, pro, enterprise or unknown
//   freePlan(schema), waitsForPro(plan, schema) which Gate lines wait for Pro, and whether this plan makes them wait
// Lark (as the caller's app):
//   readTable(call, base, tableId)          every row, [{ id, fields }]
//   readRegistry({ call, reg, schema, name, kind, dataHub, staff }) the whole read for one machine
//
// A problem is { code, exit, why, next }: exit 2 configuration, 4 schema versions apart.

import { readFileSync } from 'node:fs';
import { recordsIn } from './person-base.mjs';
import { replyData } from './lark.mjs';

export const loadSchema = (file) => JSON.parse(readFileSync(file, 'utf8'));

export function textOf(v) {
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.map(textOf).join('');
  if (typeof v === 'object') return String(v.text || v.name || v.id || '');
  return String(v);
}
export const first = (v) => (Array.isArray(v) && v.length ? v[0] : v);
// The Role options were renamed (Founder to Chief, HOD to Lead). A Base made before still holds the
// old values, so every reader goes through roleName; every writer writes the new name only.
export const ROLE_RENAMED = Object.freeze({ Founder: 'Chief', HOD: 'Lead' });
export const roleName = (v) => { const r = textOf(first(v)).trim(); return Object.hasOwn(ROLE_RENAMED, r) ? ROLE_RENAMED[r] : r; };
const norm = (s) => String(s ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase();
const userIds = (v) => (Array.isArray(v) ? v : [v]).map((x) => (x && typeof x === 'object' ? x.id || x.open_id : null)).filter(Boolean);
const ticked = (v) => v === true || ['true', '1', 'yes'].includes(String(first(v)).toLowerCase());

// The ids every reader needs, from the Chief's registry state file (registry.py, org.py).
export function registryFromState(st) {
  return {
    base: st?.registry_base?.token || null,
    tables: { ...(st?.tables || {}) },                       // info, table, machine, brain, staff
    dataHub: st?.data_hub_base?.token || null,
    operations: {
      base: st?.operations_base?.token || null,
      requests: st?.operations_tables?.requests || null,
      health: st?.operations_tables?.health || null,
    },
  };
}

// Registry Info: exactly one row, its Schema version equal to this code's, its Data Hub this one.
export function checkInfo(infoRows, schema, { dataHub = null, who = 'this machine' } = {}) {
  if (infoRows.length !== 1) {
    return { code: 'info-rows', exit: 2, why: `Registry Info should hold exactly one row and holds ${infoRows.length}`, next: 'the Chief runs registry.py check from their Session' };
  }
  const row = infoRows[0].fields || infoRows[0];
  const n = Number(textOf(row['Schema version']));
  const theirs = Number.isFinite(n) && textOf(row['Schema version']).trim() !== '' ? Math.trunc(n) : null;
  const mine = schema.schema_version;
  if (theirs !== mine) {
    const older = theirs === null || theirs < mine;
    return {
      code: older ? 'schema-older' : 'schema-newer', exit: 4, theirs, mine,
      why: `the registry is at schema ${theirs ?? 'none'}, ${who}'s code expects ${mine}`,
      next: older ? "update the registry: the Chief runs the newer my-second-brain's registry script from their Session"
        : 'update this side: update breakthrough-company-os on this computer (npx skills update -g), then say "apply the new version to my machines" (把新版套到我的机器上) to a Session; on the company computer, ./maint apply-update',
    };
  }
  if (dataHub && textOf(row['Data Hub base']).trim() !== dataHub) {
    return { code: 'hub', exit: 2, why: `the registry describes Data Hub ${textOf(row['Data Hub base'])}, ${who} is set up for ${dataHub}`, next: "configure again with this company's registry state file" };
  }
  return null;
}

// The company's Lark plan, as my-second-brain writes it into Registry Info
// (setup, and go-organization when the plan changes). The column is the Registry Info field the schema
// names for it; a value that is not one of Lark's three plans, a blank and a missing column read as
// 'unknown', which go-organization.md:23 treats as the free plan.
export const PLANS = Object.freeze(['starter', 'pro', 'enterprise']);
export function planField(schema) {
  const f = (schema?.registry_info?.fields || []).find((x) => x?.key === 'lark_plan' || /\bplan\b/i.test(String(x?.name || '')));
  return f ? f.name : 'Lark plan';
}
export function planOf(infoRows, schema) {
  const row = (infoRows || [])[0];
  if (!row) return 'unknown';
  const v = textOf(first((row.fields || row)[planField(schema)])).trim().toLowerCase();
  if (v === 'free') return 'starter';
  return PLANS.includes(v) ? v : 'unknown';
}
// line_grammar.gate_free_plan: on these plans the lines in `waits` act as the staff member in the
// Data Hub, which needs staff roles, a Pro feature.
export function freePlan(schema) {
  const g = schema?.line_grammar?.gate_free_plan || {};
  // menuLine: the short form a Gate bot's menu says on these plans ({ en, zh }, {what} filled), or null while the
  // synced copy lacks it (the bot's words.mjs stands in, as lark_api.py does for publish_rule).
  const ml = g.menu_line && typeof g.menu_line === 'object' ? g.menu_line : null;
  return { plans: g.plans || ['starter', 'unknown'], waits: g.waits || ['creates', 'reads', 'changes', 'shows'], offers: g.offers || ['answers', 'suggests', 'reports'], why: g.why || '', menuLine: ml };
}
export const waitsForPro = (plan, schema) => freePlan(schema).plans.includes(plan || 'unknown');

// The machine's own row: exactly one with its Name (spaces and case aside), not removed, of its Kind.
export function ownRow(machineRows, { name, kind }) {
  const rows = machineRows.filter((r) => norm(textOf((r.fields || r).Name)) === norm(name));
  if (rows.length !== 1) {
    return { problem: { code: 'count', exit: 2, why: `the Machine Registry has ${rows.length} rows named '${name}'`, next: `the Chief registers it once: registry.py register-machine --kind "${kind}"` } };
  }
  const row = rows[0];
  const f = row.fields || row;
  const removed = textOf(f['Removed on']).trim();
  if (removed) return { problem: { code: 'removed', exit: 2, why: `'${name}' was removed on ${removed.slice(0, 10)}; a removed machine does not run`, next: 'take it off this computer; it stays removed' } };
  const got = textOf(first(f.Kind)).trim();
  if (got !== kind) return { problem: { code: 'kind', exit: 2, why: `'${name}' is registered as a ${got || 'row with no Kind'}, not a ${kind}`, next: 'the Chief corrects the Machine Registry row' } };
  return { row };
}

// What each verb takes after it, from gate_menu (creates and changes take the same for a Pipe or a
// Watcher as for a Gate bot).
function takesOf(schema) {
  const out = {};
  for (const m of schema.line_grammar.gate_menu || []) out[m.verb] = m.takes;
  out.creates ||= 'table';
  out.changes ||= 'table_field';
  return out;
}

const squash = (s) => String(s ?? '').split(/\s+/).filter(Boolean).join(' ');
function paired(s) {
  let depth = 0;
  for (const ch of s) {
    depth += ch === '(' ? 1 : ch === ')' ? -1 : 0;
    if (depth < 0) return false;
  }
  return depth === 0;
}

// The bracket rule: '<Table> (<Field>)' -> { table, field|null }, or null when it does
// not read. The table is the longest registered table name the text starts with (spaces squashed,
// case folded, the name ending at the end, a space or a '('); the field is everything between the
// next '(' and the final ')', its own brackets paired. Text no registered name starts: the field is
// the bracket group that closes it, matched from the end (my-second-brain's _split_field).
// registry-schema.json line_grammar.bracket_rule.cases is the case list both repos run.
export function splitTableField(rest, tables = []) {
  const s = squash(rest);
  if (!s) return null;
  const low = s.toLowerCase();
  let best = null;
  for (const name of tables || []) {
    const n = squash(name);
    if (n && low.startsWith(n.toLowerCase()) && (s.length === n.length || ' ('.includes(s[n.length])) && (best === null || n.length > best.length)) best = n;
  }
  if (best !== null) {
    const table = s.slice(0, best.length);
    const after = s.slice(best.length).trim();
    if (!after) return { table, field: null };
    if (!(after.startsWith('(') && after.endsWith(')'))) return null;
    const field = after.slice(1, -1).trim();
    return field && paired(field) ? { table, field } : null;
  }
  if (!s.endsWith(')')) return s.includes('(') ? null : { table: s, field: null };
  let depth = 0;
  for (let i = s.length - 1; i >= 0; i--) {
    depth += s[i] === ')' ? 1 : s[i] === '(' ? -1 : 0;
    if (depth === 0) {
      const table = s.slice(0, i).trim();
      const field = s.slice(i + 1, -1).trim();
      return table && field ? { table, field } : null;
    }
  }
  return null;
}

// The registered table names (the Table Registry's Table column), for the bracket rule.
export const tableNames = (rows) => (rows || []).map((r) => textOf((r?.fields || r || {}).Table).trim()).filter(Boolean);

// One action per line: a line that does not read, or a verb this Kind may not use, grants
// nothing and is reported. A Kind with no Actions (Support bot, Auditor, Remote Port) has every
// line reported. grants: [{ verb, table?, field?, view?, line }]; bad: [{ line, why }].
export function parseActions(text, kind, schema, tables = []) {
  const allowed = schema.line_grammar.verbs_by_kind?.[kind];
  const takes = takesOf(schema);
  const grants = [];
  const bad = [];
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = /^(\S+)(?:\s+(.*))?$/.exec(line);
    const verb = m[1];
    const rest = (m[2] || '').trim();
    if (!allowed) { bad.push({ line, why: `'${kind}' is not a machine kind of the registry` }); continue; }
    if (!allowed.length) { bad.push({ line, why: `a ${kind} has no Actions` }); continue; }
    if (!allowed.includes(verb)) { bad.push({ line, why: `'${verb}' is not a verb a ${kind} may use (${allowed.join(', ')})` }); continue; }
    const t = takes[verb];
    if (t === 'nothing') {
      if (rest) { bad.push({ line, why: `'${verb}' takes nothing after it` }); continue; }
      grants.push({ verb, line });
    } else if (t === 'table') {
      if (!rest || /[()]/.test(rest)) { bad.push({ line, why: `'${verb}' takes one table name and nothing in brackets` }); continue; }
      grants.push({ verb, table: rest.split(/\s+/).join(' '), line });
    } else if (t === 'table_field') {
      const tf = splitTableField(rest, tables);
      if (!tf) { bad.push({ line, why: `'${verb}' takes a table and at most one field in brackets` }); continue; }
      grants.push({ verb, table: tf.table, ...(tf.field !== null ? { field: tf.field } : {}), line });
    } else if (t === 'table_view') {
      const b = /^(.+?)\s*\(([^()]+)\)$/.exec(rest);
      if (!b || /[()]/.test(b[1]) || !b[2].trim()) { bad.push({ line, why: `'${verb}' takes a table and the name of one of its views in brackets` }); continue; }
      grants.push({ verb, table: b[1].trim().split(/\s+/).join(' '), view: b[2].trim(), line });
    } else {
      bad.push({ line, why: `the schema does not say what '${verb}' takes` });
    }
  }
  return { grants, bad };
}

// A Gate bot's menu: an item with no line is off.
export function menuOf(grants) {
  const on = (v) => grants.some((g) => g.verb === v);
  const tables = (v) => grants.filter((g) => g.verb === v).map((g) => g.table);
  return {
    answers: on('answers'),
    creates: tables('creates'),
    reads: tables('reads'),
    changes: grants.filter((g) => g.verb === 'changes').map((g) => ({ table: g.table, field: g.field ?? null })),
    suggests: on('suggests'),
    reports: on('reports'),
    shows: grants.filter((g) => g.verb === 'shows').map((g) => ({ table: g.table, view: g.view })),
  };
}

// The Staff Roster (registries.staff): matched by Union ID, read from Lark, before any model.
export function staffMember(staffRows, unionId) {
  if (!unionId) return null;
  const hit = staffRows.filter((r) => textOf((r.fields || r)['Union ID']).trim() === unionId
    && textOf(first((r.fields || r).Status)).trim() === 'Active');
  return hit.length === 1 ? hit[0] : null;
}
export const superAdmins = (staffRows) => staffRows.filter((r) => ticked((r.fields || r)['Super Admin'])
  && textOf(first((r.fields || r).Status)).trim() === 'Active');
export const personOf = (row) => userIds((row?.fields || row || {}).Person)[0] || null;

// Every row of one table, as the caller's app, 200 at a time.
export async function readTable(call, base, tableId) {
  const out = [];
  for (let offset = 0; ; ) {
    const d = await call(['base', '+record-list', '--base-token', base, '--table-id', tableId,
      '--limit', '200', '--offset', String(offset), '--format', 'json']);
    const page = recordsIn(d);
    out.push(...page);
    const data = replyData(d);
    if (!data?.has_more || !page.length) return out;
    offset += page.length;
  }
}

// The whole read for one machine: Registry Info, its own row, its Actions (and a Gate bot's menu),
// the Table Registry, and the Staff Roster when asked. { ok: true, me, actions, menu, tables, staff, plan }
// or { ok: false, ...problem }. A bad Actions line is reported in actions.bad, never a stop: the
// machine does what the lines that read allow, and says which did not.
export async function readRegistry({ call, reg, schema, name, kind, dataHub = null, staff = false }) {
  const info = await readTable(call, reg.base, reg.tables.info);
  const p = checkInfo(info, schema, { dataHub, who: `'${name}'` });
  if (p) return { ok: false, ...p };
  const machines = await readTable(call, reg.base, reg.tables.machine);
  const own = ownRow(machines, { name, kind });
  if (own.problem) return { ok: false, ...own.problem };
  const tables = reg.tables.table ? await readTable(call, reg.base, reg.tables.table) : [];
  const actions = parseActions(textOf(own.row.fields.Actions), kind, schema, tableNames(tables));
  let roster = null;
  if (staff) {
    if (!reg.tables.staff) return { ok: false, code: 'no-staff', exit: 2, why: 'the registry has no Staff Roster yet', next: 'the Chief runs registry.py add-registry staff from their Session' };
    roster = await readTable(call, reg.base, reg.tables.staff);
  }
  return { ok: true, me: own.row, actions, menu: kind === 'Gate bot' ? menuOf(actions.grants) : null, tables, staff: roster, plan: planOf(info, schema) };
}
