// The shared modules end to end against dev/fixtures/watcher/fake-lark-cli.py, for dev/shared-accept.py.
//   node drive.mjs <spec.json>
// spec: { shared, schema, cfg, paths, reg, step }. Prints one line: RESULT <json>.
// Every call goes through the real shared/lark.mjs (as the machine's app) or the real
// shared/person-base.mjs (as a person's own profile), so the fake sees what Lark would.

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const spec = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const imp = (f) => import(pathToFileURL(join(spec.shared, f)).href);
const { createLark } = await imp('lark.mjs');
const R = await imp('registry.mjs');
const Q = await imp('requests.mjs');
const PB = await imp('person-base.mjs');
const schema = JSON.parse(readFileSync(spec.schema, 'utf8'));
const logs = [];
const log = (ev, f = {}) => logs.push({ ev, ...f });
const lark = createLark({ cfg: spec.cfg, paths: spec.paths, secret: 'cli_TEST-secret-not-real', log, limits: { BACKOFF_MS: 10 } });
const out = {};
const step = spec.step;

const safe = async (fn) => { try { return await fn(); } catch (e) { return { error: e.kind || e.code || e.message }; } };

if (step === 'registry') {
  out.gate = await R.readRegistry({ call: lark.call, reg: spec.reg, schema, name: 'Sales gate bot', kind: 'Gate bot', dataHub: 'hub', staff: true });
  out.wrongKind = await R.readRegistry({ call: lark.call, reg: spec.reg, schema, name: 'Xero pipe', kind: 'Gate bot', dataHub: 'hub' });
  out.support = await R.readRegistry({ call: lark.call, reg: spec.reg, schema, name: 'Support bot', kind: 'Support bot', dataHub: 'hub', staff: true });
}

if (step === 'requests') {
  const rq = Q.createRequests({ call: lark.call, base: spec.reg.operations.base, tableId: spec.reg.operations.requests, schema, raisedThrough: 'Sales gate bot', log });
  const start = Date.now() - 1000;
  out.a1 = await rq.raise({ kind: 'System problem', request: 'The reply card for Orders did not send', ref: 'sales:om_A', raisedBy: 'ou_ali', assignedTo: 'ou_alex', link: 'https://example.invalid/om_A', messageId: 'om_A' });
  out.a2 = await rq.raise({ kind: 'System problem', request: 'The reply card for Orders did not send', ref: 'sales:om_A' });
  out.b = await rq.raise({ kind: 'Data CR', request: 'Orders row: Status', ref: 'sales:om_B', raisedBy: 'ou_ali', assignedTo: 'ou_alex', table: 'Orders', record: 'rec_000001', change: 'Status: Paid' });
  out.closeA = await rq.close(out.a1.record, { status: 'Done', outcome: 'Card sent again', closedBy: 'ou_alex' });
  out.closeAgain = await rq.close(out.a1.record, { status: 'Declined', outcome: 'x' });
  out.a3 = await rq.raise({ kind: 'System problem', request: 'The reply card for Orders did not send', ref: 'sales:om_A' });
  out.open = (await rq.open()).map((r) => r.id).sort();
  out.openCR = (await rq.open({ kind: 'Data CR', assignedTo: 'ou_alex' })).map((r) => r.id);
  out.openNobody = (await rq.open({ assignedTo: 'ou_nobody' })).map((r) => r.id);
  out.closed = (await rq.closedSince(start)).map((r) => r.id);
  out.byRef = (await rq.byRef('sales:om_A')).map((r) => r.id).sort();
  out.badKind = await safe(() => rq.raise({ kind: 'Complaint', request: 'x', ref: 'r' }));
  const hub = Q.createRequests({ call: lark.call, base: 'hub', tableId: 'tReq', schema, raisedThrough: 'Sales gate bot', log });
  out.onHub = await safe(() => hub.raise({ kind: 'System problem', request: 'x', ref: 'r-hub' }));
}

if (step === 'person') {
  const cfg = { ...spec.cfg, lang: 'en' };
  const pw = PB.createPersonWriter({ cfg, paths: spec.paths, log, base: 'hub', profilePrefix: 'gate', stamps: [['Source Ref', 'ref'], ['Void', null]], limits: { BACKOFF_MS: 10 } });
  const alex = { login_open_id: 'ou_alex_login' };
  const row = { id: 'row-1', table_id: 'tOrders', table: 'Orders', ref: 'oc_sales:om_1', fields: { Customer: 'Tan', Amount: '1,200' } };
  out.w1 = await pw.write('alex', row, alex);
  out.w2 = await pw.write('alex', row, alex);
  out.voidRefused = await pw.change('alex', { table_id: 'tOrders', table: 'Orders', record: out.w1.record }, { Void: true }, alex);
  out.voided = await pw.change('alex', { table_id: 'tOrders', table: 'Orders', record: out.w1.record }, { Void: true }, alex, { allowStamps: ['Void'] });
  out.amount = await pw.change('alex', { table_id: 'tOrders', table: 'Orders', record: out.w1.record }, { Amount: '1,250' }, alex);
  out.system = await pw.change('alex', { table_id: 'tOrders', table: 'Orders', record: out.w1.record }, { 'Created by': 'x' }, alex);
  out.notMine = await pw.write('alex', { ...row, id: 'row-2', table_id: 'tOther', table: 'Other', ref: 'oc_sales:om_2' }, alex);
  out.noId = await pw.write('alex', { ...row, id: 'row-3', ref: 'oc_sales:om_3' }, {});
  out.dead = await pw.write('dead', { ...row, id: 'row-4', ref: 'oc_sales:om_4' }, { login_open_id: 'ou_dead_login' });
  out.deadChange = await pw.change('dead', { table_id: 'tOrders', table: 'Orders', record: out.w1.record }, { Amount: 1 }, { login_open_id: 'ou_dead_login' });
}

out.logs = logs;
console.log(`RESULT ${JSON.stringify(out)}`);
