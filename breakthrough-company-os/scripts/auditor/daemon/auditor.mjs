#!/usr/bin/env node
// The Auditor: one pass, started by launchd at the hours configure was given: a scheduled job,
// not a chat bot. It walks each Brain Registry root and reports into Requests with which page, what is
// wrong and a link; it builds no index pages.
//
//   node auditor.mjs --home <home>
//
// It runs as the Auditor's own app: view on the registry Base and the Data Hub, edit on the
// Operations Base (`org.py share-to-app`), and every brain's subtree root shared to it as
// `container` (wiki-sync `share-app --on root`). It writes nothing anywhere but Requests rows in
// Operations: never the wiki, never the Data Hub, never the registry.
//
// One pass: the registry (Registry Info, its own Machine Registry row of Kind Auditor, the Table
// Registry, the Staff Roster, the Brain Registry), the Data Hub's tables, every subtree, then the
// two model checks, then Requests: a new finding is raised once (shared/requests.mjs dedupes
// by Ref), a condition no longer seen in a scope read in full is closed Done, a person's Declined is
// never raised again. State (<home>/state/auditor.json) holds tokens, fingerprints, hashes and dates,
// never a word of a page or a row.
//
// Exit: 0 done · 2 configuration or registration · 3 Lark refused or did not answer · 4 schema
// versions apart · 8 another pass is still running. The reason and the next step are in
// state/status.json, which `auditor.py status` prints.

import { existsSync, rmSync, realpathSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { readJson, writeJsonAtomic, makeLog, homePaths, ensurePrivateDir, cleanEnv, now, iso, sha256, keyLine } from '#shared/util.mjs';
import { takeLock } from '#shared/lock.mjs';
import { createLark, replyData, larkRefusal } from '#shared/lark.mjs';
import { loadSchema, readRegistry, readTable } from '#shared/registry.mjs';
import { createRequests } from '#shared/requests.mjs';
import { cellText } from '#shared/person-base.mjs';
import { createHeartbeat } from '#shared/heartbeat.mjs';
import { readRoute, routeProblems } from '#shared/claude-route.mjs';
import { createWiki, walk, tokenOf, pageUrl, isDenied, ARCHIVED_PREFIX } from './wiki.mjs';
import {
  brainsOf, founderOf, staffIds, tablesOf, successorFindings, pipeActionFindings, tableFindings, rowFindings, pageFindings,
  missingFindings, frozenFindings, memberFindings, finding, requestText, parseRef, typeOf, short, dayText, PROGRAM_CHECKS,
  RETIRED_CHECKS, sweepRule, lastSweepMs, sweepFinding,
} from './checks.mjs';
import { conflictBatches, conflictPrompt, moneyPrompt, readAnswer, runCaged, CONFLICT_KINDS, MONEY_KINDS } from './model.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const EXIT = { OK: 0, CONFIG: 2, LARK: 3, SCHEMA: 4, BUSY: 8 };
const KIND = 'Auditor finding';
const KEEP_RAISED_MS = 400 * 86_400_000;
const KEEP_GONE_MS = 90 * 86_400_000;

const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : null; };
const readSecret = (cfg) => new Promise((resolve) => {
  execFile(cfg.security_bin || '/usr/bin/security', ['find-generic-password', '-s', cfg.keychain_service, '-a', cfg.keychain_account, '-w'],
    { timeout: 30_000 }, (err, stdout) => resolve(err ? null : String(stdout).replace(/\n$/, '')));
});
function schemaFile(cfg) {
  for (const p of [cfg.schema_path, join(HERE, 'registry-schema.json'), join(HERE, '..', '..', 'pipe', 'registry-schema.json')]) {
    if (p && existsSync(p)) return p;
  }
  return null;
}
const WORDS = {
  en: { gone: (d) => `No longer seen by the Auditor on ${d}.`,
    retired: (d) => `Closed by the Auditor on ${d}: it no longer reads link sharing. The Chief's own Session sweeps link sharing weekly.` },
  zh: { gone: (d) => `稽核员在 ${d} 已不再看到这个问题。`,
    retired: (d) => `稽核员在 ${d} 关闭: 它不再读连结分享, 改由 Chief 自己的 Session 每周巡查。` },
};

class Park extends Error {
  constructor(code, reason, next) { super(reason); this.exitCode = code; this.reason = reason; this.next = next; }
}

export async function pass({ cfg, paths, call, log, state, schema, nowMs = now(), runner }) {
  const lang = cfg.lang === 'en' ? 'en' : 'zh';
  const notes = [];
  const found = [];
  const covered = new Set();
  const cover = (check, scope) => covered.add(`${check}|${scope}`);
  const baseUrl = cfg.base_url;
  const hubLink = (tableId, record = null) => `${String(baseUrl).replace(/\/+$/, '')}/base/${cfg.data_hub}?table=${tableId}${record ? `&record=${record}` : ''}`;

  // [the registry] Registry Info, its own row, the Table Registry and the Staff Roster in one read.
  const reg = { base: cfg.registry.base, tables: { info: cfg.registry.info_table, table: cfg.registry.table_table, machine: cfg.registry.machine_table, staff: cfg.registry.staff_table } };
  if (!cfg.registry.brain_table || !cfg.registry.staff_table) throw new Park(EXIT.CONFIG, 'the registry has no Brain Registry or Staff Roster in this configuration', 'configure again with the registry state file of a company in organization mode');
  const r = await readRegistry({ call, reg, schema, name: cfg.name, kind: 'Auditor', dataHub: cfg.data_hub, staff: true });
  if (!r.ok) throw new Park(r.exit, r.why, r.next);
  const brains = brainsOf(await readTable(call, reg.base, cfg.registry.brain_table));
  const machines = await readTable(call, reg.base, reg.tables.machine);
  const tables = tablesOf(r.tables);
  const founder = founderOf(r.staff, brains, cfg.founder || null);
  if (!founder) notes.push('no Chief found in the Staff Roster or the Brain Registry: findings go unassigned');
  const staff = staffIds(r.staff);

  found.push(...successorFindings(brains, nowMs, founder));
  for (const b of brains) cover('successor', b.id || short(b.name));
  for (const b of brains) {
    cover('no-root', b.id || short(b.name));
    if (b.status === 'Active' && !tokenOf(b.root)) found.push(finding('no-root', b.id || short(b.name), 'root', { assignee: founder, vars: { brain: b.name } }));
  }
  found.push(...pipeActionFindings(machines, tables, schema, founder));
  cover('pipe-actions', 'registry');

  // [the Data Hub] read only: which tables are there, every registered table's rows.
  const counts = {};
  const rowsOf = {};
  let hubTables = null;
  try {
    const d = await call(['base', '+table-list', '--base-token', cfg.data_hub, '--format', 'json']);
    const data = replyData(d);
    const list = Array.isArray(data) ? data : (data?.tables || data?.items || []);
    hubTables = list.map((t) => ({ id: t.table_id || t.id, name: t.table_name || t.name })).filter((t) => t.id);
  } catch (err) {
    log('hub.unreadable', { code: err.larkCode ?? err.code ?? null });
    notes.push(`the Data Hub could not be read (${isDenied(err) ? 'refused: is it shared to the Auditor app as view?' : 'Lark did not answer'})`);
  }
  if (hubTables) {
    let all = true;
    for (const t of tables) {
      if (!t.id || !hubTables.some((h) => h.id === t.id)) continue;
      try {
        const rows = await readTable(call, cfg.data_hub, t.id);
        rowsOf[t.id] = rows;
        counts[t.id] = rows.length;
        found.push(...rowFindings(t, rows, { staff, founder, link: hubLink }));
        cover('owner', t.id);
        cover('pipe-row', t.id);
      } catch (err) {
        all = false;
        log('hub.table-unreadable', { table: t.id, code: err.larkCode ?? err.code ?? null });
      }
    }
    found.push(...tableFindings(tables, hubTables, counts, { plan: cfg.plan, founder, link: (id) => hubLink(id) }));
    cover('missing-table', 'hub');
    if (all) cover('rows', 'hub');
  }

  // [the wiki] every root the Brain Registry names, each walked once.
  const wiki = createWiki({ call, baseUrl });
  const prevPages = state.pages || {};
  const newPages = {};
  const seen = new Set();
  const fullRoots = new Set();
  const brainsByRoot = new Map();
  const spaces = new Map();
  const nodesByRoot = new Map();
  const tally = { roots: 0, nodes: 0, pages: 0, unread: 0 };
  state.frozen ||= {};
  for (const b of brains) {
    const root = tokenOf(b.root);
    if (!root || brainsByRoot.has(root)) continue;
    brainsByRoot.set(root, b);
    cover('missing-root', root);
    const w = await walk(wiki, root, { log });
    if (!w.ok) {
      found.push(finding('missing-root', root, 'root', { assignee: founder, link: pageUrl(baseUrl, root), vars: { brain: b.name, why: w.why } }));
      continue;
    }
    tally.roots += 1;
    nodesByRoot.set(root, w.nodes);
    for (const n of w.nodes) seen.add(n.token);
    if (w.space && !spaces.has(w.space)) spaces.set(w.space, b.name);
    const pf = pageFindings(b, root, w.nodes, prevPages, { founder, reviewDays: cfg.review_days || 180, nowMs, baseUrl });
    found.push(...pf.findings);
    Object.assign(newPages, pf.pages);
    for (const k of ['nodes', 'pages', 'unread']) tally[k] += pf.counts[k];
    if (w.complete && !pf.counts.unread) {
      fullRoots.add(root);
      for (const c of ['drift', 'review']) cover(c, root);
    }
    if (b.status === 'Left') {
      if (w.complete) {
        const fz = frozenFindings(b, root, w.nodes.filter((n) => !n.pageError), state.frozen[root], { founder, baseUrl, nowMs });
        found.push(...fz.findings);
        state.frozen[root] = fz.snap;
      }
    } else delete state.frozen[root];
  }
  // A frozen snapshot keeps nodes that left the subtree: a node now seen under another root was
  // adopted and is dropped from it.
  for (const [root, snap] of Object.entries(state.frozen)) {
    if (!brainsByRoot.has(root)) { delete state.frozen[root]; continue; }
    const mine = new Set((nodesByRoot.get(root) || []).map((n) => n.token));
    for (const t of Object.keys(snap.nodes || {})) if (!mine.has(t) && seen.has(t)) delete snap.nodes[t];
  }
  for (const [space, brainName] of spaces) {
    try {
      found.push(...memberFindings(space, await wiki.members(space), brainName, founder));
      cover('member', space);
    } catch (err) {
      log('wiki.members-unreadable', { code: err.larkCode ?? err.code ?? null });
      notes.push(`the members of a wiki space could not be read (${isDenied(err) ? 'refused' : 'no answer'}): space membership is unchecked`);
    }
  }
  const missing = missingFindings(prevPages, seen, fullRoots, brainsByRoot, { founder, baseUrl });
  found.push(...missing);
  const today = dayText(nowMs);
  for (const [token, e] of Object.entries(prevPages)) {
    if (newPages[token]) continue;
    if (!fullRoots.has(e.root) && brainsByRoot.has(e.root)) { newPages[token] = e; continue; }
    const gone = e.gone || today;
    if (nowMs - Date.parse(`${gone}T00:00:00`) < KEEP_GONE_MS) newPages[token] = { ...e, gone };
  }
  state.pages = newPages;

  // [the Chief's link sharing sweep] Only the date the Chief's own Session wrote into the
  // Operations Base. No table yet, or a table with no date, is "never swept". A read Lark refused or did
  // not answer tells nothing: a note says so and no Request is raised or closed.
  const sweep = await readSweep({ cfg, call, schema, log });
  if (sweep.read) {
    const sf = sweepFinding(sweep.lastMs, nowMs, sweep.cadenceDays, founder, sweep.overdueCadences);
    if (sf) found.push(sf);
    cover('sweep', 'operations');
  } else notes.push(`the date of the Chief's link sharing sweep could not be read from the Operations Base (${sweep.why})`);
  tally.sweep = { last: sweep.lastMs === null || sweep.lastMs === undefined ? null : dayText(sweep.lastMs), cadence_days: sweep.cadenceDays,
    overdue_cadences: sweep.overdueCadences, read: sweep.read, table: sweep.table,
    overdue: sweep.read ? Boolean(sweepFinding(sweep.lastMs, nowMs, sweep.cadenceDays, founder, sweep.overdueCadences)) : null };

  // [the model checks] On this computer's Claude route (the subscription unless the switch is on).
  const model = { conflict: 'off', money: 'off' };
  if (cfg.model_checks !== false) {
    const userHome = process.env.HOME;
    const env = cleanEnv({ ...cfg, owner_lark_profile: null });
    const route = readRoute(userHome);
    const problem = await routeProblems({ home: userHome, route, settings: readJson(paths.settings, null), securityBin: cfg.security_bin, env });
    if (!existsSync(paths.settings)) {
      model.conflict = model.money = 'held: no settings file for the model runs yet (auditor.py run or prepare-schedule writes it)';
    } else if (problem) {
      model.conflict = model.money = `held: ${problem.why}`;
      log('model.route-problem', { code: problem.code, route: route.name });
    } else {
      const caged = (which, prompt) => runCaged({ cfg, paths, route, which, prompt, env, log, ...(runner ? { runner } : {}) });
      Object.assign(model, await conflictCheck({ cfg, state, nodesByRoot, brainsByRoot, founder, baseUrl, caged, found, log }));
      model.money = await moneyCheck({ cfg, state, tables, rowsOf, founder, hubLink, caged, found, log });
    }
  }
  return { found, covered, notes, tally, model };
}

// The Sharing Sweeps table in the Operations Base: its ID from configure (the state file's
// operations_tables.sweeps), else found by the name the schema gives it. Read as the Auditor app (edit on
// Operations). No such table yet is "never swept". { read, lastMs, cadenceDays, overdueCadences, table, why? }
async function readSweep({ cfg, call, schema, log }) {
  const rule = sweepRule(schema);
  const out = { read: false, lastMs: null, cadenceDays: rule.cadenceDays, overdueCadences: rule.overdueCadences, table: rule.table };
  try {
    let id = cfg.operations?.[rule.key] || null;
    if (!id) {
      const d = replyData(await call(['base', '+table-list', '--base-token', cfg.operations.base, '--format', 'json']));
      const list = Array.isArray(d) ? d : (d?.tables || d?.items || []);
      const t = list.find((x) => String(x.table_name || x.name || '').trim().toLowerCase() === rule.table.toLowerCase());
      if (!t) return { ...out, read: true };
      id = t.table_id || t.id;
    }
    out.lastMs = lastSweepMs(await readTable(call, cfg.operations.base, id), rule.field);
    return { ...out, read: true };
  } catch (err) {
    log('sweep.unreadable', { code: err.larkCode ?? err.code ?? null });
    const r = larkRefusal(err, `the ${rule.table} table`, { schema });
    return { ...out, why: r.why };
  }
}

// 页页打架: every mirror page that is not archived, read only when some page's text changed since the
// last full read.
async function conflictCheck({ cfg, state, nodesByRoot, brainsByRoot, founder, caged, found, log, baseUrl }) {
  const pages = [];
  for (const [root, nodes] of nodesByRoot) {
    const byToken = new Map(nodes.map((n) => [n.token, n]));
    for (const n of nodes) {
      if (!n.page?.mirror || String(n.title || '').startsWith(ARCHIVED_PREFIX)) continue;
      let top = n;
      while (top && top.depth > 1) top = byToken.get(top.parent);
      pages.push({ token: n.token, root, group: top ? top.title : '', title: n.title, body: n.page.body, hash: n.page.bodyHash });
    }
  }
  const hash = sha256(pages.map((p) => `${p.token}:${p.hash}`).sort().join('\n'));
  if (pages.length < 2) return { conflict: 'nothing to compare' };
  if (state.conflict?.hash === hash) return { conflict: 'unchanged' };
  const rootOf = new Map(pages.map((p) => [p.token, p.root]));
  let dropped = 0;
  for (const batch of conflictBatches(pages)) {
    const { text, labels } = conflictPrompt(batch);
    const res = await caged('conflict', text);
    if (!res.ok) { log('model.conflict-failed', { why: res.why }); return { conflict: `failed: ${res.why}` }; }
    const a = readAnswer(res.answer, labels, { key: 'conflicts', kinds: CONFLICT_KINDS, min: 2 });
    if (!a.ok) { log('model.conflict-unreadable', {}); return { conflict: 'failed: the answer was not the JSON asked for' }; }
    dropped += a.dropped;
    for (const it of a.items) {
      for (let i = 0; i < it.ids.length; i++) {
        for (let j = i + 1; j < it.ids.length; j++) {
          const [x, y] = [it.ids[i], it.ids[j]];
          const b = brainsByRoot.get(rootOf.get(x));
          // One finding per pair and kind, ever: a page edited later does not raise the pair again.
          found.push(finding('conflict', 'wiki', `${x}+${y}-${it.kind}`, {
            assignee: b ? (b.status === 'Left' ? b.caretaker || founder : b.person || founder) : founder,
            link: pageUrl(baseUrl, x), vars: { a: x, b: y, kind: it.kind },
          }));
        }
      }
    }
  }
  state.conflict = { hash, at: iso() };
  if (dropped) log('model.conflict-dropped', { n: dropped });
  return { conflict: `ran (${pages.length} pages${dropped ? `, ${dropped} answer items dropped` : ''})` };
}

// The money third eye: each configured money table, read only when its rows changed since the last read.
async function moneyCheck({ cfg, state, tables, rowsOf, founder, hubLink, caged, found, log }) {
  const names = (cfg.money_tables || []).map((s) => String(s).trim().toLowerCase()).filter(Boolean);
  if (!names.length) return 'no money table configured';
  state.money ||= {};
  const out = [];
  for (const t of tables) {
    if (!names.includes(t.name.toLowerCase()) && !names.includes(t.id.toLowerCase())) continue;
    const rows = rowsOf[t.id];
    if (!rows) { out.push(`${t.id} unread`); continue; }
    const hash = sha256(rows.map((r) => `${r.id}:${JSON.stringify(r.fields)}`).join('\n'));
    if (state.money[t.id] === hash) { out.push(`${t.id} unchanged`); continue; }
    if (!rows.length) { state.money[t.id] = hash; continue; }
    const { text, labels } = moneyPrompt(t, rows);
    const res = await caged('money', text);
    if (!res.ok) { log('model.money-failed', { table: t.id, why: res.why }); out.push(`${t.id} failed: ${res.why}`); continue; }
    const a = readAnswer(res.answer, labels, { key: 'findings', kinds: MONEY_KINDS, min: 1 });
    if (!a.ok) { out.push(`${t.id} failed: the answer was not the JSON asked for`); continue; }
    const byId = new Map(rows.map((r) => [r.id, r]));
    for (const it of a.items) {
      const content = it.ids.map((id) => JSON.stringify(byId.get(id)?.fields || {})).join('|');
      found.push(finding('money', t.id, `${it.ids.join('+')}-${it.kind}-${short(content)}`, {
        assignee: t.dataOwner || founder, table: t.name, record: it.ids.join(','), link: hubLink(t.id, it.ids[0]),
        vars: { table: t.name, records: it.ids.join(', '), kind: it.kind },
      }));
    }
    state.money[t.id] = hash;
    out.push(`${t.id} ran (${rows.length} rows${a.dropped ? `, ${a.dropped} answer items dropped` : ''})`);
  }
  return out.join('; ') || 'no money table in the Table Registry';
}

// [Requests] raise what is new, close what is gone.
export async function report({ cfg, requests, state, found, covered, nowMs = now(), log }) {
  const lang = cfg.lang === 'en' ? 'en' : 'zh';
  const existing = new Map();
  const note = (ref, status, id) => {
    const e = existing.get(ref) || { open: null, statuses: [] };
    if (status === 'Open') e.open = id; else e.statuses.push(status);
    existing.set(ref, e);
  };
  for (const row of await requests.open({ kind: KIND, raisedThrough: cfg.name })) note(cellText(row.fields.Ref).trim(), 'Open', row.id);
  for (const row of await requests.closedSince(0, { raisedThrough: cfg.name })) {
    note(cellText(row.fields.Ref).trim(), cellText(row.fields.Status).trim(), row.id);
  }
  state.raised ||= {};
  const current = new Set();
  const out = { raised: 0, open: 0, closed: 0, skipped: 0, failed: 0 };
  const byRef = new Map();
  for (const f of found) if (!byRef.has(f.ref)) byRef.set(f.ref, f);
  for (const f of byRef.values()) {
    current.add(f.ref);
    const ex = existing.get(f.ref);
    if (ex?.open) { out.open += 1; continue; }
    if (f.type === 'event' && (state.raised[f.ref] || ex)) { out.skipped += 1; continue; }
    if (ex?.statuses.includes('Declined')) { out.skipped += 1; continue; }
    try {
      const res = await requests.raise({ kind: KIND, request: requestText(f, lang), ref: f.ref, assignedTo: f.assignee, link: f.link, table: f.table, record: f.record });
      if (res.state === 'raised') out.raised += 1; else out.open += 1;
      state.raised[f.ref] = dayText(nowMs);
      log('finding.raised', { check: f.check, record: res.record });
    } catch (err) {
      out.failed += 1;
      log('finding.raise-failed', { check: f.check, kind: err.kind || null, code: err.larkCode ?? err.code ?? null });
    }
  }
  for (const [ref, e] of existing) {
    if (!e.open || current.has(ref)) continue;
    const p = parseRef(ref);
    if (p && RETIRED_CHECKS.includes(p.check)) {
      try {
        const res = await requests.close(e.open, { status: 'Done', outcome: WORDS[lang].retired(dayText(nowMs)) });
        if (res.state === 'closed') { out.closed += 1; log('finding.retired', { check: p.check, record: e.open }); }
      } catch (err) {
        out.failed += 1;
        log('finding.close-failed', { check: p.check, kind: err.kind || null });
      }
      continue;
    }
    if (!p || PROGRAM_CHECKS[p.check] !== 'condition' || typeOf(p.check) !== 'condition' || !covered.has(`${p.check}|${p.scope}`)) continue;
    try {
      const res = await requests.close(e.open, { status: 'Done', outcome: WORDS[lang].gone(dayText(nowMs)) });
      if (res.state === 'closed') { out.closed += 1; log('finding.closed', { check: p.check, record: e.open }); }
    } catch (err) {
      out.failed += 1;
      log('finding.close-failed', { check: p.check, kind: err.kind || null });
    }
  }
  for (const [ref, day] of Object.entries(state.raised)) if (nowMs - Date.parse(`${day}T00:00:00`) > KEEP_RAISED_MS) delete state.raised[ref];
  return out;
}

async function main() {
  const home = arg('--home');
  if (!home) { process.stderr.write('usage: node auditor.mjs --home <home>\n'); return EXIT.CONFIG; }
  const cfg = readJson(join(home, 'config.json'), null);
  if (!cfg) { process.stderr.write(`no Auditor is configured in ${home}\n`); return EXIT.CONFIG; }
  const paths = { ...homePaths(home), larkConfig: cfg.lark_config_dir, runs: join(home, 'runs'), lock: join(home, 'state', 'daemon.lock'), audit: join(home, 'state', 'auditor.json') };
  ensurePrivateDir(paths.state);
  ensurePrivateDir(paths.runs);
  if (cfg.lark_config_dir) ensurePrivateDir(cfg.lark_config_dir);
  const log = makeLog(cfg.log_file);
  const heart = createHeartbeat(paths);
  // A stale lock (a gone pid, another user's, one from before this boot) is taken over
  const lock = takeLock(paths.lock, { script: 'auditor.mjs', home, log });
  if (!lock.ok) { log('run.busy', { pid: lock.pid }); return EXIT.BUSY; }
  heart.beat({ running: 1 });
  const started = now();
  const prevStatus = readJson(paths.status, {}) || {};
  log('run.start', {});
  let schema = null;   // read below; the catch's refusal words read it too
  try {
    const schemaPath = schemaFile(cfg);
    if (!schemaPath) throw new Park(EXIT.CONFIG, 'registry-schema.json is missing next to the Auditor', 'run auditor.py prepare-schedule again');
    schema = loadSchema(schemaPath);
    const secret = await readSecret(cfg);
    if (!secret) throw new Park(EXIT.CONFIG, `the key item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read`, keyLine(cfg.security_bin, cfg.keychain_service, cfg.keychain_account, "the Auditor app's Secret: the owner"));
    const lark = createLark({ cfg, paths, secret, log });
    const call = (args) => lark.call(args);
    const state = readJson(paths.audit, {}) || {};
    const res = await pass({ cfg, paths, call, log, state, schema });
    const requests = createRequests({ call, base: cfg.operations.base, tableId: cfg.operations.requests, schema, raisedThrough: cfg.name, log });
    const rep = await report({ cfg, requests, state, found: res.found, covered: res.covered, log });
    state.last = { at: iso(), findings: res.found.length };
    writeJsonAtomic(paths.audit, state);
    const byCheck = {};
    for (const f of res.found) byCheck[f.check] = (byCheck[f.check] || 0) + 1;
    const warn = res.notes.length || rep.failed;
    heart.status(warn ? 'warning' : 'ok', {
      last_run: { at: iso(started), took_s: Math.round((now() - started) / 1000), findings: res.found.length, by_check: byCheck, ...rep, ...res.tally, model: res.model },
      notes: res.notes,
      ...(rep.failed ? { reason: `${rep.failed} Request row(s) could not be written or closed`, next: 'read the log for finding.raise-failed; the next pass tries again' } : {}),
    });
    log('run.done', { findings: res.found.length, raised: rep.raised, closed: rep.closed, failed: rep.failed });
    return EXIT.OK;
  } catch (err) {
    // Lark's own words kept, and a Next that can work for that kind of refusal.
    const r = err instanceof Park ? null : larkRefusal(err, 'a read of the pass', { schema });
    const park = err instanceof Park ? err : new Park(EXIT.LARK, r.why, r.kind === 'lag' ? 'the next pass tries again; if it keeps failing, run auditor.py check at the computer' : r.next.replace('then start it again', 'then run auditor.py check'));
    log('run.parked', { code: park.exitCode, error: err instanceof Park ? null : (err.larkCode ?? err.code ?? err.name) });
    heart.status('parked', { reason: park.reason, next: park.next, exit_code: park.exitCode, last_run: prevStatus.last_run || null });
    return park.exitCode;
  } finally {
    heart.beat({ running: 0 });
    try { rmSync(paths.lock, { force: true }); } catch {}
  }
}

const isMain = () => { try { return realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url)); } catch { return false; } };
if (process.argv[1] && isMain()) {
  main().then((code) => process.exit(code), (err) => { process.stderr.write(`auditor: ${err?.stack || err}\n`); process.exit(1); });
}
