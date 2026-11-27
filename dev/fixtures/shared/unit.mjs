// Unit checks of the shared modules build step 12 added or lifted (registry, requests, ledger,
// heartbeat, person-base). Run by dev/shared-accept.py:
//   node unit.mjs <shared dir> <registry-schema.json> <registry-cases.json> <scratch dir>
// Prints PASS/FAIL lines, then COUNT <n>, then RESULTS <json> (what the JS registry reader made of
// every case, which the acceptance compares with the Python reader's).

import { readFileSync, existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const [shared, schemaFile, casesFile, scratch] = process.argv.slice(2);
if (!scratch) { console.log('FAIL SH usage: node unit.mjs <shared dir> <schema> <cases> <scratch>'); process.exit(1); }
const imp = (f) => import(pathToFileURL(join(shared, f)).href);
const R = await imp('registry.mjs');
const Q = await imp('requests.mjs');
const LG = await imp('ledger.mjs');
const HB = await imp('heartbeat.mjs');
const PB = await imp('person-base.mjs');
const U = await imp('util.mjs');
const schema = JSON.parse(readFileSync(schemaFile, 'utf8'));
const C = JSON.parse(readFileSync(casesFile, 'utf8'));

let n = 0;
let failed = 0;
const ok = (id, what, cond, detail = '') => {
  n += 1;
  if (cond) console.log(`PASS ${id} ${what}`);
  else { failed += 1; console.log(`FAIL ${id} ${what}${detail ? `: ${JSON.stringify(detail).slice(0, 400)}` : ''}`); }
};
const slim = (g) => Object.fromEntries(['verb', 'table', 'field', 'view'].filter((k) => g[k] !== undefined).map((k) => [k, g[k]]));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// [RG] the registry reader
const results = { actions: [], info: [], own: [], staff: [], plan: [], roles: [] };
for (const c of C.actions) {
  const r = R.parseActions(c.text, c.kind, schema);
  const grants = r.grants.map(slim);
  results.actions.push({ grants, bad: r.bad.length });
  ok('RG', `Actions, ${c.kind}: ${c.why}`, same(grants, c.grants) && r.bad.length === c.bad, { grants, bad: r.bad });
}
for (const c of C.info) {
  const p = R.checkInfo(c.rows.map((f, i) => ({ id: `i${i}`, fields: f })), schema, { dataHub: c.dataHub });
  results.info.push(p ? p.code : null);
  ok('RG', `Registry Info ${JSON.stringify(c.rows).slice(0, 60)} with Data Hub ${c.dataHub}: ${c.code || 'fine'}`,
    (p ? p.code : null) === c.code && (!p || (p.why && p.next && [2, 4].includes(p.exit))), p);
}
// R15 (step 23 round 4): the company's Lark plan from Registry Info, and whether it makes the record lines wait.
for (const c of C.plan) {
  const plan = R.planOf(c.rows.map((f, i) => ({ id: `i${i}`, fields: f })), schema);
  const waits = R.waitsForPro(plan, schema);
  results.plan.push([plan, waits]);
  ok('RG', `Lark plan, ${c.why}: ${c.plan}${c.waits ? ', record lines wait for Pro' : ''}`, plan === c.plan && waits === c.waits, [plan, waits]);
}
for (const c of C.own) {
  const o = R.ownRow(c.rows, { name: c.name, kind: c.kind });
  results.own.push(o.problem ? o.problem.code : o.row.id);
  ok('RG', `own row '${c.name}' as ${c.kind}: ${c.code || 'found'}`, (o.problem ? o.problem.code : null) === c.code && (c.code || o.row), o);
}
for (const c of C.staff_cases) {
  const m = R.staffMember(C.staff, c.union);
  results.staff.push(m ? m.id : null);
  ok('RG', `Staff Roster by Union ID '${c.union}': ${c.id || 'nobody (not there, left, or blank)'}`, (m ? m.id : null) === c.id && R.personOf(m) === c.person, m);
}
for (const c of C.roles) {
  const r = R.roleName(c.cell);
  results.roles.push(r);
  ok('RG', `Role ${JSON.stringify(c.cell)}: ${c.why}`, r === c.role, r);
}
ok('RG', 'a Role read is never an old name, so what a writer writes from it is Chief or Lead',
  !C.roles.some((c) => Object.hasOwn(R.ROLE_RENAMED, R.roleName(c.cell))) && same(R.ROLE_RENAMED, { Founder: 'Chief', HOD: 'Lead' }), R.ROLE_RENAMED);
const sa = R.superAdmins(C.staff);
ok('RG', 'the Super Admin is the Active row ticked, never a leaver still ticked', sa.length === 1 && sa[0].id === 's1', sa.map((r) => r.id));
const reg = R.registryFromState(C.state);
ok('RG', 'the registry ids come from the Chief\'s state file, Operations included', same(reg, { base: C.reg.base, tables: C.reg.tables, dataHub: C.reg.data_hub, operations: C.reg.operations }), reg);
const menu = R.menuOf(R.parseActions(C.actions[0].text + '\n' + C.actions[1].text, 'Gate bot', schema).grants);
ok('RG', 'a Gate bot\'s menu says which of the seven items are on and on what', menu.answers && menu.suggests && menu.reports
  && same(menu.creates, ['Orders']) && same(menu.reads, ['Orders']) && same(menu.changes, [{ table: 'Orders', field: 'Status' }, { table: 'Customers', field: null }])
  && same(menu.shows, [{ table: 'Orders', view: 'This week' }]), menu);
const off = R.menuOf(R.parseActions('creates Orders', 'Gate bot', schema).grants);
ok('RG', 'an item with no line is off', !off.answers && !off.suggests && !off.reports && !off.reads.length && !off.shows.length && !off.changes.length, off);
ok('RG', 'the verbs and what each takes come from the schema, not the code', same(Object.keys(schema.line_grammar.verbs_by_kind).sort(),
  ['Auditor', 'Gate bot', 'Pipe', 'Remote Port', 'Support bot', 'Watcher']) && schema.line_grammar.gate_menu.length === 7);

// [RQ] the Requests writer, before any call
const shape = Q.requestsShape(schema);
ok('RQ', 'the Requests columns, Kinds and Statuses are the schema\'s', shape.table === 'Requests' && shape.kinds.length === 8
  && same(shape.statuses, ['Open', 'Done', 'Declined', 'Expired']) && Object.keys(shape.fields).length === 16, shape.kinds);
const calls = [];
const stub = async (args) => { calls.push(args); return { ok: true, data: { fields: [], data: [], record_id_list: [] } }; };
let threw = null;
try { Q.createRequests({ call: stub, base: 'ops', tableId: 'tReq', schema }); } catch (e) { threw = e.kind; }
ok('RQ', 'a Requests writer without the machine\'s own name is refused', threw === 'bad');
const rq = Q.createRequests({ call: stub, base: 'ops', tableId: 'tReq', schema, raisedThrough: 'Sales gate bot' });
const tries = [
  [{ kind: 'Complaint', request: 'x', ref: 'r1' }, 'a Kind the schema does not have'],
  [{ kind: 'System problem', request: 'x', ref: ' ' }, 'no Ref'],
  [{ kind: 'System problem', request: '', ref: 'r1' }, 'no Request words'],
];
for (const [a, what] of tries) {
  let k = null;
  try { await rq.raise(a); } catch (e) { k = e.kind; }
  ok('RQ', `raise refuses ${what}, before any call`, k === 'bad' && calls.length === 0, { k, calls: calls.length });
}
let ck = null;
try { await rq.close('rec1', { status: 'Open' }); } catch (e) { ck = e.kind; }
ok('RQ', 'close refuses Open as a closing status', ck === 'bad' && calls.length === 0);
// Two pages of 200 and then 1: both readers ask with an offset until has_more is false.
const pages = [];
const paged = async (args) => {
  pages.push(args[args.indexOf('--offset') + 1]);
  const off = Number(args[args.indexOf('--offset') + 1]);
  const ids = Array.from({ length: off < 400 ? 200 : 1 }, (_, i) => `rec${off + i}`);
  return { ok: true, data: { fields: ['Status', 'Ref'], data: ids.map(() => [['Open'], 'r']), record_id_list: ids, has_more: off < 400 } };
};
const all = await Q.createRequests({ call: paged, base: 'ops', tableId: 'tReq', schema, raisedThrough: 'x' }).byRef('r');
const pagesR = pages.splice(0);
const allT = await R.readTable(paged, 'reg', 'tMachine');
ok('RQ', 'Requests and the registry read every page (200 a page), never only the first', all.length === 401 && same(pagesR, ['0', '200', '400'])
  && allT.length === 401 && same(pages, ['0', '200', '400']), { n: all.length, pagesR, pages });
// R13 (step 23 round 3, R2-F8): the instant itself, epoch milliseconds; wall-clock text with no zone is
// read by Lark in the Base's own zone (8 hours off on a Base left on UTC).
ok('RQ', 'R13: a date and time cell is written as epoch milliseconds, never wall-clock text', Q.cellTime(Date.UTC(2026, 10, 19, 1, 2, 3)) === Date.UTC(2026, 10, 19, 1, 2, 3)
  && typeof Q.cellTime(Date.UTC(2026, 10, 19, 1, 2, 3)) === 'number', Q.cellTime(Date.UTC(2026, 10, 19, 1, 2, 3)));

// [LD] the message ledger
mkdirSync(scratch, { recursive: true });
const lf = join(scratch, 'ledger.json');
const l1 = LG.createLedger(lf, { sections: { wa: { watermark: 0 } } });
ok('LD', 'firstSight is true the first time and false after', l1.firstSight('om_1', { channel: 'c' }) === true && l1.firstSight('om_1') === false && l1.seen('om_1'));
ok('LD', 'a machine\'s own sections are created, each its own copy', l1.raw.wa.watermark === 0);
const l2 = LG.createLedger(lf);
ok('LD', 'a restart keeps the dedupe: the id is still seen', l2.seen('om_1') && l2.firstSight('om_1') === false && !l2.firstSight(''));
l2.addWrite({ ref: 'chat:om_1', record: 'rec_1', table: 'tOrders', by: 'alex', row: 'row-1' });
ok('LD', 'a Source Ref written once is found again', LG.createLedger(lf).written('chat:om_1')?.record === 'rec_1');
const old = U.now() - LG.LEDGER_LIMITS.KEEP_MS - 1000;
const l3 = LG.createLedger(lf);
l3.raw.messages.om_old = { state: 'done', at: old };
l3.raw.messages.om_owed = { state: 'queued', at: old };
l3.save();
const l4 = LG.createLedger(lf);
ok('LD', 'save drops finished messages past the keep window and keeps the ones still owed', !l4.seen('om_old') && l4.seen('om_owed'));
const cx = LG.createContext(join(scratch, 'context'), { maxChars: 10 });
cx.add('c1', [{ id: 'a', sender: 's', sentAt: U.now(), kind: 'text', text: '123456' }, { id: 'b', sender: 's', sentAt: U.now(), kind: 'text', text: '7890ab' }]);
ok('LD', 'the context keeps the newest words within the character limit', same(cx.before('c1', []).map((m) => m.id), ['b']));

// [HB] the beat and the status
const hp = { heartbeat: join(scratch, 'state', 'heartbeat.json'), status: join(scratch, 'state', 'status.json') };
mkdirSync(join(scratch, 'state'), { recursive: true });
const h = HB.createHeartbeat(hp);
h.beat({ waiting: 2 });
h.status('running', { watchers: 1 });
const rb = HB.readHeartbeat(hp.heartbeat);
ok('HB', 'a fresh beat reads fresh, with its pid and counts', rb.fresh && rb.pid === process.pid && rb.waiting === 2);
ok('HB', 'an old beat reads stale', HB.readHeartbeat(hp.heartbeat, { at: U.now() + HB.HEARTBEAT.STALE_MS + 1 }).fresh === false);
ok('HB', 'no beat file reads as none', HB.readHeartbeat(join(scratch, 'nothing.json')) === null);
const sj = JSON.parse(readFileSync(hp.status, 'utf8'));
ok('HB', 'the status file says the state, since when and the pid', sj.state === 'running' && sj.pid === process.pid && sj.since && sj.watchers === 1);

// [PB] the per-person writer, without Lark
ok('PB', 'scopes beyond the asked ones and Lark\'s own are extra', same(PB.extraScopesOf(['a', 'b', 'offline_access', 'x'], ['a', 'b'], ['offline_access']), ['x']));
ok('PB', 'a profile is <prefix>-<slug>', PB.profileFor('gate', 'alex') === 'gate-alex' && PB.profileFor('watcher', 'ali') === 'watcher-ali');
const pw = PB.createPersonWriter({ cfg: { data_hub: 'hub', lark_bin: 'x', path: '/usr/bin' }, paths: { logins: scratch }, log: () => {}, profilePrefix: 'gate', stamps: [['Source Ref', 'ref'], ['Void', null]] });
const cols = [{ name: 'Customer', type: 'text' }, { name: 'Amount', type: 'number' }, { name: 'Source Ref', type: 'text' }, { name: 'Void', type: 'checkbox' }, { name: 'Created by', type: 'created_by' }];
const cells = pw.cellsFor({ ref: 'oc_1:om_1', fields: { Customer: 'Tan', Amount: '1,200', 'Source Ref': 'forged', Void: true, 'Created by': 'x', Nope: 1 } }, cols);
ok('PB', 'a Gate bot row carries only its own stamp (Source Ref), never a forged one, a Void, a system column or an unknown column',
  same(cells, { Customer: 'Tan', Amount: 1200, 'Source Ref': 'oc_1:om_1' }), cells);
ok('PB', 'the profile prefix is the machine\'s own', pw.profileOf('alex') === 'gate-alex');
const wcells = PB.createPersonWriter({ cfg: { data_hub: 'hub' }, paths: { logins: scratch }, log: () => {} })
  .cellsFor({ ref: 'r', note: 'n', fields: { Customer: 'Tan' } }, [{ name: 'Customer', type: 'text' }]);
ok('PB', 'the Watcher\'s default stamps are still Source Ref and Source Note', same(wcells, { Customer: 'Tan', 'Source Ref': 'r', 'Source Note': 'n' }), wcells);

console.log(`COUNT ${n}`);
console.log(`RESULTS ${JSON.stringify(results)}`);
process.exit(failed ? 1 : 0);
