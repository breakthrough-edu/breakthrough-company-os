#!/usr/bin/env node
// A Gate bot daemon: one per Gate bot, each its own Lark
// app, its own group and its own menu, read from the Machine Registry.
//
//   node gate-bot.mjs --home <gate bot home>
//
// It answers only in its group, only a message that @mentions it (or replies to it), only for a
// person Active on the Staff Roster. The program does every read and write; the model has no tool and
// fills closed fields. The Data Hub is reached only as the person talking to it, under that person's
// own Lark login on this bot's app, and every write goes through a card that person presses; writes the
// Table Registry or Lark will not let them make go to the table's Approver as a Data CR in Requests.
// The bot's own app reads the registry and the wiki folders shared to it, and writes Requests.
//
// Started by launchd (KeepAlive). Like the Watcher it never exits on a configuration problem: it parks,
// writes status.json, and re-checks. One exception: started with no HOME it exits at once, since
// launchd always sets HOME and a start by hand should end. It writes only its own heartbeat file.

import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { homedir } from 'node:os';
import { readJson, writeJsonAtomic, now, iso, localDay, makeLog, ensurePrivateDir, cleanEnv, sleep, sha256 } from '#shared/util.mjs';
import { takeLock, lockHeld } from '#shared/lock.mjs';
import { createLark, renderCard, apiArgs, replyData, listOf, botOpenIdOf, larkRefusal, larkKind, larkSaid, publishRule, midSentence } from '#shared/lark.mjs';
import { FILTER_REFUSED } from '#shared/person-base.mjs';
import { createLogins } from '#shared/logins.mjs';
import { createHeartbeat } from '#shared/heartbeat.mjs';
import { createLedger } from '#shared/ledger.mjs';
import { createPersonWriter } from '#shared/person-base.mjs';
import { createPairing } from '#shared/pairing.mjs';
import { createRequests } from '#shared/requests.mjs';
import { admitPress, claim, paintCard, createInflight, parseActionValue } from '#shared/card-core.mjs';
import { normalise } from '#shared/material.mjs';
import { readRoute, routeProblems } from '#shared/claude-route.mjs';
import { wordsFor } from './words.mjs';
import { createStore, menuCard, waitsLine, authCard, doneCard, readsLine, computerZone } from './cards.mjs';
import { createCompany } from './company.mjs';
import { localProblems, larkProblems } from './selfcheck.mjs';
import { classify, senderIds, typedText, createLimits } from './admission.mjs';
import { runModel } from './model.mjs';
import { createWiki } from './wiki.mjs';
import { route as routeJob, entries } from './route.mjs';
import * as approvals from './approvals.mjs';
import * as undo from './undo.mjs';
import * as creates from './items/creates.mjs';
import * as changes from './items/changes.mjs';
import * as reads from './items/reads.mjs';
import * as shows from './items/shows.mjs';
import * as answers from './items/answers.mjs';
import * as suggests from './items/suggests.mjs';
import * as reports from './items/reports.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const ITEMS = { creates, changes, reads, shows, answers, suggests, reports };

export const DAEMON_LIMITS = {
  TICK_MS: 15_000,
  CATCHUP_SLACK_MS: 60_000,
  CATCHUP_BACK_MS: 24 * 3600_000,   // catch-up never reaches further back than this
  CATCHUP_PAGES: 40,                // 50 a page, newest first: a cap drops the oldest
  IGNORED_LOG_MS: 3600_000,
  STATUS_MS: 5 * 60_000,            // status.json is rewritten at least this often while the bot runs
  PARK_RECHECK_MS: 60 * 60_000,
  SELFCHECK_MS: 60 * 60_000,
  CLAUDE_RETRY_MS: 10 * 60_000,
  TOUCH_MS: 24 * 3600_000,
  MEMBERS_MS: 24 * 3600_000,
  PAIR_WAIT_MS: 10 * 60_000,
  PROBE_GAP_MS: 60_000,
  MAX_ATTEMPTS: 3,
  RECEIVED_ONCE_MS: 24 * 3600_000,
  PRIVATE_LINE_MS: 3600_000,        // the private-message line, at most once an hour per person
};
export const EXIT = { OK: 0, CONFIG: 2, LARK: 3, SCHEMA: 4, LOGIN: 7, BUSY: 8, BREACH: 9 };
export const PERSON_STAMPS = Object.freeze([['Source Ref', 'ref'], ['Void', null]]);   // gate_source_stamp
export const LOGIN_MARK = '.breakthrough-gate-login';

export function gatePaths(home) {
  return {
    home,
    config: join(home, 'config.json'),
    state: join(home, 'state'),
    status: join(home, 'state', 'status.json'),
    heartbeat: join(home, 'state', 'heartbeat.json'),
    lock: join(home, 'state', 'daemon.lock'),
    token: join(home, 'state', 'token.json'),
    ledger: join(home, 'state', 'ledger.json'),
    cards: join(home, 'state', 'cards.json'),
    queue: join(home, 'state', 'queue.json'),
    people: join(home, 'state', 'people.json'),
    rate: join(home, 'state', 'rate.json'),
    runs: join(home, 'runs'),
    logins: join(home, 'logins'),
    settings: join(home, 'claude-settings.json'),
    larkConfig: null,
  };
}

// A person's folder name: short, stable, and not their name.
export const slugOf = (openId) => `p${sha256(openId).slice(0, 10)}`;

// The rate numbers the company computer's settings file holds (numbers only, each in a range).
export function rateSettings(file) {
  const raw = (file && readJson(file, null)) || {};
  const pick = (k, d, lo, hi) => { const v = raw[k]; return typeof v === 'number' && v >= lo && v <= hi ? v : d; };
  return { perHour: pick('gate_bot_messages_per_person_hour', 30, 1, 1000), breakerFailures: pick('gate_bot_breaker_failures', 5, 1, 100), breakerMinutes: pick('gate_bot_breaker_minutes', 10, 1, 240) };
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


async function main() {
  const home = arg('--home');
  if (!home) { process.stderr.write('FAILED: no --home given.\nNext: run it the way prepare-schedule wrote the plist.\n'); process.exit(EXIT.CONFIG); }
  const paths = gatePaths(home);
  ensurePrivateDir(paths.state);
  const cfg = readJson(paths.config, null);
  const log = makeLog(cfg?.log_file || join(home, 'gate-bot.log'));
  const D = { ...DAEMON_LIMITS, ...(cfg?.timing || {}) };
  const T = wordsFor(cfg?.lang);
  const LANG = cfg?.lang === 'en' ? 'en' : 'zh';
  const startedAt = now();
  const st = { state: 'starting', last_message: null, last_card: null, last_write: null, menu: null };
  // `since` is when the state began; `updated_at` is when the file was written, so a
  // reader can tell how old Last message and the counts are. The tick rewrites it every STATUS_MS.
  // What a state was entered with (a pause's reason and next) stays in every rewrite until the state changes.
  let since = null;
  let statusAt = 0;
  let stateExtra = {};
  const status = (state, extra = {}) => {
    if (state !== st.state || !since) { since = iso(); stateExtra = {}; }
    stateExtra = { ...stateExtra, ...extra };
    st.state = state;
    statusAt = now();
    writeJsonAtomic(paths.status, { ...st, ...stateExtra, state, since, updated_at: iso(), pid: process.pid });
  };
  let lark = null;
  const streams = [];

  const park = async (code, reason, next) => {
    for (const s of streams) { try { s.close(); } catch {} }
    log('daemon.parked', { code, reason });
    status('parked', { exit_code: code, reason, next });
    process.stderr.write(`FAILED: ${reason}\nNext: ${next}\n`);
    for (;;) {
      await sleep(D.PARK_RECHECK_MS);
      log('daemon.park-recheck', { code });
      const fresh = readJson(paths.config, null);
      if (fresh && JSON.stringify(fresh) !== JSON.stringify(cfg)) process.exit(EXIT.OK);
      const pass = readJson(join(paths.state, 'check-passed.json'), null);
      if (pass && Date.parse(pass.at) > startedAt) process.exit(EXIT.OK);
    }
  };

  const need = ['name', 'app_id', 'keychain_service', 'keychain_account', 'lark_bin', 'claude_bin', 'path', 'machine', 'lark_config_dir', 'data_hub', 'registry', 'operations'];
  const missing = cfg ? need.filter((k) => !cfg[k]) : need;
  if (missing.length) return park(EXIT.CONFIG, `config.json is missing ${missing.join(', ')}`, 'run `gate_bot.py configure` again at the computer');
  // With no HOME, lark-cli keeps each person's login in a file store inside the bot's own
  // folders, where check cannot read it (a live test started it that way by hand). The bot does not start that way:
  // it exits at once, non-zero, with its plain line. It does not park: launchd always
  // sets HOME, so only a start by hand meets this, and a parked process there looks like a bot that runs.
  if (!process.env.HOME) {
    const reason = 'the environment that started the Gate bot has no HOME, so lark-cli would keep the people\'s logins where check cannot read them';
    const next = 'start it the way prepare-schedule printed (launchd sets HOME), or set HOME to the bot user\'s own home folder in whatever starts it, then start it again';
    log('daemon.exited', { code: EXIT.CONFIG, reason: 'no HOME' });
    status('exited', { exit_code: EXIT.CONFIG, reason, next });
    process.stderr.write(`FAILED: ${reason}. It has stopped.\nNext: ${next}\n`);
    process.exit(EXIT.CONFIG);
  }

  // One daemon per home: a stale lock is taken over; a live one stops this start, non-zero, and
  // launchd's KeepAlive tries again. Nothing is written to status.json: it belongs to the daemon that holds the home.
  const lock = takeLock(paths.lock, { script: 'gate-bot.mjs', home, log });
  if (!lock.ok) return lockHeld(log, EXIT.BUSY, `another daemon runs this Gate bot (pid ${lock.pid})`);

  const local = localProblems(cfg, home);
  if (local) return park(local.exit, local.why, local.next);
  if (!existsSync(paths.settings)) return park(EXIT.CONFIG, 'the model settings file is missing', 'run `gate_bot.py prepare-schedule` again');
  const secret = await readSecret(cfg);
  if (!secret) return park(EXIT.CONFIG, `the key item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read`, 'the owner installs the App Secret again (add-a-gate-bot.md)');
  paths.larkConfig = cfg.lark_config_dir;
  ensurePrivateDir(cfg.lark_config_dir);
  ensurePrivateDir(paths.runs); ensurePrivateDir(paths.logins); ensurePrivateDir(join(paths.state, 'unparsed'));
  lark = createLark({ cfg, paths, secret, log });
  const schema = JSON.parse(readFileSync(cfg.schema_path || join(HERE, 'registry-schema.json'), 'utf8'));
  const scopes = JSON.parse(readFileSync(join(HERE, 'scopes.json'), 'utf8'));
  const mirrorRule = JSON.parse(readFileSync(join(HERE, 'mirror-rule.json'), 'utf8'));
  const company = createCompany({ call: lark.call, cfg, schema, log, mirrorRule });

  let V = await company.refresh({ force: true });
  const store = createStore(paths.cards);
  if (!V.ok) {
    // A removed bot repaints every card still waiting, so nobody presses into nothing.
    if (V.problem.code === 'removed') {
      for (const c of store.all().filter((x) => x.state === 'pending' && x.cardId)) {
        c.state = 'removed';
        await paintCard({ lark, item: c, card: doneCard(c.payload?.table || cfg.name, T.removed, { template: 'grey' }), save: store.save, log, idField: 'card' });
      }
    }
    return park(V.problem.exit || EXIT.CONFIG, V.problem.why, V.problem.next);
  }
  // The group's own name, read where gate 6 reads the group, for the private-message line.
  let groupName = null;
  const onChat = (info) => { const n = String(info?.name || '').trim(); if (n) groupName = n.slice(0, 80); };
  const lp = await larkProblems({ call: lark.call, cfg, chat: V.chat, log, shipped: scopes.app, schema, onChat });
  if (lp) return park(lp.exit, lp.why, lp.next);
  const userHome = process.env.HOME || homedir();
  const routeNow = () => readRoute(userHome);
  const env = cleanEnv({ ...cfg, owner_lark_profile: null });
  {
    const rp = await routeProblems({ home: userHome, route: routeNow(), settings: readJson(paths.settings, null), securityBin: cfg.security_bin, env });
    if (rp) return park(rp.code === 'no-key' ? EXIT.LOGIN : EXIT.CONFIG, `Claude route: ${rp.why}`, rp.next);
  }
  // The bot's own open_id (to know a message @mentions it), read through botOpenIdOf, whatever
  // envelope lark-cli keeps; if bot/v3/info carries none, the group's bot list, which carries it as
  // bot_id, when the bot is the only bot there. Never a guess.
  let botOpenId = null;
  let botWhy = null;
  try {
    const info = await lark.call(apiArgs('GET', '/open-apis/bot/v3/info'));
    botOpenId = botOpenIdOf(info);
    if (!botOpenId) {
      const d = info && typeof info === 'object' ? info : {};
      botWhy = `lark-cli's answer to GET /open-apis/bot/v3/info carries no bot.open_id (its keys: ${Object.keys(d).join(', ') || 'none'}; data's keys: ${Object.keys((d.data && typeof d.data === 'object') ? d.data : {}).join(', ') || 'none'})`;
      log('daemon.bot-info-shape', { keys: Object.keys(d).join(','), data_keys: Object.keys((d.data && typeof d.data === 'object') ? d.data : {}).join(',') });
    }
  } catch (err) {
    log('daemon.bot-info-failed', { code: err.larkCode ?? err.code ?? null });
    const r = larkRefusal(err, 'GET /open-apis/bot/v3/info', { shipped: scopes.app, schema, onInvalid: `turn the app's Bot capability on in the developer console; ${midSentence(publishRule(schema))}; then start it again` });
    botWhy = r.why;
    if (r.kind !== 'lag') return park(EXIT.LARK, `the bot's own id could not be read: ${r.why}`, r.next);
  }
  if (!botOpenId) {
    try {
      const bots = listOf(await lark.call(['im', 'chat.members', 'bots', '--chat-id', V.chat]), 'items');
      if (bots.length === 1 && /^ou_/.test(String(bots[0].bot_id || ''))) { botOpenId = bots[0].bot_id; log('daemon.bot-id-from-group', { bots: 1 }); }
      else botWhy = `${botWhy}; its group lists ${bots.length} bots, so which one is this bot cannot be told`;
    } catch (err) {
      log('daemon.group-bots-failed', { code: err.larkCode ?? err.code ?? null });
      botWhy = `${botWhy}; and the group's bot list could not be read (${larkRefusal(err, 'im chat.members bots', { schema }).why})`;
    }
  }
  if (!botOpenId) return park(EXIT.LARK, `the bot's own id could not be read: ${botWhy}`, 'leave this bot as the only bot in its group and start it again; if it still parks, send this line to whoever looks after the company layer');

  const heart = createHeartbeat(paths);
  const ledger = createLedger(paths.ledger, { liveStates: ['queued', 'waiting'], sections: { bot: { messages: [] }, seen: { lastAt: 0 } } });
  // Every write recorded (the speaker's own press or an Approver's) is a decision line: who pressed, the Ref,
  // the table and the record. Ids only.
  const addWrite = ledger.addWrite;
  ledger.addWrite = (w) => { addWrite(w); log('decision.write', { by: w.by, ref: w.ref, table: w.table_id, record: w.record, level: w.level, kind: w.kind }); };
  const botMessages = new Set(ledger.raw.bot.messages);
  const rememberBot = (id) => { if (!id || botMessages.has(id)) return; botMessages.add(id); ledger.raw.bot.messages.push(id); if (ledger.raw.bot.messages.length > 5000) ledger.raw.bot.messages.splice(0, 1000); ledger.save(); };
  const limits = createLimits(paths.rate, rateSettings(cfg.settings_file));
  // Ordinary group messages dropped: counts only, also in status.json, split by kind
  // (not for the bot, the bot's own messages, any other sender), never a text or a sender.
  const ignored = { hour: 0, total: 0, by: { not_for_bot: 0, own: 0, other: 0 }, hourBy: { not_for_bot: 0, own: 0, other: 0 } };
  const ignoredKind = (ev, why) => {
    if (why === 'mention') return 'not_for_bot';
    const sid = senderIds(ev).openId;
    return botMessages.has(ev?.message_id) || (sid && (sid === botOpenId || sid === cfg.app_id)) ? 'own' : 'other';
  };
  const pw = createPersonWriter({ cfg, paths, log, base: cfg.data_hub, profilePrefix: 'gate', stamps: PERSON_STAMPS });
  const pairing = createPairing({ cfg, paths, log, prefix: 'gate', scopes: scopes.person, larkOwn: scopes.lark_own, mark: LOGIN_MARK });
  const requests = createRequests({ call: lark.call, base: cfg.operations.base, tableId: cfg.operations.requests, schema, raisedThrough: cfg.name, log });
  const wiki = createWiki({ call: lark.call, log, limits: cfg.timing?.wiki || {} });
  const logins = createLogins({ cfg, env, cwd: paths.state, log, probeGapMs: D.PROBE_GAP_MS, route: routeNow, settingsFile: paths.settings });
  const inflight = createInflight();
  const web = String(cfg.lark_web || 'https://www.larksuite.com').replace(/\/+$/, '');
  // The Data Hub's time zone, read once as a speaker (it holds base:app:read) and kept an hour.
  let zoneAt = 0;
  let zoneName = null;
  let zoneWhy = null;

  // [people] who authorized on this bot's app, on this computer.
  const P = readJson(paths.people, null) || { people: {} };
  P.people ||= {};
  // A login removed while the bot runs (gate_bot.py logins --remove, someone leaving) is gone from disk:
  // it is dropped here too, so no later save writes it back.
  const savePeople = () => {
    for (const slug of Object.keys(P.people)) if (!pairing.has(slug) && !pairingNow.has(slug)) delete P.people[slug];
    writeJsonAtomic(paths.people, P);
  };
  const pairingNow = new Map();   // slug -> { jobs: [] }

  // [queue] on disk, so a restart loses no message. A job waiting for a login is re-asked after a restart.
  const Q = readJson(paths.queue, null) || { jobs: [] };
  for (const j of Q.jobs) delete j.waiting;
  const saveQ = () => writeJsonAtomic(paths.queue, Q);
  let paused = null;
  let claudeDown = null;
  let busy = false;

  const G = {
    cfg, paths, T, log, lark, store, ledger, pw, pairing, requests, wiki, web,
    V: () => V,
    fresh: async () => { V = await company.refresh({ force: true }); return V; },
    link: (tableId, recordId, viewId = null) => `${web}/base/${cfg.data_hub}?table=${tableId}${recordId ? `&record=${recordId}` : ''}${viewId ? `&view=${viewId}` : ''}`,
    people: {
      dead(slug) { if (P.people[slug]) { P.people[slug].dead = true; savePeople(); log('login.dead', { person: slug }); } },
    },
    loginOf(slug) {
      const p = P.people[slug];
      return p && !p.dead && p.login_open_id && pairing.has(slug) ? { login_open_id: p.login_open_id } : null;
    },
    async model(kind, text) {
      const route = routeNow();
      const model = kind === 'answer' ? (cfg.model_answer || cfg.model_draft) : (kind === 'route' || kind === 'pick-pages' ? (cfg.model_route || cfg.model_draft) : cfg.model_draft);
      return runModel({ cfg, paths, kind, text, model, env, log, route });
    },
    async sendCard(c, rendered, openId) {
      try {
        const { cardId, messageId } = await lark.sendCard(rendered, { to: { open_id: openId }, idempotencyKey: c.id });
        c.cardId = cardId; c.messageId = messageId;
        // The send reads back, and its chat is where a press on it must come from.
        try { const back = await lark.mget([messageId]); c.chatId = back.find((m) => m.message_id === messageId)?.chat_id || null; } catch (err) { log('card.readback-failed', { card: c.id, code: err.code ?? null }); }
        store.save();
        st.last_card = iso();
      } catch (err) { log('card.send-failed', { card: c.id, code: err.code ?? null }); }
    },
    async sendPlain(openId, rendered) {
      try { await lark.sendCard(rendered, { to: { open_id: openId } }); } catch (err) { log('card.send-failed', { code: err.code ?? null }); }
    },
    async tellPrivate(openId, text) {
      if (!openId) return;
      try { await lark.send(text, { to: { open_id: openId } }); } catch (err) { log('tell.failed', { code: err.code ?? null }); }
    },
    // A job a menu button started has no message of its own. Its reply goes to the
    // menu card it came from (in the group); with no card message to reply to, to the presser privately.
    // A failed reply is always logged, with Lark's code.
    async replyGroup(job, text) {
      const to = job.replyTo || (job.fromMenu ? null : job.id);
      if (!to) { log('reply.private', { why: 'menu' }); return G.tellPrivate(job.person?.open_id, text); }
      try {
        const out = await lark.call(['im', '+messages-reply', '--message-id', to, '--markdown', text]);
        rememberBot(replyData(out)?.message_id);
      } catch (err) { log('reply.failed', { code: err.code ?? null, lark_code: err.larkCode ?? null, menu: Boolean(job.fromMenu) }); }
    },
    // When the Base's zone cannot be read, the read time is the computer's own zone, and
    // every such read says so in the log (tz.fallback, with why and the zone used) and on the card.
    async zone(slug) {
      let why = null;
      if (!slug) why = 'no-login';
      else if (zoneName !== null && now() - zoneAt < 3600_000) why = zoneName ? null : zoneWhy;
      else {
        try { zoneName = await pw.zone(slug); zoneWhy = zoneName ? null : 'empty'; } catch (err) { log('zone.read-failed', { code: err.code ?? null }); zoneName = ''; zoneWhy = 'failed'; }
        zoneAt = now();
        why = zoneWhy;
      }
      if (!why) return zoneName;
      log('tz.fallback', { why, zone: computerZone() });
      return null;
    },
    async replyCard(job, c, rendered) {
      try {
        const made = await lark.call(apiArgs('POST', '/open-apis/cardkit/v1/cards', { data: { type: 'card_json', data: JSON.stringify(renderCard(rendered)) } }));
        const cardId = replyData(made)?.card_id;
        const out = await lark.call(['im', '+messages-reply', '--message-id', job.id, '--msg-type', 'interactive', '--content', JSON.stringify({ type: 'card', data: { card_id: cardId } })]);
        c.cardId = cardId; c.messageId = replyData(out)?.message_id || null; c.chatId = V.chat;
        rememberBot(c.messageId);
        store.save();
      } catch (err) { log('reply.card-failed', { code: err.code ?? null }); }
    },
    paint: (c, rendered) => paintCard({ lark, item: c, card: rendered, save: store.save, log, idField: 'card' }),
    // An approval pressed before the approver had a login is kept, and pressed for them
    // once the login is made: the card read fresh, still pending, the presser still Active, claimed as a press is.
    async resumePress(cardId, action, evx, presserP) {
      const target = store.get(cardId);
      if (!target || target.state !== 'pending') { log('press.resume-stale', { card: cardId }); await G.tellPrivate(presserP.open_id, T.staleCard); return; }
      V = await company.refresh({ force: true });
      if (!V.ok || !V.byOpen(presserP.open_id)) { log('press.resume-refused', { card: cardId }); return; }
      if (target.expiresAt && now() > target.expiresAt) { await approvals.tick(G); return; }
      claim(target, store.save);
      log('press.resumed', { card: cardId, action });
      try { await approvals.press(G, target, action, evx, presserP); } catch (err) { log('card.press-error', { card: target.id, error: err.name, message: String(err.message).slice(0, 60) }); }
      if (target.state === 'claimed') { target.state = 'pending'; store.save(); }
      st.last_write = iso();
    },
    // The speaker's own login on this app; null while one is being made (the job waits).
    // `after` is what waits on this login besides a queued message (an approval press):
    // it runs once the login is made, and the words said then promise only what will run.
    async ensureLogin(person, job, { after = null } = {}) {
      const slug = slugOf(person.open_id);
      if (G.loginOf(slug)) return slug;
      if (pairingNow.has(slug)) { if (job) pairingNow.get(slug).jobs.push(job); if (after) pairingNow.get(slug).after.push(after); return null; }
      pairingNow.set(slug, { jobs: job ? [job] : [], after: after ? [after] : [] });
      try {
        pairing.fresh(slug);
        await pairing.addProfile(slug, secret);
        const { url, device } = await pairing.start(slug);
        await lark.sendCard(authCard(T, url, cfg.name), { to: { open_id: person.open_id }, idempotencyKey: `auth-${slug}-${now()}` });
        log('pair.card-sent', { person: slug });
        finishPairing(slug, device, person);
      } catch (err) {
        log('pair.failed', { person: slug, code: err.code ?? null });
        pairing.remove(slug);
        const waiting = pairingNow.get(slug)?.jobs || [];
        pairingNow.delete(slug);
        dropJobs(waiting, 'pair-failed');
        await G.tellPrivate(person.open_id, T.authFailed(err.message));
      }
      return null;
    },
    // A failure of the speaker's own login while reading: a dead login asks again; the job waits.
    // A refusal is classified with the shared larkKind and said for what was
    // asked (a lookup is not "没有写"). A refused column read means the person cannot open that table at
    // all: they hear which table and who can share it, and no Data CR is raised (there is nothing they
    // could change). A write Lark refuses after a good read stays a Data CR (the items' press paths).
    // The log keeps Lark's code and message either way.
    async personFailed(job, slug, err, { item = null, table = null } = {}) {
      if (err?.kind === 'login') { G.people.dead(slug); await G.ensureLogin(job.person, job); return { waiting: true }; }
      if (err?.kind === 'refused') {
        const kind = larkKind(err);
        log('person.refused', { item, stage: err.stage || 'rows', kind, lark_code: err.larkCode ?? err.code ?? null, message: String(err.larkMessage || '').slice(0, 78) });
        const act = T.act[item] || T.act.default;
        const owner = V.founder?.()?.name || V.superAdmin?.()?.name || T.theOwner;
        // On the free plan a share is not the way (go-organization.md:23 forbids sharing
        // the Data Hub with staff there); the lookup waits for Pro.
        const Vn = await G.fresh().catch(() => V);
        if (Vn?.free) await G.replyGroup(job, T.waitsForPro(act));
        else if (kind === 'denied' && err.stage === 'columns') await G.replyGroup(job, T.cannotOpen(act, table || '', owner));
        else await G.replyGroup(job, T.refusedPlain(act, larkSaid(err), owner));
        return {};
      }
      // A filter Lark will not run is not "try again": the same filter fails the same way.
      if (FILTER_REFUSED.has(Number(err?.larkCode ?? err?.code))) {
        log('person.filter-refused', { item, lark_code: err?.larkCode ?? err?.code ?? null });
        await G.replyGroup(job, T.filterRefused(T.act[item] || T.act.default, larkSaid(err)));
        return {};
      }
      log('person.read-failed', { item, kind: err?.kind || 'other', code: err?.code ?? null, lark_code: err?.larkCode ?? null });
      return { retry: true, said: err?.larkCode || err?.larkMessage ? larkSaid(err) : (err?.message || null), item };
    },
  };

  function dropJobs(jobs, why) {
    for (const j of jobs) { ledger.mark(j.id, { state: 'dropped', why }); Q.jobs = Q.jobs.filter((x) => x.id !== j.id); }
    ledger.save(); saveQ();
  }

  function finishPairing(slug, device, person) {
    inflight.track(async () => {
      let st0 = null;
      let why = null;
      try { st0 = await pairing.finish(slug, device, { timeoutMs: D.PAIR_WAIT_MS }); } catch (err) { why = err.message; }
      const waiting = pairingNow.get(slug)?.jobs || [];
      const problem = st0 ? pairing.problem(st0, person.open_id) : { code: 'unfinished', why };
      const fresh = await company.refresh({ force: true }).catch(() => V);
      const still = fresh?.ok && fresh.byOpen(person.open_id);
      if (problem || !still) {
        pairing.remove(slug);
        pairingNow.delete(slug);
        dropJobs(waiting, 'pair-refused');
        log('pair.refused', { person: slug, code: problem?.code || 'roster' });
        if (problem?.code === 'other-person') {
          await G.tellPrivate(person.open_id, T.authOther);
          if (st0?.open_id) await G.tellPrivate(st0.open_id, T.authOther);
        } else if (problem?.code === 'extra') await G.tellPrivate(person.open_id, T.authExtra);
        else if (!still) await G.tellPrivate(person.open_id, T.notOnRoster);
        else await G.tellPrivate(person.open_id, T.authFailed(problem.why));
        return;
      }
      // The Union ID and the roster name are kept with the login, so someone leaving is found by name (handover.py logins).
      P.people[slug] = { open_id: person.open_id, login_open_id: st0.open_id, paired_at: iso(), union_id: person.union_id || null, name: person.name || '' };
      savePeople();
      const after = pairingNow.get(slug)?.after || [];
      pairingNow.delete(slug);
      log('pair.done', { person: slug, waiting: waiting.length, presses: after.length });
      await G.tellPrivate(person.open_id, waiting.length ? T.authDone : (after.length ? T.authDonePress : T.authDoneAsk));
      for (const j of waiting) { delete j.waiting; if (!Q.jobs.some((x) => x.id === j.id)) Q.jobs.unshift(j); }
      saveQ();
      for (const fn of after) inflight.track(() => Promise.resolve().then(fn).catch((err) => log('press.resume-error', { error: err.name })));
      drain();
    });
  }

  // [messages]
  async function onMessage(ev, { catchUp = false } = {}) {
    if (!V?.ok) return;
    const k = classify(ev, { chat: V.chat, botOpenId, botMessages });
    // The app holds im:message.group_msg, so Lark delivers every message in the group. One that does
    // not @ the bot and is not a reply to it (or comes from another app) is dropped here, before the
    // roster, the ledger and the rate limit: nothing of it is read further or kept, and it is counted,
    // never logged one by one (a busy group would fill gate-bot.log). The count is in status.json and in
    // one hourly log line.
    if (k.act === 'drop' && (k.why === 'mention' || k.why === 'sender')) {
      const kind = ignoredKind(ev, k.why);
      ignored.hour += 1; ignored.total += 1; ignored.by[kind] += 1; ignored.hourBy[kind] += 1;
      st.ignored = ignored.total; st.ignored_by = { ...ignored.by };
      return;
    }
    const ids = senderIds(ev);
    if (k.act === 'drop') { log('msg.dropped', { why: k.why }); return; }
    // Every private message gets one log line (who by slug, whether told; never its
    // text), and the "go to the group" line goes at most once an hour per person (it was once in 24 hours, so a
    // second ask the same day met silence and left no trace).
    if (k.act === 'private') {
      if (!ledger.firstSight(ev.message_id, { state: 'private' })) { log('msg.duplicate', {}); return; }
      const told = limits.once(`private:${ids.openId}`, D.PRIVATE_LINE_MS);
      log('private.limited', { person: ids.openId ? slugOf(ids.openId) : 'unknown', told });
      if (told) await G.tellPrivate(ids.openId, T.privateRefused(groupName));
      return;
    }
    if (!ledger.firstSight(ev.message_id, { state: 'seen', catchUp })) { log('msg.duplicate', {}); return; }
    const t = Number(ev.create_time) || now();
    if (t > (ledger.raw.seen.lastAt || 0)) { ledger.raw.seen.lastAt = t; ledger.save(); }
    st.last_message = iso();
    const person = V.person(ids);
    if (!person) {
      ledger.mark(ev.message_id, { state: 'refused', why: 'roster' }); ledger.save();
      if (limits.once(`roster:${ids.openId}:${localDay()}`, 24 * 3600_000)) await G.replyGroup({ id: ev.message_id }, T.notOnRoster);
      log('msg.refused', { why: 'roster' });
      return;
    }
    if (!limits.take(ids.openId)) {
      ledger.mark(ev.message_id, { state: 'refused', why: 'limit' }); ledger.save();
      if (limits.once(`limit:${ids.openId}`, 3600_000)) await G.replyGroup({ id: ev.message_id }, T.overLimit);
      log('msg.refused', { why: 'limit' });
      return;
    }
    const msg = normalise(ev, { chat_id: V.chat });
    const { text, onlyMention } = typedText(msg, ev.mentions ?? ev.message?.mentions);
    Q.jobs.push({ id: ev.message_id, chat: V.chat, text, onlyMention, person: { ...person, open_id: ids.openId }, ids, parent: msg.parent_id, at: t, attempts: 0 });
    ledger.mark(ev.message_id, { state: 'queued' }); ledger.save(); saveQ();
    log('msg.queued', { message: ev.message_id });
    drain();
  }

  const received = new Set();
  async function sayReceived(job) {
    if (received.has(job.id) || ledger.get(job.id)?.received) return;
    received.add(job.id);
    ledger.mark(job.id, { received: true }); ledger.save();
    await G.replyGroup(job, T.received);
  }

  async function runJob(job) {
    V = await company.refresh();
    if (!V.ok) return { park: V.problem };
    const person = V.person(job.ids || { openId: job.person.open_id });
    if (!person) return { done: 'roster' };
    job.person = { ...person, open_id: job.person.open_id };
    // A menu button's job that waited for the presser's login runs its own line, never the routing run.
    if (job.fromMenu) {
      const g = V.grants.find((x) => x.line === job.menuLine && V.lineOn(x));
      if (!g) return { done: 'off' };
      const res = await ITEMS[g.verb].start(G, job, g);
      if (res?.waiting) return { waiting: true };
      if (res?.retry) return { retry: true, said: res.said || null, item: g.verb };
      return { done: g.verb };
    }
    if (job.onlyMention) {
      const m = menuFor(V, job.person);
      const c = store.add({ item: 'menu', kind: 'menu', to: [], payload: { entries: menuButtons(V, job.person) } });
      await G.replyCard(job, c, withMenuButtons(menuCard(T, m.menu, { waits: waitsLine(T, V, LANG), mirrors: m.mirrors }), c));
      return { done: 'menu' };
    }
    const r = await routeJob(G, job);
    if (r.model) return { model: r.model };
    if (r.none) {
      const m = menuFor(V, job.person);
      const c = store.add({ item: 'menu', kind: 'menu', to: [], payload: { entries: menuButtons(V, job.person) } });
      await G.replyCard(job, c, withMenuButtons(menuCard(T, m.menu, { lead: T.noneMatched, waits: waitsLine(T, V, LANG), mirrors: m.mirrors }), c));
      return { done: 'none' };
    }
    const item = ITEMS[r.entry.verb];
    const res = await item.start(G, job, r.entry.grant);
    if (res?.model) return { model: res.model };
    if (res?.waiting) return { waiting: true };
    if (res?.retry) return { retry: true, said: res.said || null, item: res.item || r.entry.verb };
    return { done: r.entry.verb };
  }

  // The menu's buttons: the items that need no words (reads: the latest ten; shows), so the menu works
  // while Claude is down. Any Active roster member may press; the rows go to the presser.
  // A line the speaker may not use (a Mirror not ticked, for a Staff speaker) is not
  // offered to them; a Mirror line says every row; the buttons' numbered lines are in the bot's language,
  // never the registry grammar.
  const mayUse = (V0, person, table) => { const e = V0.table(table); return !e || !person || V0.mirrorRead(e, person); };
  const isMirror = (V0, table) => V0.table(table)?.role === 'Mirror';
  function menuFor(V0, person) {
    const menu = { ...V0.menu, reads: (V0.menu.reads || []).filter((t) => mayUse(V0, person, t)), shows: (V0.menu.shows || []).filter((x) => mayUse(V0, person, x.table)) };
    return { menu, mirrors: new Set(menu.reads.filter((t) => isMirror(V0, t))) };
  }
  function menuButtons(V0, person = null) {
    return entries(V0).filter((e) => (e.verb === 'reads' || e.verb === 'shows') && mayUse(V0, person, e.grant.table)).slice(0, 4)
      .map((e, i) => ({ n: i + 1, verb: e.verb, line: e.grant.line, words: e.verb === 'reads' ? readsLine(T, e.grant.table, isMirror(V0, e.grant.table)) : `${T.menuItem.shows}: ${e.grant.table} (${e.grant.view})` }));
  }
  function withMenuButtons(card, c) {
    return { ...card, buttons: c.payload.entries.map((e) => ({ text: `${T.menuButton[e.verb] || T.menuButton.reads} ${e.n}`, value: { c: c.id, a: 'menu', n: e.n } })),
      markdown: `${card.markdown}${c.payload.entries.length ? `\n${c.payload.entries.map((e) => `${e.n}. ${e.words || e.line}`).join('\n')}` : ''}` };
  }

  async function drain() {
    if (busy) return;
    busy = true;
    try {
      for (;;) {
        if (paused) break;
        // While Claude is down (or the breaker is open) a bare @mention still gets its menu: it goes first.
        const down = Boolean(claudeDown || limits.open());
        const noModel = (j) => j.onlyMention || j.fromMenu;   // a menu, or a menu button's job: no model run
        const job = Q.jobs.find((j) => !j.waiting && (!down || noModel(j))) || Q.jobs.find((j) => !j.waiting);
        if (!job) break;
        if (!noModel(job)) {
          if (down) { for (const j of Q.jobs.filter((x) => !x.waiting && !noModel(x))) await sayReceived(j); break; }
          if (!(await logins.claude())) { claudeDown = now(); log('claude.down', {}); continue; }
        }
        let res;
        try { res = await runJob(job); } catch (err) { log('job.error', { error: err.name, message: String(err.message).slice(0, 60) }); res = { retry: true }; }
        if (res.park) { busy = false; return park(res.park.exit || EXIT.CONFIG, res.park.why, res.park.next); }
        if (res.waiting) { job.waiting = true; ledger.mark(job.id, { state: 'waiting' }); ledger.save(); saveQ(); continue; }
        if (res.model) {
          const m = res.model;
          if (m.why === 'route' || m.why === 'cage') {
            paused = { why: m.why };
            log(m.why === 'cage' ? 'run.cage-breach-paused' : 'run.route-breach-paused', {});
            status('paused', { exit_code: EXIT.BREACH, reason: m.why === 'cage' ? 'a model run loaded a tool it must not have; its result was thrown away' : 'a model run came up on the other Claude route', next: 'run gate_bot.py check at the computer' });
            break;
          }
          if (m.why === 'login') { claudeDown = now(); continue; }
          limits.fail();
          job.attempts = (job.attempts || 0) + 1;
          if (job.attempts >= D.MAX_ATTEMPTS) { Q.jobs = Q.jobs.filter((x) => x !== job); ledger.mark(job.id, { state: 'failed', why: m.why }); ledger.save(); saveQ(); await G.replyGroup(job, T.failed(m.why)); }
          else { Q.jobs = [...Q.jobs.filter((x) => x !== job), job]; saveQ(); }
          continue;
        }
        if (res.retry) {
          job.attempts = (job.attempts || 0) + 1;
          if (res.said) job.lastSaid = String(res.said).slice(0, 200);
          // The last try says so, plainly, with Lark's words; never dropped without a word.
          if (job.attempts >= D.MAX_ATTEMPTS) {
            Q.jobs = Q.jobs.filter((x) => x !== job); ledger.mark(job.id, { state: 'failed', why: 'retry' }); ledger.save(); saveQ();
            log('job.gave-up', { item: res.item || null, attempts: job.attempts });
            await G.replyGroup(job, T.gaveUp(T.act[res.item] || T.act.default, job.lastSaid || null));
          }
          else { Q.jobs = [...Q.jobs.filter((x) => x !== job), job]; saveQ(); }
          break;
        }
        limits.ok();
        Q.jobs = Q.jobs.filter((x) => x !== job);
        ledger.mark(job.id, { state: 'done', item: res.done }); ledger.save(); saveQ();
        log('job.done', { item: res.done });
      }
    } finally { busy = false; }
  }

  // [presses]
  async function onPress(ev) {
    const value = parseActionValue(ev.action_value ?? ev.value ?? ev.action?.value);
    const c = value?.c ? store.get(value.c) : null;
    if (!c) { log('card.unknown', {}); return { status: 'unknown' }; }
    V = await company.refresh({ force: true });
    if (!V.ok) { log('card.press-refused', { why: 'registry' }); return { status: 'registry' }; }
    const presser = V.byOpen(ev.operator_id);
    const anyone = c.item === 'answers' || c.item === 'menu';
    const target = c.item === 'approval' ? approvals.targetOf(G, c) : c;
    const allowed = (op) => Boolean(presser) && (anyone || (c.to || []).includes(op) || (target?.to || []).includes(op));
    const adm = admitPress(ev, { isOperator: allowed, chatOk: !anyone && c.chatId ? (x) => x === c.chatId : null, taps: store.taps, save: store.save, log });
    if (adm.status) return adm;
    const evx = { ...ev, value, form_value: typeof ev.form_value === 'string' ? parseActionValue(ev.form_value) : ev.form_value };
    if (value.fp && c.fp && value.fp !== c.fp) { log('card.press-refused', { why: 'fingerprint', card: c.id }); await G.tellPrivate(presser.open_id, T.staleCard); return { status: 'stale' }; }
    const presserP = { ...presser, open_id: ev.operator_id };
    if (c.item === 'answers') {
      if (value.a === 'suggest' && V.menu.suggests) await suggests.fromAnswer(G, c, presserP);
      if (value.a === 'report' && V.menu.reports) await reports.fromButton(G, c, presserP);
      return { status: 'ok' };
    }
    if (c.item === 'menu') {
      const e = (c.payload.entries || []).find((x) => x.n === Number(value.n));
      const g = e && V.grants.find((x) => x.line === e.line && V.lineOn(x));
      if (!g) return { status: 'off' };
      const job = { id: `menu-${ev.event_id || now()}`, chat: V.chat, text: '', onlyMention: false, person: presserP, ids: { openId: ev.operator_id }, parent: null, at: now(), attempts: 0, fromMenu: true, menuLine: g.line, replyTo: c.messageId || null };
      const res = await ITEMS[g.verb].start(G, job, g);
      if (res?.retry) await G.replyGroup(job, T.gaveUp(T.act[g.verb] || T.act.default, res.said || null));
      return { status: 'ok' };
    }
    if (value.a === 'undo') {
      if (c.state !== 'done') { await G.tellPrivate(presserP.open_id, T.staleCard); return { status: 'stale' }; }
      c.state = 'undoing'; store.save();
      await undo.press(G, c, presserP);
      // The withdraw (撤回) is a decision line too: who pressed, the Ref, the table and the record. Ids only.
      if (c.state === 'undone') {
        const w = ledger.raw.writes.find((x) => x.card === c.id && x.level === 1);
        log('decision.undo', { card: c.id, by: presserP.open_id, ref: w?.ref ?? null, table: w?.table_id ?? null, record: w?.record ?? null, kind: w?.kind ?? null });
      }
      if (c.state === 'undoing') { c.state = 'done'; store.save(); }
      return { status: 'ok' };
    }
    if (!target || target.state !== 'pending') { await G.tellPrivate(presserP.open_id, T.staleCard); return { status: 'stale' }; }
    if (target.expiresAt && now() > target.expiresAt) {
      // An approval past 7 days closes its Requests row Expired first (approvals.tick does both).
      if (target.item === 'approval') { await approvals.tick(G); return { status: 'expired' }; }
      target.state = 'expired'; store.save(); await G.paint(target, doneCard(target.payload?.table || cfg.name, T.expired, { template: 'grey' })); return { status: 'expired' };
    }
    claim(target, store.save);
    try {
      if (c.item === 'approval') await approvals.press(G, target, value.a, evx, presserP);
      else await ITEMS[c.item].press(G, target, value.a, evx, presserP);
    } catch (err) { log('card.press-error', { card: target.id, error: err.name, message: String(err.message).slice(0, 60) }); }
    if (target.state === 'claimed') { target.state = 'pending'; store.save(); }
    st.last_write = iso();
    return { status: 'ok' };
  }

  // [ticks]
  let lastSelf = now();
  let lastTouch = now();
  let lastMembers = 0;
  let ignoredLoggedAt = now();
  async function tick() {
    if (now() - ignoredLoggedAt >= D.IGNORED_LOG_MS) {
      ignoredLoggedAt = now();
      if (ignored.hour) {
        log('msg.ignored', { count: ignored.hour, ...ignored.hourBy, total: ignored.total });
        ignored.hour = 0; ignored.hourBy = { not_for_bot: 0, own: 0, other: 0 };
      }
      st.ignored = ignored.total; st.ignored_by = { ...ignored.by }; status(st.state);
    }
    if (now() - statusAt >= D.STATUS_MS) status(st.state);
    heart.beat({ queued: Q.jobs.length, waiting: Q.jobs.filter((j) => j.waiting).length, cards: store.all().filter((c) => c.state === 'pending').length, paused: Boolean(paused) });
    if (paused) return;
    const t = now();
    // The speaker's own cards expire after 24 hours; approval cards are approvals.tick's.
    for (const c of store.all()) {
      if (c.state === 'pending' && c.item !== 'approval' && c.item !== 'answers' && c.item !== 'menu' && c.expiresAt && t > c.expiresAt) {
        c.state = 'expired'; store.save();
        await G.paint(c, doneCard(c.payload?.table || cfg.name, T.expired, { template: 'grey' }));
      }
    }
    try { await approvals.tick(G); } catch (err) { log('approvals.tick-error', { error: err.name }); }
    if ((claudeDown || limits.open()) && t - (claudeDown || 0) >= D.CLAUDE_RETRY_MS) {
      if (await logins.claude({ force: true })) { claudeDown = null; limits.ok(); log('claude.back', {}); drain(); }
      else claudeDown = t;
    }
    if (t - lastSelf >= D.SELFCHECK_MS) {
      lastSelf = t;
      V = await company.refresh({ force: true });
      if (!V.ok) return park(V.problem.exit || EXIT.CONFIG, V.problem.why, V.problem.next);
      const p = await larkProblems({ call: lark.call, cfg, chat: V.chat, log, shipped: scopes.app, schema, onChat });
      if (p) return park(p.exit, p.why, p.next);
      for (const slug of Object.keys(P.people)) {
        if (P.people[slug].dead || !pairing.has(slug)) continue;
        try {
          const s = await pairing.status(slug);
          const prob = pairing.problem(s, null);
          if (prob || s.open_id !== P.people[slug].login_open_id) { G.people.dead(slug); log('login.refused', { person: slug, code: prob?.code || 'other-person' }); }
        } catch (err) { log('login.status-failed', { person: slug }); }
      }
    }
    if (t - lastTouch >= D.TOUCH_MS) {
      lastTouch = t;
      for (const slug of Object.keys(P.people)) if (!P.people[slug].dead && !(await pairing.touch(slug))) G.people.dead(slug);
    }
    if (t - lastMembers >= D.MEMBERS_MS) { lastMembers = t; await checkMembers(); }
    drain();
  }

  // Every day, the group's members against the Staff Roster, filed as System problem Requests.
  async function checkMembers() {
    let items = [];
    try {
      for (let pageToken = '', i = 0; i < 20; i++) {
        const answer = await lark.call(apiArgs('GET', `/open-apis/im/v1/chats/${encodeURIComponent(V.chat)}/members`, { params: { member_id_type: 'open_id', page_size: 100, ...(pageToken ? { page_token: pageToken } : {}) } }));
        items.push(...listOf(answer, 'items'));
        const d = replyData(answer);
        if (!d?.has_more || !d?.page_token) break;
        pageToken = d.page_token;
      }
    } catch (err) { log('members.failed', { code: err.larkCode ?? err.code ?? null }); return; }
    const mgmt = V.folders.some((f) => /management/i.test(f.audience));
    const sa = V.superAdmin();
    for (const m of items) {
      const p = V.byOpen(m.member_id);
      const name = String(m.name || m.member_id || '').slice(0, 60);
      try {
        if (!p) await requests.raise({ kind: 'System problem', request: `${cfg.name}: a member of its group is not Active on the Staff Roster (${name})`, ref: `member:${V.chat}:${m.member_id}`, assignedTo: sa?.open_id || null });
        else if (mgmt && p.role === 'Staff') await requests.raise({ kind: 'System problem', request: `${cfg.name}: a Staff member is in a group whose bot reads a Management only folder (${name})`, ref: `mgmt:${V.chat}:${m.member_id}`, assignedTo: sa?.open_id || null });
      } catch (err) { log('members.raise-failed', { kind: err.kind || 'other' }); }
    }
    log('members.checked', { members: items.length });
  }

  // [catch-up] Reading a group's past messages as the bot needs im:message.group_msg (lark-cli 1.0.97's
  // lark-im enrichment reference: "bot identity needs im:message.group_msg"). It is on the Gate list,
  // so catch-up runs whenever the shipped list holds it; an app whose live list lacks it is refused by
  // Lark, and the refusal (Lark's code and words) is what status.json and `gate_bot.py check` show.
  const catchUpOn = (scopes.app || []).includes('im:message.group_msg');
  st.catchup = catchUpOn ? { state: 'on' } : { state: 'off', why: scopes.catch_up_off || 'off' };

  // [start]
  store.recover('the bot restarted while this press was being handled; nothing was written for it; press again');
  st.menu = V.grants.map((g) => (V.lineOn(g) ? g.line : `${g.line} (${V.waiting.has(g.line) ? 'waits for Pro' : 'off'})`));
  st.plan = V.plan;
  st.waiting = [...V.waiting.keys()];
  status('running');
  log('daemon.start', { lines: V.grants.length, off: V.off.size, bad: V.bad.length, folders: V.folders.length, plan: V.plan, waits_for_pro: V.waiting.size });
  // Said once at start, in one line, when the plan makes record lines wait.
  if (V.free && V.waiting.size) log('plan.free', { plan: V.plan, ignored_lines: V.waiting.size });
  for (const [line, why] of V.off) if (!V.waiting.has(line)) log('line.off', { line, why: why.slice(0, 70) });
  streams.push(lark.consume('im.message.receive_v1', (ev) => { onMessage(ev).catch((err) => log('msg.handler-error', { error: err.name })); }, {
    onReady: () => { catchUp().catch((err) => log('catchup.error', { error: err.name })); },
    onFatal: (e) => park(EXIT.LARK, `the message stream stopped (${e.code})`, 'check the app\'s event subscription, then run gate_bot.py check'),
  }));
  streams.push(lark.consume('card.action.trigger', (ev) => { inflight.track(() => onPress(ev).catch((err) => { log('card.handler-error', { error: err.name }); return { status: 'error' }; })); }, {
    onFatal: (e) => park(EXIT.LARK, `the card stream stopped (${e.code})`, 'check the app\'s event subscription, then run gate_bot.py check'),
  }));

  async function catchUp() {
    if (!V?.ok) return;
    if (!catchUpOn) { log('catchup.off', { why: 'im:message.group_msg is not on the app list' }); return; }
    const floor = startedAt - D.CATCHUP_BACK_MS;
    const since = Math.max((ledger.raw.seen.lastAt || startedAt) - D.CATCHUP_SLACK_MS, floor);
    let got;
    try { got = await lark.listChat(V.chat, since, { pages: D.CATCHUP_PAGES }); } catch (err) {
      // Lark's own code and words kept, in the log and in status.json, where `check` reads them.
      const r = larkRefusal(err, 'the catch-up read (GET /open-apis/im/v1/messages)', { shipped: scopes.app, schema });
      log('catchup.failed', { code: err.code ?? null, lark_code: err.larkCode ?? null, kind: r.kind, message: String(err.larkMessage || '').slice(0, 78) });
      st.catchup = { state: 'failed', at: iso(), why: r.why, next: r.next };
      status(st.state);
      return;
    }
    // Oldest first, never past 24 hours. Only a message that @ the bot or replies to it is taken
    // (classify, the same rule as live); every other one is counted and nothing of it is kept. One already
    // in the ledger was answered (or refused) before and is skipped: each is answered once.
    const events = got.list.map((m) => {
      const sender = m.sender || {};
      return { message_id: m.message_id, chat_id: m.chat_id || V.chat, chat_type: 'group', sender_id: sender.id || sender.open_id,
        sender_type: sender.sender_type, message_type: m.msg_type || m.message_type, content: m.content ?? m.body?.content,
        mentions: m.mentions, parent_id: m.parent_id, root_id: m.root_id, create_time: m.create_time };
    }).filter((ev) => (Number(ev.create_time) || 0) >= floor).sort((x, y) => Number(x.create_time) - Number(y.create_time));
    let n = 0, seenBefore = 0, skipped = 0;
    for (const ev of events) {
      if (ledger.seen(ev.message_id)) { seenBefore++; continue; }
      if (classify(ev, { chat: V.chat, botOpenId, botMessages }).act !== 'take') { skipped++; continue; }
      await onMessage(ev, { catchUp: true });
      n++;
    }
    log('catchup.done', { read: events.length, new: n, answered_before: seenBefore, not_for_the_bot: skipped, capped: got.capped });
    st.catchup = { state: 'on', at: iso(), read: events.length, new: n, capped: got.capped };
    status(st.state);
  }

  setInterval(() => { tick().catch((err) => log('tick.error', { error: err.name })); }, D.TICK_MS);
  drain();
  // After a stop (Ctrl-C, launchd) nothing of the bot is left running: the event bus is stopped
  // too, not left to its own 30 second linger.
  const stop = async () => { for (const s of streams) { try { s.close(); } catch {} } await inflight.settled(); await lark.stopBus(); log('daemon.stop', {}); status('stopped'); process.exit(EXIT.OK); };
  process.on('SIGTERM', stop);
  process.on('SIGINT', stop);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === realpathSync(process.argv[1])) {
  main().catch((err) => {
    // Never a restart loop under KeepAlive: say it once and stay up until someone looks.
    process.stderr.write(`FAILED: the Gate bot daemon hit an unexpected error (${err.name}).\nNext: read the log, then run gate_bot.py check.\n`);
    setInterval(() => {}, 1 << 30);
  });
}
