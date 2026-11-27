// The maintenance folder's Lark half: the Super Admin reads System problem
// Requests and Machine Health, and closes a problem row, as themselves (their own person-use
// app's user login), through the shared Requests rules (scripts/shared/requests.mjs:
// columns, Kinds and Statuses from the schema, one close per row, read back). Nothing here writes
// a row, only closes one; nothing here quotes a row into a log.
//
// Called by maint.py only: one JSON object on stdin, one JSON object on stdout.
//   { shared, schema, lark_bin, profile, base, requests, health, verb, ... }
//   verb "me"        -> { ok, open_id }
//   verb "problems"  { all, days, mine } -> { ok, me, rows: [{ id, fields }] }
//   verb "close"     { record, status, outcome } -> { ok, state, status }
//   verb "health"    -> { ok, rows }
// A failure is { ok: false, why, kind } and exit 0: maint.py says it in plain words.

import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const KIND = 'System problem';

const readStdin = () => new Promise((resolve) => {
  let s = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (c) => { s += c; });
  process.stdin.on('end', () => resolve(s));
});

class Refused extends Error {
  constructor(message, kind) { super(message); this.kind = kind; }
}

// One lark-cli call as the person (--as user), with their profile when one is named.
function makeCall(job) {
  return (args) => new Promise((resolve, reject) => {
    const full = [...args, '--as', 'user', ...(job.profile ? ['--profile', job.profile] : [])];
    const child = spawn(job.lark_bin, full, { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    let err = '';
    const timer = setTimeout(() => child.kill('SIGKILL'), 60_000);
    child.stdout.on('data', (c) => { out += c; });
    child.stderr.on('data', (c) => { err += c; });
    child.on('error', (e) => { clearTimeout(timer); reject(new Refused(`lark-cli did not start (${e.code || e.message})`, 'cli')); });
    child.on('close', (code) => {
      clearTimeout(timer);
      let d = null;
      try { d = JSON.parse(out); } catch { d = null; }
      const first = (err || out).trim().split('\n')[0].slice(0, 300);
      if (code !== 0 || !d) return reject(new Refused(first || `lark-cli exit ${code}`, /login|auth|token/i.test(first) ? 'login' : 'refused'));
      if (d.ok === false || (typeof d.code === 'number' && d.code !== 0)) {
        const why = String(d.msg || d.error?.message || d.message || JSON.stringify(d)).slice(0, 300);
        return reject(new Refused(why, /login|auth|token/i.test(why) ? 'login' : 'refused'));
      }
      resolve(d);
    });
  });
}

async function main() {
  const job = JSON.parse(await readStdin());
  const R = await import(pathToFileURL(join(job.shared, 'requests.mjs')).href);
  const P = await import(pathToFileURL(join(job.shared, 'person-base.mjs')).href);
  const G = await import(pathToFileURL(join(job.shared, 'registry.mjs')).href);
  const schema = JSON.parse(readFileSync(job.schema, 'utf8'));
  const call = makeCall(job);

  const me = async () => {
    const d = await call(['auth', 'status', '--json']);
    const id = P.loginIdOf(d);
    if (!id) throw new Refused('lark-cli has no user login on this profile', 'login');
    return id;
  };

  if (job.verb === 'me') return { ok: true, open_id: await me() };

  if (job.verb === 'health') {
    if (!job.health) throw new Refused('no Machine Health table id in maintenance.json', 'config');
    return { ok: true, rows: await G.readTable(call, job.base, job.health) };
  }

  if (!job.requests) throw new Refused('no Requests table id in maintenance.json', 'config');
  // Raised through is required by the writer; a person closing or reading a row is a Session (the contract's word).
  const reqs = R.createRequests({ call, base: job.base, tableId: job.requests, schema, raisedThrough: 'Session' });

  if (job.verb === 'problems') {
    const id = job.mine ? await me() : null;
    let rows = await reqs.open({ kind: KIND, assignedTo: id });
    if (job.all) {
      const since = Date.now() - Math.max(1, Number(job.days) || 7) * 86_400_000;
      const closed = (await reqs.closedSince(since, { raisedThrough: null }))
        .filter((r) => P.cellText(r.fields.Kind) === KIND);
      rows = rows.concat(closed);
    }
    return { ok: true, me: id, rows };
  }

  if (job.verb === 'close') {
    const id = await me();
    const open = await reqs.open({ kind: KIND });
    if (!open.some((r) => r.id === job.record)) {
      // Say why, from the row itself: already closed, another Kind, or not there.
      const d = await call(['base', '+record-get', '--base-token', job.base, '--table-id', job.requests, '--record-id', job.record, '--format', 'json']);
      const row = P.recordsIn(d).find((r) => r.id === job.record);
      if (!row) return { ok: false, kind: 'missing', why: `Request ${job.record} is not in the Requests table` };
      const kind = P.cellText(row.fields.Kind);
      if (kind !== KIND) return { ok: false, kind: 'kind', why: `Request ${job.record} is a ${kind || 'row with no Kind'}, not a System problem: its owner closes it` };
      return { ok: true, state: 'already', status: P.cellText(row.fields.Status) };
    }
    const r = await reqs.close(job.record, { status: job.status, outcome: job.outcome, closedBy: id });
    return { ok: true, state: r.state, status: r.status };
  }
  throw new Refused(`unknown verb ${job.verb}`, 'bad');
}

main().then(
  (res) => { process.stdout.write(`${JSON.stringify(res)}\n`); },
  (e) => { process.stdout.write(`${JSON.stringify({ ok: false, why: String(e.message || e).slice(0, 300), kind: e.kind || 'other' })}\n`); },
);
