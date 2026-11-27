#!/usr/bin/env node
// The Support bot daemon. No model: every word it
// sends is a fixed sentence (words.mjs), and it runs no `claude` at all.
//
//   node support-bot.mjs --home <support bot home>
//
// It does five things, all as its own Lark app, in the company's Operations Base:
//   1. a problem report in a private chat: a card with the person's own words, and only their own
//      press writes a "System problem" row into Requests (tickets.mjs);
//   2. a new "System problem" row in Requests (from a Gate bot's "report a problem", a ticket, an
//      alert): a private message to the person it is assigned to (the Super Admin), with a link and
//      never the words;
//   3. a row closed in Requests: the person who asked hears the outcome;
//   4. Machine Health: usage at the 80% line and machines that stopped or a computer's problems,
//      each raised once as a "System problem" row and sent to the Super Admin and the Chief; the
//      row is closed by itself when the computer stops saying so (only what needs a person
//      rings, the same kind is grouped, an all-clear is never pushed);
//   5. once a day, each page author hears how many knowledge CRs wait on their pages.
// It never writes the registry, the Data Hub or a wiki page, and never Machine Health (one row per
// computer, written by that computer's own heartbeat).
//
// Started by launchd (KeepAlive). Like the Watcher it never exits on a configuration problem: it
// parks, writes status.json, says so once when it can, and checks again.

import { existsSync, realpathSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readJson, writeJsonAtomic, now, iso, localDay, makeLog, ensurePrivateDir, sleep, keyLine, kitMachineName, kitLayout } from '#shared/util.mjs';
import { takeLock, lockHeld } from '#shared/lock.mjs';
import { createLark } from '#shared/lark.mjs';
import { createLedger } from '#shared/ledger.mjs';
import { createHeartbeat } from '#shared/heartbeat.mjs';
import { readRegistry, readTable, superAdmins, personOf, textOf as regText, first, roleName, loadSchema } from '#shared/registry.mjs';
import { createRequests, localClock } from '#shared/requests.mjs';
import { normalise } from '#shared/material.mjs';
import { createTickets } from './tickets.mjs';
import { JUDGE, alertsOf, newProblems, toTell, digestOf, rowLink, userOf, textOf, kindOf, statusOf, minutesOf, hhmmToMinutes, localDayOf } from './judge.mjs';
import { wordsFor, sayAlert } from './words.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));

export const LIMITS = {
  TICK_MS: 30_000,
  REQUESTS_EACH_MS: 2 * 60_000,
  HEALTH_EACH_MS: 5 * 60_000,
  REGISTRY_EACH_MS: 60 * 60_000,
  ROSTER_MISS_GAP_MS: 60_000,
  TICKET_TTL_MS: 24 * 3600_000,
  TOLD_KEEP_MS: 180 * 24 * 3600_000,
  TELL_TRIES: 5,
  CATCH_UP_BACK_MS: 5 * 60_000,
  PARK_RECHECK_MS: 60 * 60_000,
  STREAM_DELAY_MS: 3000,
  MAX_LINES: 20,
  LINE_PERCENT: JUDGE.LINE_PERCENT,
  STALE_MS: JUDGE.STALE_MS,
};

export const EXIT = { OK: 0, CONFIG: 2, LARK: 3, SCHEMA: 4, BUSY: 8 };
export const KIND = 'Support bot';

export function supportPaths(home) {
  return {
    home,
    config: join(home, 'config.json'),
    state: join(home, 'state'),
    status: join(home, 'state', 'status.json'),
    heartbeat: join(home, 'state', 'heartbeat.json'),
    lock: join(home, 'state', 'daemon.lock'),
    token: join(home, 'state', 'token.json'),
    ledger: join(home, 'state', 'ledger.json'),
    watch: join(home, 'state', 'watch.json'),
    larkConfig: null,
  };
}

function arg(name) {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : null;
}

function readSecret(cfg) {
  return new Promise((resolve) => {
    execFile(cfg.security_bin || '/usr/bin/security', ['find-generic-password', '-s', cfg.keychain_service, '-a', cfg.keychain_account, '-w'],
      { timeout: 30_000 }, (err, stdout) => resolve(err ? null : String(stdout).replace(/\n$/, '')));
  });
}

const active = (r) => regText(first(r.fields?.Status)).trim() === 'Active';

// The union_id of whoever sent an event, when lark-cli passes one on (a roster row is matched on its
// Person as this app reads it, or on its Union ID, the same as the Gate bot).
export function unionOf(ev) {
  const s = ev?.sender_id;
  return (s && typeof s === 'object' && s.union_id) || ev?.sender?.union_id || ev?.union_id || null;
}

async function main() {
  const home = arg('--home');
  if (!home) { process.stderr.write('FAILED: no --home given.\nNext: run it the way prepare-schedule wrote the plist.\n'); process.exit(EXIT.CONFIG); }
  const paths = supportPaths(home);
  ensurePrivateDir(paths.state);
  const cfg = readJson(paths.config, null);
  const log = makeLog(cfg?.log_file || join(home, 'support-bot.log'));
  const D = { ...LIMITS, ...(cfg?.timing || {}) };
  const w = wordsFor(cfg?.lang);
  const startedAt = now();

  const st = { state: 'starting', last_ticket: null, last_requests: null, last_health: null, last_digest: null };
  const status = (state, extra = {}) => { st.state = state; writeJsonAtomic(paths.status, { ...st, ...extra, state, since: iso(), pid: process.pid }); };

  let lark = null;
  let route = null; // { open_id, name } the Super Admin, or the Chief
  let rosterForPark = null; // reads the Staff Roster alone, once the app can call Lark
  const park = async (code, reason, next) => {
    log('daemon.parked', { code });
    status('parked', { exit_code: code, reason, next });
    process.stderr.write(`FAILED: ${reason}\nNext: ${next}\n`);
    // Parked before the roster was read (its own row is wrong): the roster alone may still say who
    // the Super Admin is, so the stop is said to a person and not only to a file.
    if (lark && !route && rosterForPark) { try { await rosterForPark(); } catch {} }
    if (lark && route?.open_id) {
      try { await lark.send(w.parked(reason, next), { to: { open_id: route.open_id }, idempotencyKey: `park:${code}:${localDay()}` }); } catch {}
    }
    for (;;) {
      await sleep(D.PARK_RECHECK_MS);
      log('daemon.park-recheck', { code });
      const fresh = readJson(paths.config, null);
      if (fresh && JSON.stringify(fresh) !== JSON.stringify(cfg)) process.exit(EXIT.OK);
      const pass = readJson(join(paths.state, 'check-passed.json'), null);
      if (pass && Date.parse(pass.at) > startedAt) process.exit(EXIT.OK);
    }
  };

  const need = ['app_id', 'keychain_service', 'keychain_account', 'lark_bin', 'path', 'machine', 'name', 'lark_config_dir', 'registry', 'operations'];
  const missing = cfg ? need.filter((k) => !cfg[k]) : need;
  if (missing.length) return park(EXIT.CONFIG, `config.json is missing ${missing.join(', ')}`, 'run `support_bot.py configure` again at the computer');
  const ops = cfg.operations;
  if (!ops.base || !ops.requests || !ops.health) return park(EXIT.CONFIG, 'the Operations Base is not in config.json', 'the Chief runs org.py add-operations, then `support_bot.py configure` again with the new state file');

  // One daemon per home: a stale lock is taken over; a live one stops this start, non-zero, and
  // launchd's KeepAlive tries again. status.json is left to the daemon that holds the home.
  const lock = takeLock(paths.lock, { script: 'support-bot.mjs', home, log });
  if (!lock.ok) return lockHeld(log, EXIT.BUSY, `another Support bot daemon is running (pid ${lock.pid})`);

  const secret = await readSecret(cfg);
  if (!secret) return park(EXIT.CONFIG, `the key item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read`, keyLine(cfg.security_bin, cfg.keychain_service, cfg.keychain_account));
  paths.larkConfig = cfg.lark_config_dir;
  ensurePrivateDir(cfg.lark_config_dir);
  lark = createLark({ cfg, paths, secret, log });
  const sockBytes = Buffer.byteLength(join(cfg.lark_config_dir, 'events', cfg.app_id, 'bus.sock'));
  if (sockBytes >= 100) return park(EXIT.CONFIG, `lark-cli's folder ${cfg.lark_config_dir} is too deep for its event socket (${sockBytes} bytes)`, 'run `support_bot.py configure` again with a shorter --lark-config-dir');

  let schema;
  try { schema = loadSchema(cfg.schema_path || join(HERE, 'registry-schema.json')); } catch { return park(EXIT.CONFIG, 'registry-schema.json is missing next to the daemon', 'run `support_bot.py prepare-schedule` again'); }

  // [the registry] its own row, the Staff Roster (who may report, who the Super Admin and the
  // Chief are), read as this app (view only, org.py share-to-app). At start and hourly.
  let roster = [];
  let rosterAt = 0;
  let founder = null;
  const nameOf = (openId) => regText(roster.find((r) => personOf(r) === openId)?.fields?.Name).trim() || null;
  const setRoster = (rows) => {
    roster = rows;
    rosterAt = now();
    const sa = superAdmins(rows);
    const f = rows.find((r) => active(r) && roleName(r.fields?.Role) === 'Chief');
    founder = f && personOf(f) ? { open_id: personOf(f), name: regText(f.fields.Name).trim() || null } : null;
    if (sa.length !== 1) log('roster.super-admin-count', { count: sa.length });
    route = sa.length === 1 && personOf(sa[0]) ? { open_id: personOf(sa[0]), name: regText(sa[0].fields.Name).trim() || null } : founder;
  };
  rosterForPark = async () => setRoster(await readTable(lark.call, cfg.registry.base, cfg.registry.tables.staff));
  const readReg = async () => {
    try {
      return await readRegistry({ call: lark.call, reg: cfg.registry, schema, name: cfg.name, kind: KIND, dataHub: cfg.data_hub || null, staff: true });
    } catch (err) {
      return { ok: false, exit: EXIT.LARK, code: 'lark', why: `the registry could not be read as the Support bot's app (${err.code ?? err.name})`, next: 'the Chief shares the registry Base with the app (org.py share-to-app), then run support_bot.py check' };
    }
  };
  let R = await readReg();
  if (!R.ok) return park(R.exit || EXIT.CONFIG, R.why, R.next);
  if (R.actions.bad.length) log('registry.actions-ignored', { lines: R.actions.bad.length });
  setRoster(R.staff || []);
  let regAt = now();

  const memberOf = (openId, union) => roster.find((r) => active(r) && ((openId && personOf(r) === openId) || (union && regText(r.fields?.['Union ID']).trim() === union))) || null;
  const memberAgain = async (openId, union) => {
    let m = memberOf(openId, union);
    if (m || now() - rosterAt < D.ROSTER_MISS_GAP_MS) return m;
    try { setRoster(await readTable(lark.call, cfg.registry.base, cfg.registry.tables.staff)); } catch (err) { log('roster.read-failed', { code: err.code ?? null }); }
    m = memberOf(openId, union);
    return m;
  };

  const requests = createRequests({ call: lark.call, base: ops.base, tableId: ops.requests, schema, raisedThrough: cfg.name, log });
  // Who it is in Machine Health's Stopped: its registry Name, and on the company computer the
  // kit's machine name, which is the one the heartbeat writes.
  const selfNames = [cfg.name, kitMachineName(cfg.security_bin, home, 'support-bot')].filter(Boolean);
  // A row is judged while its beat is fresh: on the company computer the kit's interval sets that, so
  // the free plan's beat every 600 seconds is never too old between two good beats; never under JUDGE.STALE_MS.
  const kitEvery = Number(kitLayout(cfg.security_bin)?.heartbeat_every);
  const staleMs = Math.max(D.STALE_MS, Number.isFinite(kitEvery) && kitEvery > 0 ? (kitEvery + 300) * 1000 : 0);
  const W = readJson(paths.watch, null) || {};
  W.since ||= startedAt;
  W.told_problem ||= {};
  W.told_closed ||= {};
  W.tell_tries ||= {};
  W.alerts ||= {};
  W.refused ||= {};
  W.digest ||= { day: null, sent: {} };
  const saveW = () => writeJsonAtomic(paths.watch, W);
  saveW();
  const ledger = createLedger(paths.ledger, { liveStates: [] });
  const heart = createHeartbeat(paths);

  const where = (table, record, label) => rowLink(ops.url, table, record) || label(record);
  const tell = async (openId, text, key) => {
    try { await lark.sendAndReadBack(text, { to: { open_id: openId }, idempotencyKey: key }); return true; } catch (err) { log('daemon.tell-failed', { code: err.code ?? null }); return false; }
  };
  // A message that carries a link into the Operations Base goes as a card. In a plain
  // message Lark unfurls the link into a preview of the Requests grid, whose first column shows people's own
  // words (seen in a live test, in the Super Admin's chat); a card's link is a link and nothing more. Read back like a send.
  const tellCard = async (openId, title, text, key) => {
    try {
      const { messageId } = await lark.sendCard({ title, template: 'blue', markdown: text }, { to: { open_id: openId }, idempotencyKey: key });
      const back = await lark.mget([messageId]);
      if (!back.some((m) => m.message_id === messageId)) throw Object.assign(new Error('the card did not read back'), { code: 'readback' });
      return true;
    } catch (err) { log('daemon.tell-failed', { code: err.code ?? null, card: true }); return false; }
  };
  const capped = (lines) => (lines.length > D.MAX_LINES ? [...lines.slice(0, D.MAX_LINES), w.more(lines.length - D.MAX_LINES)] : lines);

  // [2] new System problem rows -> the person each is assigned to (the Super Admin), link only.
  // A ticket's own announce and the scan can meet on the same new row: a row being told about is
  // held here until the send is done, so nobody hears of it twice.
  const telling = new Set();
  async function announce(rows) {
    const by = new Map();
    for (const r of rows.filter((x) => !telling.has(x.id) && !W.told_problem[x.id])) {
      const to = userOf(r.fields?.['Assigned to']) || route?.open_id || founder?.open_id;
      if (!to) { log('problem.nobody', { record: r.id }); continue; }
      if (!by.has(to)) by.set(to, []);
      by.get(to).push(r);
    }
    for (const list of by.values()) for (const r of list) telling.add(r.id);
    for (const [to, list] of by) {
      const lines = list.map((r) => w.problemLine(textOf(r.fields?.['Raised through']) || '?', nameOf(userOf(r.fields?.['Raised by'])),
        where(ops.requests, r.id, w.row)));
      const text = [w.problems(list.length), ...capped(lines), w.problemsFoot].join('\n');
      try {
        if (await tellCard(to, w.problemsTitle(list.length), text, `problems:${list[0].id}:${list.length}`)) {
          for (const r of list) W.told_problem[r.id] = now();
          saveW();
          log('problem.told', { rows: list.length });
        }
      } finally { for (const r of list) telling.delete(r.id); }
    }
  }
  // [3] closed rows -> the person who asked hears the outcome, once.
  async function tellClosed(rows) {
    for (const r of toTell(rows, { since: W.since, told: W.told_closed })) {
      const asker = userOf(r.fields['Raised by']);
      const s = statusOf(r);
      const text = [w.toldHead(kindOf(r), w.told[s] || s), textOf(r.fields.Request) ? w.toldMine(textOf(r.fields.Request)) : null,
        w.toldOutcome(textOf(r.fields.Outcome))].filter(Boolean).join('\n');
      if (await tell(asker, text, `closed:${r.id}`)) {
        W.told_closed[r.id] = now();
        delete W.tell_tries[r.id];
        log('closed.told', { record: r.id, status: s });
      } else {
        W.tell_tries[r.id] = (W.tell_tries[r.id] || 0) + 1;
        if (W.tell_tries[r.id] >= D.TELL_TRIES) { W.told_closed[r.id] = now(); log('closed.gave-up', { record: r.id }); }
      }
      saveW();
    }
  }

  let lastRequests = null;
  async function scanRequests() {
    const rows = await readTable(lark.call, ops.base, ops.requests);
    lastRequests = rows;
    const fresh = newProblems(rows, W.told_problem);
    if (fresh.length) await announce(fresh);
    await tellClosed(rows);
    // Forget only what cannot come back: a told problem row that is no longer Open, after a while
    // (a closed row is remembered for good, so its asker is never told twice), and yesterday's refusals.
    const cut = now() - D.TOLD_KEEP_MS;
    const stillOpen = new Set(rows.filter((r) => statusOf(r) === 'Open').map((r) => r.id));
    for (const [k, t] of Object.entries(W.told_problem)) if (t < cut && !stillOpen.has(k)) delete W.told_problem[k];
    for (const [k, d] of Object.entries(W.refused)) if (d !== localDay()) delete W.refused[k];
    saveW();
    st.last_requests = iso();
    return rows;
  }

  // [4] Machine Health: raise once, tell the Super Admin and the Chief, close by itself when gone.
  const alertTo = () => [...new Set([route?.open_id, founder?.open_id].filter(Boolean))];
  async function scanHealth() {
    const rows = await readTable(lark.call, ops.base, ops.health);
    for (const row of rows) {
      const computer = textOf(row.fields?.Computer);
      if (!computer) continue;
      const alerts = alertsOf(row, { now: now(), line: D.LINE_PERCENT, staleMs, self: selfNames });
      if (alerts === null) { log('health.stale', { computer: computer.slice(0, 40) }); continue; }
      const mine = (W.alerts[computer] ||= {});
      const raised = [];
      for (const a of alerts) {
        if (mine[a.key]) continue;
        const text = sayAlert(w, a);
        try {
          const r = await requests.raise({ kind: 'System problem', request: w.alertRequest(a, text), ref: `alert:${computer}:${a.key}`,
            assignedTo: route?.open_id || founder?.open_id || null, link: rowLink(ops.url, ops.health, row.id) });
          mine[a.key] = { record: r.record, at: now() };
          W.told_problem[r.record] = now();
          saveW();
          // A row already open with this Ref (a state file lost) was told about when it was raised.
          if (r.state === 'raised') raised.push({ text, record: r.record });
          log('alert.raised', { record: r.record, kind: a.kind, how: r.state });
        } catch (err) { log('alert.raise-failed', { kind: a.kind, error: err.kind || err.code || err.name }); }
      }
      const now_ = new Set(alerts.map((a) => a.key));
      for (const [key, x] of Object.entries(mine)) {
        if (now_.has(key)) continue;
        try {
          const c = await requests.close(x.record, { status: 'Done', outcome: w.cleared(localClock(now())) });
          delete mine[key];
          saveW();
          log('alert.cleared', { record: x.record, how: c.state });
        } catch (err) { log('alert.close-failed', { record: x.record, error: err.kind || err.code || err.name }); }
      }
      if (raised.length) {
        const lines = raised.map((x) => `- ${x.text} (${where(ops.requests, x.record, w.row)})`);
        const text = [w.alertHead(computer), ...capped(lines)].join('\n');
        for (const to of alertTo()) await tellCard(to, w.alertTitle(computer), text, `alert:${raised[0].record}:${to}`);
      }
    }
    st.last_health = iso();
  }

  // [5] the daily digest of open knowledge CRs, at digest_at local time, once a day.
  const digestAt = hhmmToMinutes(cfg.digest_at || '09:00') ?? 9 * 60;
  async function digest() {
    const t = now();
    const today = localDayOf(t);
    if (minutesOf(t) < digestAt || W.digest.day === today && W.digest.done) return;
    if (W.digest.day !== today) W.digest = { day: today, sent: {}, done: false };
    const rows = lastRequests || await readTable(lark.call, ops.base, ops.requests);
    let left = 0;
    for (const [who, items] of digestOf(rows, founder?.open_id || null)) {
      if (W.digest.sent[who]) continue;
      const lines = items.map((x) => w.digestLine(x.link || w.digestNoLink(x.record), x.raisedAt));
      const text = [w.digest(items.length), ...capped(lines), w.digestFoot].join('\n');
      if (await tell(who, text, `digest:${today}:${who}`)) { W.digest.sent[who] = true; log('digest.sent', { rows: items.length }); } else left += 1;
    }
    W.digest.done = left === 0;
    saveW();
    st.last_digest = iso();
  }

  // [1] the private chat.
  const today = () => localDay();
  async function onMessage(ev, { catchUp = null } = {}) {
    const msg = normalise(ev, { chat_id: catchUp });
    if (!msg.message_id) return;
    if (!ledger.firstSight(msg.message_id, { from: 'lark' })) return;
    if (msg.chat_type !== 'p2p') { log('msg.not-private', { msg: msg.message_id }); return; }
    if (msg.sender_type && msg.sender_type !== 'user') return;
    if (!msg.sender_id) return;
    const m = await memberAgain(msg.sender_id, unionOf(ev));
    if (!m) {
      if (W.refused[msg.sender_id] !== today()) {
        W.refused[msg.sender_id] = today();
        saveW();
        try { await lark.send(w.refuse, { to: { chat_id: msg.chat_id }, idempotencyKey: `refuse:${msg.sender_id}:${today()}` }); } catch (err) { log('msg.refuse-failed', { code: err.code ?? null }); }
      }
      log('msg.not-on-roster', { msg: msg.message_id });
      return;
    }
    st.last_ticket = iso();
    await tickets.handleMessage({ open_id: msg.sender_id, name: regText(m.fields?.Name).trim() || null, chat_id: msg.chat_id }, msg);
  }

  const tickets = createTickets({
    cfg, paths, lark, log, w, limits: { TTL_MS: D.TICKET_TTL_MS },
    hooks: {
      route: () => route,
      member: (openId) => memberOf(openId, null),
      raise: (t) => requests.raise({ kind: 'System problem', request: t.text, ref: `ticket:${t.message_ids[0]}`, raisedBy: t.from,
        assignedTo: t.to || route?.open_id || null, messageId: t.message_ids[0] }),
      announce: async (record) => {
        if (W.told_problem[record]) return;
        const all = await readTable(lark.call, ops.base, ops.requests);
        const r = all.find((x) => x.id === record);
        if (r) await announce([r]);
      },
    },
  });

  // Messages sent while the stream was down: each known private chat is read again from its last
  // message (the ledger keeps any message from being handled twice).
  async function catchUp() {
    for (const [, c] of Object.entries(tickets.state.chats)) {
      try {
        const list = await lark.listSince(Math.max((c.last || 0) - D.CATCH_UP_BACK_MS, W.since - D.CATCH_UP_BACK_MS), { to: { chat_id: c.chat_id } });
        for (const m of list) {
          const sender = m.sender?.sender_type || m.sender_type;
          if (sender && sender !== 'user') continue;
          await onMessage(m, { catchUp: c.chat_id });
        }
      } catch (err) { log('catchup.failed', { code: err.code ?? null }); }
    }
  }

  // [the tick]
  let due = { requests: 0, health: 0 };
  async function tick() {
    await tickets.sweep();
    if (now() - regAt >= D.REGISTRY_EACH_MS) {
      const again = await readReg();
      regAt = now();
      if (!again.ok) {
        if (['removed', 'kind', 'count', 'schema-older', 'schema-newer'].includes(again.code)) return park(again.exit || EXIT.CONFIG, again.why, again.next);
        log('registry.read-failed', { code: again.code });
      } else { R = again; setRoster(R.staff || []); }
    }
    if (now() >= due.requests) {
      try { await scanRequests(); } catch (err) { log('requests.scan-failed', { code: err.code ?? err.kind ?? err.name }); }
      due.requests = now() + D.REQUESTS_EACH_MS;
    }
    if (now() >= due.health) {
      try { await scanHealth(); } catch (err) { log('health.scan-failed', { code: err.code ?? err.kind ?? err.name }); }
      due.health = now() + D.HEALTH_EACH_MS;
    }
    try { await digest(); } catch (err) { log('digest.failed', { code: err.code ?? err.kind ?? err.name }); }
    const alerts = Object.values(W.alerts).reduce((n, m) => n + Object.keys(m).length, 0);
    heart.beat({ tickets_pending: tickets.pending(), alerts_active: alerts });
    status('running', { tickets_pending: tickets.pending(), alerts_active: alerts });
  }

  let ticking = false;
  const ticker = setInterval(async () => {
    if (ticking) return;
    ticking = true;
    try { await tick(); } catch (err) { log('daemon.tick-error', { error: err.name }); } finally { ticking = false; }
  }, D.TICK_MS);

  status('running');
  log('daemon.start', { pid: process.pid, roster: roster.length, super_admin: route ? 'yes' : 'no' });
  const onFatal = (info) => park(EXIT.LARK, `lark-cli refused the Support bot app three times in a row (${[info.type, info.subtype].filter(Boolean).join('/') || info.code})`, 'check the App ID and Secret, and that the app version with both events is published');
  const msgStream = lark.consume('im.message.receive_v1', (ev) => { onMessage(ev).catch((err) => log('msg.handler-error', { error: err.name })); },
    { onFatal, onReady: () => { catchUp().catch(() => {}); } });
  await sleep(D.STREAM_DELAY_MS);
  const cardStream = lark.consume('card.action.trigger', (ev) => { tickets.handlePress(ev); }, { onFatal });
  ticking = true;
  tick().catch((err) => log('daemon.tick-error', { error: err.name })).finally(() => { ticking = false; });

  const shutdown = async (sig) => {
    log('daemon.stop', { signal: sig });
    clearInterval(ticker);
    msgStream.close(); cardStream.close();
    await tickets.settled();
    // The event bus stops with the bot, not 30 seconds later or never.
    await lark.stopBus();
    status('stopped');
    rmSync(paths.lock, { force: true });
    process.exit(EXIT.OK);
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));
}

if (process.argv[1] && existsSync(process.argv[1]) && fileURLToPath(import.meta.url) === realpathSync(process.argv[1])) {
  main().catch((err) => {
    process.stderr.write(`FAILED: the Support bot daemon hit an unexpected error (${err.name}).\nNext: read the log, then run support_bot.py check.\n`);
    setInterval(() => {}, 1 << 30);
  });
}
