#!/usr/bin/env node
// The Watcher daemon: one per computer, for every Watcher on it.
//
//   node watcher.mjs --home <watcher home>
//
// It reads (WhatsApp Desktop's database for the ticked groups, the bot's private chats with paired
// people, the Intake Tables), drafts records with a model that has no tools at all, puts them on
// one live batch card per person, and writes a row only when that person presses, under that
// person's own Lark login, then reads it back. It never writes WhatsApp, the vault or the
// registry, and never changes or deletes a Data Hub row.
//
// Started by launchd (KeepAlive). Like the Remote Port it never exits on a config problem: it parks,
// writes status.json, says so once when it can, and re-checks.

import { readFileSync, existsSync, readdirSync, statSync, rmSync, writeFileSync, realpathSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readJson, writeJsonAtomic, now, iso, localDay, makeLog, ensurePrivateDir, cleanEnv, sleep } from '#shared/util.mjs';
import { takeLock, lockHeld } from '#shared/lock.mjs';
import { createLark } from '#shared/lark.mjs';
import { createLogins } from '#shared/logins.mjs';
import { createLedger, createContext } from './ledger.mjs';
import { createHeartbeat } from '#shared/heartbeat.mjs';
import { readLadder, buildPrompt, runModel, parseAnswer, markRows, compareReads, checkValue, keyOf, DRAFT_LIMITS } from './draft.mjs';
import { createBatchCards } from './batch-cards.mjs';
import { createWriter, personEnv, profileOf, FIVE_SCOPES, extraScopes, cellText, loginIdOf } from './writer.mjs';
import { WA_CONTAINER, openWa, missingColumns, topPk, readNew, readAgain, textHash, toMaterial, skipWhy, bell } from './sources/whatsapp-desktop.mjs';
import { senderOf, toMaterialFromLark } from './sources/lark-chat.mjs';
import { readIntake, newIntakeRows, stampIntake } from './sources/intake-table.mjs';
import { normalise } from '#shared/material.mjs';
import { readRoute, routeProblems, sourceLabel } from '#shared/claude-route.mjs';
import { homedir } from 'node:os';

const HERE = dirname(fileURLToPath(import.meta.url));

export const DAEMON_LIMITS = {
  TICK_MS: 30_000,
  BURST_TICK_MS: 5_000,
  SETTLE_MS: DRAFT_LIMITS.SETTLE_MS,
  BURST_MAX_MS: DRAFT_LIMITS.BURST_MAX_MS,
  WA_POLL_MS: 60_000,
  WA_STALE_HOURS: 12,
  INTAKE_EACH_MS: 15 * 60_000,
  EDIT_CHECK_MS: 10 * 60_000,
  EDIT_WINDOW_MS: 3 * 24 * 3600_000,
  CLAUDE_RETRY_MS: 10 * 60_000,
  AUTHORISE_GAP_MS: 30 * 60_000,
  MEDIA_KEEP_MS: 90 * 24 * 3600_000,
  STREAM_DELAY_MS: 3000,
  PARK_RECHECK_MS: 60 * 60_000,
  PREFLIGHT_TIMEOUT_MS: 120_000,
  PROBE_GAP_MS: 60_000,
  DAILY_LINE_AT: '18:00',
};

export const EXIT = { OK: 0, CONFIG: 2, LARK: 3, SCHEMA: 4, LOGIN: 7, BUSY: 8, BREACH: 9 };

export function watcherPaths(home) {
  return {
    home,
    config: join(home, 'config.json'),
    state: join(home, 'state'),
    status: join(home, 'state', 'status.json'),
    heartbeat: join(home, 'state', 'heartbeat.json'),
    lock: join(home, 'state', 'daemon.lock'),
    token: join(home, 'state', 'token.json'),
    runs: join(home, 'runs'),
    media: join(home, 'media'),
    logins: join(home, 'logins'),
    settings: join(home, 'claude-settings.json'),
    larkConfig: null,
  };
}

// The latest batch time at or before t (today's, or yesterday's last), as epoch ms.
export function lastSlot(times, t = now()) {
  const d = new Date(t);
  let best = null;
  for (const back of [0, 1]) {
    for (const hm of times || []) {
      const m = /^(\d{1,2}):(\d{2})$/.exec(String(hm).trim());
      if (!m) continue;
      const s = new Date(d.getFullYear(), d.getMonth(), d.getDate() - back, Number(m[1]), Number(m[2])).getTime();
      if (s <= t && (best === null || s > best)) best = s;
    }
    if (best !== null) return best;
  }
  return best;
}

// A row's Source Ref: the messages it was read from and its table, and its place among the rows
// that one draft made of the same messages for the same table.
export function refOf(row, n = 0) {
  return `${[...row.from].sort().join('+')}#${row.table_id}${n ? `#${n + 1}` : ''}`;
}

const hhmm = (ms) => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const day = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

// Source Note (registry-schema watcher_source_stamp): what it was read from, a short quote, which
// fields came off an image, which the presser changed. Nothing the row does not show.
export function noteOf(row, lang = 'zh') {
  const when = row.sentAt ? `${day(row.sentAt)} ${hhmm(row.sentAt)}` : '';
  const kind = row.source === 'intake' ? 'form' : (row.fromImage ? 'photo or scan' : 'message');
  const img = row.unsure.filter((u) => u.rule === 'image' && u.field).map((u) => u.field);
  const parts = [`${row.channel} · ${row.sender || ''} · ${when} · ${kind}`];
  if (row.quote) parts.push(`"${row.quote.slice(0, 300)}"`);
  if (img.length) parts.push(`${lang === 'en' ? 'read from an image' : '看图读的'}: ${[...new Set(img)].join(', ')}`);
  if (row.changed) parts.push(`${lang === 'en' ? 'changed by' : '改过'} ${row.changed.name}: ${row.changed.fields.join(', ')}`);
  return parts.join('\n');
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


const W = {
  zh: {
    parked: (r, n) => `Watcher 停下来了: ${r}\n下一步: ${n}`,
    empty: (ch, since, n) => `${ch}: 自 ${since} 起没有要记的 (读了 ${n} 则)`,
    emptyDay: (ch, n) => `${ch}: 今天没有要记的 (读了 ${n} 则)`,
    overdue: (ch, h) => `${ch}: 有一张卡等了 ${h} 小时还没按。`,
    backup: (ch, who) => `${ch}: ${who} 那张卡还没按, 也转给你了。谁先按算谁的, 用按的人的身份写。`,
    expired: (ch, n, d) => `${ch}: ${n} 笔从 ${d} 起没人按, 已过期, 没进任何系统。`,
    askOverdue: (ch, h) => `${ch}: 有一笔碰钱的等你批了 ${h} 小时。`,
    askBackup: (ch, who) => `${ch}: 有一笔碰钱的等 ${who} 批, 还没批, 也转给你了。谁先按算谁的, 用按的人的身份写。`,
    askExpired: (ch, d) => `${ch}: 你 ${d} 按的那笔碰钱的, 7 天没人批, 过期了, 没写。`,
    waStale: (machine, since) => `${machine} 上的 WhatsApp 自 ${since} 起什么都没收到; 请打开它 (Mac 要醒着、WhatsApp 要开着)。`,
    waDown: (machine, why) => `${machine} 上读不到 WhatsApp: ${why}`,
    deleted: (ch) => `${ch}: 有一则讯息被删了, 它的草稿已拿掉。`,
    authTitle: 'Watcher 要你重新登入 Lark (只开 Base)',
    authBody: (scopes) => `你的 Lark 登入过期了, 卡上的东西都还没写。按下面的按钮, 在 Lark 里按同意 (只开这五项: ${scopes}), 再回卡上按一次。`,
    authButton: '登入 Lark',
    authDone: '好了, 回卡上再按一次。',
    authNoId: (name) => `${name} 刚登入了, 但 lark-cli 没说这个登入是谁 (没有 open_id), 所以不认它, 什么也不写。请在这台电脑跑 watcher.py check, 它会说下一步。`,
    authOther: (name) => `给 ${name} 的 Base 登入, 回来的是另一个人的帐号, 所以不认它, 什么也不写。请 ${name} 本人在自己的手机扫码; 或在这台电脑跑 watcher.py check。`,
    authExtra: (extra) => `这个登入多开了 ${extra}, Watcher 不用它。开发者后台 app 的用户权限若已只有五项, 多出来的是 Lark 替这个人记住的旧授权: 请本人到 Lark 帐号安全中心的「应用授权管理」撤销 (网页版 accounts-<region>.larksuite.com/accounts/security/page/apply_authorization/, Lark app 里的设置没有这一页), 再重新配对。`,
    watcherOff: (name, why, next) => `${name} 这次没开: ${why}\n下一步: ${next}`,
    breach: '起草的那一轮带了不该有的工具, 已作废; 起草停下来了。下一步: 在电脑上跑 watcher.py check。',
    routeHeld: (why, next) => `起草先停下来, 讯息都留着: ${why}。\n下一步: ${next}; 然后在电脑上跑 watcher.py check, 通过了才接着起草。`,
    routeBreach: (got, want) => `ROUTE BREACH: 起草的那一轮 Claude 用的是 ${sourceLabel(got, 'zh')}, 但这台电脑的 API key 开关要的是 ${sourceLabel(want, 'zh')}。它在被问任何事之前就停了, 没有计费; 起草停下来了, 讯息都留着。下一步: 在电脑上跑 claude_route.py status, 再跑 watcher.py check。`,
    claudeDownNote: (q, machine, route) => (route === 'api-key' ? `${q} 则讯息在等读: ${machine} 上公司的 Claude API key 被拒了 (撤销、换了, 或额度用完)` : `${q} 则讯息在等读: ${machine} 上的 Claude 登入过期了`),
  },
  en: {
    parked: (r, n) => `The Watcher has stopped: ${r}\nNext: ${n}`,
    empty: (ch, since, n) => `${ch}: nothing to record since ${since} (${n} messages read)`,
    emptyDay: (ch, n) => `${ch}: nothing to record today (${n} messages read)`,
    overdue: (ch, h) => `${ch}: a card has waited ${h} hours without a press.`,
    backup: (ch, who) => `${ch}: ${who}'s card is not pressed yet, so it came to you too. The first press counts, written under the presser's own login.`,
    expired: (ch, n, d) => `${ch}: ${n} rows waited since ${d} with no press. They expired and are in no system.`,
    askOverdue: (ch, h) => `${ch}: a money record has waited ${h} hours for your approval.`,
    askBackup: (ch, who) => `${ch}: a money record waits for ${who}'s approval and is not approved yet, so it came to you too. The first press counts, written under the presser's own login.`,
    askExpired: (ch, d) => `${ch}: the money record you pressed on ${d} was not approved in 7 days. It expired and was not written.`,
    waStale: (machine, since) => `WhatsApp on ${machine} has received nothing since ${since}; open it (the Mac awake, WhatsApp open).`,
    waDown: (machine, why) => `WhatsApp cannot be read on ${machine}: ${why}`,
    deleted: (ch) => `${ch}: a message was deleted, so its draft was taken off.`,
    authTitle: 'The Watcher needs you to sign in to Lark again (Base only)',
    authBody: (scopes) => `Your Lark login expired; nothing on the card was written. Press the button, approve in Lark (only these five: ${scopes}), then press the card again.`,
    authButton: 'Sign in to Lark',
    authDone: 'Done. Press the card again.',
    authNoId: (name) => `${name} signed in, but lark-cli did not say whose login it is (no open_id), so it is not used and nothing is written. Run watcher.py check at the computer: it says what next.`,
    authOther: (name) => `The Base login made for ${name} came back as someone else's account, so it is not used and nothing is written. ${name} scans the code on their own phone; or run watcher.py check at the computer.`,
    authExtra: (extra) => `This login also holds ${extra}; the Watcher does not use it. If the app's user permissions in the developer console are already only the five, it is an old grant Lark remembers for this person: they revoke it in Lark's Account Security Center, App authorization management (web: accounts-<region>.larksuite.com/accounts/security/page/apply_authorization/; the Lark app's own Settings has no such page), then pair again.`,
    watcherOff: (name, why, next) => `${name} did not start: ${why}\nNext: ${next}`,
    breach: 'A drafting run came up with tools it must not have; it was thrown away and drafting has stopped. Next: run watcher.py check at the computer.',
    routeHeld: (why, next) => `Drafting has stopped and every message waits: ${why}.\nNext: ${next}; then run watcher.py check at the computer, and drafting picks up once it passes.`,
    routeBreach: (got, want) => `ROUTE BREACH: a drafting run came up on ${sourceLabel(got)}, but this computer's API key switch says ${sourceLabel(want)}. It was stopped before it was asked anything and billed nothing; drafting has stopped and every message waits. Next: run claude_route.py status at the computer, then watcher.py check.`,
    claudeDownNote: (q, machine, route) => (route === 'api-key' ? `${q} messages are waiting to be read: the company's Claude API key on ${machine} was refused (revoked, replaced, or out of credit)` : `${q} messages are waiting to be read: the Claude login on ${machine} expired`),
  },
};

async function main() {
  const home = arg('--home');
  if (!home) { process.stderr.write('FAILED: no --home given.\nNext: run it the way prepare-schedule wrote the plist.\n'); process.exit(EXIT.CONFIG); }
  const paths = watcherPaths(home);
  ensurePrivateDir(paths.state);
  const cfg = readJson(paths.config, null);
  const log = makeLog(cfg?.log_file || join(home, 'watcher.log'));
  const D = { ...DAEMON_LIMITS, ...(cfg?.timing || {}) };
  const lang = cfg?.lang === 'en' ? 'en' : 'zh';
  const w_ = W[lang];
  const startedAt = now();

  const st = { state: 'starting', last_read: null, last_draft: null, last_card: null, last_write: null, routes: {}, watchers: {} };
  // Every status write while paused carries why (the ticker rewrites status.json every tick).
  const PAUSED = { exit_code: EXIT.BREACH, reason: 'a drafting run loaded tools it must not have', next: 'run watcher.py check at the computer' };
  const status = (state, extra = {}) => { st.state = state; writeJsonAtomic(paths.status, { ...st, ...extra, state, since: iso(), pid: process.pid }); };

  let lark = null;
  const ownerChat = () => cfg?.people?.[cfg.owner]?.chat_id || null;
  const park = async (code, reason, next) => {
    log('daemon.parked', { code, reason });
    status('parked', { exit_code: code, reason, next });
    process.stderr.write(`FAILED: ${reason}\nNext: ${next}\n`);
    if (lark && ownerChat()) {
      try { await lark.send(w_.parked(reason, next), { to: { chat_id: ownerChat() }, idempotencyKey: `park:${code}:${localDay()}` }); } catch {}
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

  const need = ['app_id', 'keychain_service', 'keychain_account', 'lark_bin', 'claude_bin', 'path', 'machine', 'lark_config_dir', 'data_hub', 'registry', 'owner'];
  const missing = cfg ? need.filter((k) => !cfg[k]) : need;
  if (missing.length) return park(EXIT.CONFIG, `config.json is missing ${missing.join(', ')}`, 'run `watcher.py configure` again at the computer');
  if (!cfg.people?.[cfg.owner]?.chat_id) return park(EXIT.CONFIG, 'the owner is not paired with the Watcher bot yet', 'run `watcher.py pair --person <owner> --owner` at the computer');
  if (!Array.isArray(cfg.watchers) || !cfg.watchers.length) return park(EXIT.CONFIG, 'no Watcher is configured on this computer', 'run `watcher.py add-watcher` at the computer');

  // One daemon per computer: a stale lock is taken over; a live one stops this start, non-zero,
  // and launchd's KeepAlive tries again. status.json is left to the daemon that holds the home.
  const lock = takeLock(paths.lock, { script: 'watcher.mjs', home, log });
  if (!lock.ok) return lockHeld(log, EXIT.BUSY, `another Watcher daemon is running (pid ${lock.pid})`);

  const secret = await readSecret(cfg);
  if (!secret) return park(EXIT.CONFIG, `the Keychain item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read`, `the owner types it again in Terminal: security add-generic-password -U -s ${cfg.keychain_service} -a ${cfg.keychain_account} -w`);
  paths.larkConfig = cfg.lark_config_dir;
  ensurePrivateDir(cfg.lark_config_dir);
  lark = createLark({ cfg, paths, secret, log });
  const sockBytes = Buffer.byteLength(join(cfg.lark_config_dir, 'events', cfg.app_id, 'bus.sock'));
  if (sockBytes >= 100) return park(EXIT.CONFIG, `lark-cli's folder ${cfg.lark_config_dir} is too deep for its event socket (${sockBytes} bytes)`, 'run `watcher.py configure` again with a shorter --lark-config-dir');
  if (!existsSync(paths.settings)) return park(EXIT.CONFIG, 'the drafting settings file is missing', 'run `watcher.py prepare-schedule` again');
  cfg._cleanEnv = cleanEnv({ ...cfg, owner_lark_profile: null });
  ensurePrivateDir(paths.runs); ensurePrivateDir(paths.media); ensurePrivateDir(paths.logins);

  // [the registry] at start, hourly, and before every write: watcher.py preflight, which reads the
  // registry the Pipe's way (pipe.py's own code) and prints one JSON object.
  const pyScript = existsSync(join(HERE, 'watcher.py')) ? join(HERE, 'watcher.py') : join(HERE, '..', 'watcher.py');
  const preflightRaw = () => new Promise((resolve) => {
    execFile(cfg.python_bin || '/usr/bin/python3', [pyScript, 'preflight', '--home', home], { env: { ...process.env, ...(cfg.test_env || {}) }, timeout: D.PREFLIGHT_TIMEOUT_MS, maxBuffer: 4 * 1024 * 1024 },
      (err, stdout) => {
        try { resolve(JSON.parse(String(stdout).trim().split('\n').pop())); } catch { resolve({ ok: false, code: EXIT.CONFIG, why: `watcher.py preflight gave no answer (${err?.code ?? 'no output'})`, next: 'run `watcher.py check` at the computer' }); }
      });
  });
  let PF = await preflightRaw();
  let pfAt = now();
  if (!PF.ok) return park(PF.code || EXIT.CONFIG, PF.why, PF.next);
  const people = () => cfg.people || {};
  // People whose login on this computer is someone else's account: nothing is written under it.
  const otherLogin = new Set();
  const slugOfOpen = (openId) => Object.entries(people()).find(([, p]) => p.open_id === openId)?.[0] || null;
  const okWatchers = () => cfg.watchers.filter((w) => PF.watchers?.[w.name]?.ok);
  const told = new Set();
  const tell = async (slug, text, key) => {
    const p = people()[slug];
    if (!p?.chat_id) return false;
    try { await lark.sendAndReadBack(text, { to: { chat_id: p.chat_id }, idempotencyKey: key }); return true; } catch (err) { log('daemon.tell-failed', { code: err.code }); return false; }
  };
  const tellOwner = (text, key) => tell(cfg.owner, text, key);
  async function announceWatchers() {
    for (const w of cfg.watchers) {
      const r = PF.watchers?.[w.name];
      st.watchers[w.name] = r?.ok ? 'ok' : (r?.why || 'not in the registry answer');
      if (!r?.ok && !told.has(`off:${w.name}:${r?.why}`)) {
        told.add(`off:${w.name}:${r?.why}`);
        log('watcher.off', { watcher: w.name });
        await tellOwner(w_.watcherOff(w.name, r?.why || '?', r?.next || 'run watcher.py check'), `off:${w.name}:${localDay()}`);
      }
    }
  }
  await announceWatchers();
  const preflight = async () => {
    if (now() - pfAt > 60_000) { PF = await preflightRaw(); pfAt = now(); }
    return PF;
  };

  const heart = createHeartbeat(paths);
  const ledger = createLedger(paths);
  const context = createContext(paths);
  const writer = createWriter({ cfg, paths, log });
  // The Claude route: read fresh before every drafting job; the probe and the runs follow it.
  const userHome = process.env.HOME || homedir();
  const routeNow = () => readRoute(userHome);
  const logins = createLogins({ cfg, env: cfg._cleanEnv, cwd: paths.state, log, probeGapMs: D.PROBE_GAP_MS, route: routeNow, settingsFile: paths.settings });

  // [tables] the closed columns, as the Confirmer's own login sees them, with what the spec adds.
  const colCache = new Map();
  async function tablesFor(w) {
    const out = [];
    for (const t of w.tables) {
      let cols = null;
      try { cols = await writer.columns(w.confirmer, t.table_id); } catch (err) {
        if (err.kind === 'login') throw err;
        log('tables.columns-failed', { table: t.table_id, kind: err.kind || 'other' });
      }
      const usable = (cols || t.columns || []).filter((c) => !/created_by|updated_by|created_time|modified_time|formula|lookup|auto_number|attachment|button|user|link|group/i.test(String(c.type))
        && !['Source Ref', 'Source Note', 'Owner'].includes(c.name));
      const pf = PF.watchers?.[w.name]?.tables?.[t.table_id] || {};
      const tbl = { table: t.table, table_id: t.table_id, columns: usable, natural_key: t.natural_key || [], classes: t.classes || [], examples: t.examples || [], approval: Boolean(pf.approval), approver: pf.approver || null, backup: pf.backup || null, overdue: pf.overdue_hours || null };
      colCache.set(t.table_id, tbl);
      out.push(tbl);
    }
    return out;
  }

  const cards = createBatchCards({
    cfg, paths, lark, log,
    hooks: {
      preflight: async (watcher) => {
        const pf = await preflight();
        if (!pf.ok) return { ok: false, why: pf.why };
        const r = pf.watchers?.[watcher];
        return r?.ok ? { ok: true } : { ok: false, why: r?.why || 'not in the registry' };
      },
      recheck: async (row) => recheckRow(row),
      approverFor: (row) => {
        if (row.approval) {
          const t = colCache.get(row.table_id);
          return (t?.approver && slugOfOpen(t.approver)) || cfg.owner;
        }
        return row.money ? (cfg.approver || cfg.owner) : null;
      },
      // The table's Backup approver, read as its Approver is; a money row with no table approval (and a
      // Free plan, with no such column) has none: reminded and expired only.
      backupFor: (row) => (row.approval ? slugOfOpen(colCache.get(row.table_id)?.backup) : null),
      overdueFor: (row) => (row.approval && colCache.get(row.table_id)?.overdue)
        || cfg.watchers.find((x) => x.name === row.watcher)?.overdue_hours || 24,
      askExpired: async (row, ask) => {
        for (const id of row.from) ledger.mark(id, { state: 'expired' });
        ledger.save();
        if (row.source === 'intake') await stampIntakeRow(row, 'Expired', null);
        await tell(ask.proposer, w_.askExpired(ask.channel, day(Date.parse(ask.sentAt))), `askexp:${ask.id}`);
      },
      columns: (row) => colCache.get(row.table_id)?.columns || [],
      recheckFields: (row) => recheckFields(row),
      write: async (slug, row) => {
        row.note = noteOf(row, lang);
        // A login that is someone else's counts as no login: the person gets a sign-in card.
        return writer.write(slug, row, otherLogin.has(slug) ? { ...people()[slug], login_open_id: null } : people()[slug]);
      },
      written: async (row, slug) => {
        ledger.addWrite({ ref: row.ref, record: row.record, table: row.table_id, by: slug, row: row.id });
        for (const id of row.from) ledger.mark(id, { state: 'written' });
        ledger.save();
        st.last_write = iso(); status(st.state);
        if (row.source === 'intake') await stampIntakeRow(row, 'Written', slug);
      },
      returned: async (row, slug) => {
        for (const id of row.from) ledger.mark(id, { state: 'returned' });
        ledger.save();
        if (row.source === 'intake') await stampIntakeRow(row, 'Returned', slug);
      },
      expired: async (rows, card) => {
        for (const r of rows) { for (const id of r.from) ledger.mark(id, { state: 'expired' }); if (r.source === 'intake') await stampIntakeRow(r, 'Expired', null); }
        ledger.save();
        const line = w_.expired(card.channel, rows.length, day(Date.parse(card.sentAt)));
        await tell(card.person, line, `exp:${card.id}:c`);
        if (cfg.owner !== card.person) await tellOwner(line, `exp:${card.id}:o`);
      },
      stale: async (row) => { await requeueRow(row); },
      authorise: async (slug) => startAuthorise(slug),
      remind: async (card, slug, kind) => {
        const w = cfg.watchers.find((x) => x.name === card.watcher);
        if (kind === 'overdue') await tell(slug, w_.overdue(card.channel, w?.overdue_hours || 24), `due:${card.id}`);
        if (kind === 'backup') await tell(slug, w_.backup(card.channel, people()[card.person]?.name || card.person), `bak:${card.id}`);
        if (kind === 'ask-overdue') await tell(slug, w_.askOverdue(card.channel, card.hours || 24), `askdue:${card.id}`);
        if (kind === 'ask-backup') await tell(slug, w_.askBackup(card.channel, people()[card.person]?.name || card.person), `askbak:${card.id}`);
      },
    },
  });
  cards.recover();

  // [the program's checks on a row a person changed]
  function recheckFields(row) {
    const t = colCache.get(row.table_id);
    const out = [];
    if (!t) return out;
    for (const [f, v] of Object.entries(row.fields)) {
      const col = t.columns.find((c) => c.name === f);
      const bad = col && checkValue(v, col);
      if (bad) out.push({ field: f, rule: 'check', why: bad });
    }
    for (const k of t.natural_key) if (!(k in row.fields)) out.push({ field: k, rule: 'check', why: 'empty, and it is how this record is told apart' });
    row.key = keyOf(row.fields, t.natural_key);
    row.dup = null;
    if (row.key) {
      const other = cards.rowsOf(row.watcher).find((r) => r.id !== row.id && r.table === row.table && r.key === row.key && ['open', 'written', 'claimed', 'proposed'].includes(r.state));
      if (other) { row.dup = { kind: 'open', row: other.id }; out.push({ field: null, rule: 'duplicate' }); }
    }
    return out;
  }

  // [WhatsApp, route a]
  const HOME = process.env.HOME;
  const waWatchers = () => okWatchers().filter((w) => w.route === 'whatsapp');
  let wa = null; let waWhy = null; let lastBell = null; let lastBellAt = now(); let lastWaPoll = 0; let waStaleTold = false;
  const waPath = cfg.wa_db || join(HOME, WA_CONTAINER, 'ChatStorage.sqlite');
  const waMedia = cfg.wa_media || join(HOME, WA_CONTAINER, 'Message');
  function openRouteA() {
    if (!waWatchers().length) { st.routes.whatsapp = 'not used'; return; }
    try {
      wa = openWa(waPath);
      const miss = missingColumns(wa);
      if (miss.length) { waWhy = `the WhatsApp database changed (missing ${miss.slice(0, 4).join(', ')})`; wa.close(); wa = null; }
      else waWhy = null;
    } catch (err) { wa = null; waWhy = `the database could not be opened (${err.code || err.name}); Full Disk Access for node?`; }
    st.routes.whatsapp = wa ? 'ok' : waWhy;
    if (!wa) log('wa.down', { why: waWhy.slice(0, 70) });
  }
  openRouteA();
  if (!wa && waWatchers().length) await tellOwner(w_.waDown(cfg.machine, waWhy), `wa-down:${localDay()}`);
  const groupMap = () => { const m = new Map(); for (const w of waWatchers()) for (const j of w.groups || []) m.set(j, w); return m; };

  function readRouteA() {
    if (!wa) return;
    const map = groupMap();
    const jids = [...map.keys()];
    if (!jids.length) return;
    const L = ledger.raw;
    if (L.wa.watermark === undefined || L.wa.watermark === null) {
      L.wa.watermark = topPk(wa, jids);
      ledger.save();
      log('wa.start', { watermark: L.wa.watermark });
      return;
    }
    const rows = readNew(wa, { jids, after: L.wa.watermark, limit: 500 });
    if (!rows.length) return;
    // The watermark first, on disk, then the rows: a restart never reads one twice.
    L.wa.watermark = rows.reduce((m, r) => Math.max(m, r.pk), L.wa.watermark);
    L.wa.lastRowAt = iso();
    ledger.save();
    let n = 0;
    for (const r of rows) {
      const w = map.get(r.jid);
      if (!w) continue;
      // Every row left out here gets one line with its WhatsApp type and why (ids and kinds only).
      const why = skipWhy(r);
      if (why) { log('wa.skipped', { type: r.type, why }); continue; }
      const m = toMaterial(r, { channel: w.channel || w.name, mediaRoot: waMedia, me: cfg.me_name || people()[cfg.owner]?.name || 'me' });
      if (ledger.seen(m.id)) { log('wa.skipped', { type: r.type, why: 'seen' }); continue; }
      queueItem(w, m);
      n++;
    }
    st.last_read = iso();
    log('wa.read', { rows: rows.length, new: n });
  }

  // [the bursts] a burst settles after SETTLE_MS of quiet, or BURST_MAX_MS after its first message.
  const bursts = new Map();
  const jobs = [];
  function queueItem(w, m) {
    ledger.mark(m.id, { state: 'queued', channel: w.name, hash: m.hash, key: m.key, source: m.source });
    const days = (ledger.raw.days[w.name] ||= {});
    days.read = (days.read || 0) + 1;
    const b = bursts.get(w.name) || { items: [], first: now(), last: now() };
    if (!b.items.some((x) => x.id === m.id)) b.items.push(m);
    b.last = now();
    bursts.set(w.name, b);
  }
  function settleBursts() {
    for (const [name, b] of bursts) {
      if (now() - b.last >= D.SETTLE_MS || now() - b.first >= D.BURST_MAX_MS) {
        bursts.delete(name);
        jobs.push({ watcher: name, items: b.items });
        log('burst.settled', { watcher: name, items: b.items.length });
      }
    }
    if (jobs.length) drain();
  }

  // [drafting] one run at a time.
  let draining = false;
  let claudeDown = null;
  let paused = readJson(join(paths.state, 'paused.json'), null);
  let heldUntil = 0;
  // check-passed.json is written by watcher.py on the computer's own clock; the pause records which
  // one it saw, and any other one (a check run since) lifts it.
  const checkStamp = () => readJson(join(paths.state, 'check-passed.json'), null)?.at || null;
  async function drain() {
    if (draining) return;
    draining = true;
    try {
      // A job held for a Confirmer's login waits until that login is back (or the retry time passes):
      // never a tight loop, never a sign-in card per tick.
      while (jobs.length && !claudeDown && !paused && !(heldUntil > now())) {
        const job = jobs[0];
        const r = await draftJob(job);
        if (r === 'held') break;
        jobs.shift();
      }
    } finally { draining = false; }
    st.waiting = jobs.reduce((n, j) => n + j.items.length, 0);
  }

  const openKeys = (w) => cards.rowsOf(w.name).filter((r) => ['open', 'claimed', 'proposed'].includes(r.state) && r.key).map((r) => ({ id: r.id, table: r.table, key: r.key }));
  async function existingKeys(w, drafts, tables) {
    const out = new Map();
    for (const d of drafts) {
      const t = tables.find((x) => x.table === d.table);
      if (!t?.natural_key?.length || !t.natural_key.every((k) => k in d.fields)) continue;
      try {
        const ids = await writer.findKey(w.confirmer, t.table_id, t.natural_key.map((k) => [k, String(d.fields[k])]));
        if (ids.length) {
          if (!out.has(t.table)) out.set(t.table, new Map());
          out.get(t.table).set(keyOf(d.fields, t.natural_key), ids[0]);
        }
      } catch (err) { log('draft.key-lookup-failed', { table: t.table_id, kind: err.kind || 'other' }); }
    }
    return out;
  }

  // Drafting stops (every message waits) until watcher.py check passes: a cage or route breach, or a
  // route problem found before the run. The status says which.
  async function pauseDrafting(why, info, words, key) {
    paused = { at: iso(), why, check: checkStamp(), status: info };
    writeJsonAtomic(join(paths.state, 'paused.json'), paused);
    status('paused', info);
    await tellOwner(words, key);
  }

  async function draftJob(job) {
    const w = cfg.watchers.find((x) => x.name === job.watcher);
    if (!w || !PF.watchers?.[w.name]?.ok) return 'done';
    const route = routeNow();
    const problem = await routeProblems({ home: userHome, route, settings: readJson(paths.settings, null), securityBin: cfg.security_bin, env: cfg._cleanEnv });
    if (problem) {
      log('route.problem', { watcher: w.name, code: problem.code, route: route.name });
      await pauseDrafting('route', { exit_code: problem.code === 'no-key' ? EXIT.LOGIN : EXIT.CONFIG, reason: `Claude route: ${problem.why}`, next: problem.next },
        w_.routeHeld(problem.why, problem.next), `route:${problem.code}:${localDay()}`);
      return 'held';
    }
    if (!(await logins.claude())) {
      claudeDown = { since: iso(), route: route.name };
      log('draft.claude-down', { watcher: w.name, items: job.items.length });
      return 'held';
    }
    let tables;
    try { tables = await tablesFor(w); } catch (err) {
      log('draft.confirmer-login-down', { watcher: w.name });
      heldUntil = now() + D.CLAUDE_RETRY_MS;
      startAuthorise(w.confirmer).catch(() => {});
      return 'held';
    }
    const items = await readLadder(job.items);
    const notes = [];
    const t = lang === 'en' ? { voice: 'voice notes', video: 'videos' } : { voice: '语音', video: '影片' };
    const say = (zh, en) => (lang === 'en' ? en : zh);
    const voice = items.filter((m) => m.notRead === 'voice').length;
    const video = items.filter((m) => m.notRead === 'video').length;
    const missing = items.filter((m) => m.notRead === 'missing').length;
    const other = items.filter((m) => ['format', 'too-big'].includes(m.notRead)).length;
    if (voice) notes.push(say(`${voice} 则${t.voice}没读 (第一版不读语音)`, `${voice} ${t.voice} not read (not read in this version)`));
    if (video) notes.push(say(`${video} 则${t.video}没读 (第一版不读影片)`, `${video} ${t.video} not read (not read in this version)`));
    if (missing) notes.push(say(`${missing} 则的照片或档案没下载到, 没读; 请在 WhatsApp 里打开它`, `${missing} photos or files were not downloaded, so not read; open them in WhatsApp`));
    if (other) notes.push(say(`${other} 则附件的格式这一版读不了, 没读`, `${other} attachments are in a format this version cannot read`));
    for (const m of items.filter((x) => x.notRead)) {
      ledger.mark(m.id, { state: 'not-read', why: m.notRead });
      log('draft.not-read', { watcher: w.name, kind: m.kind, ...(m.waType !== undefined ? { type: m.waType } : {}), why: m.notRead });
    }
    const readable = items.filter((m) => !m.notRead);
    const ids = readable.map((m) => m.id);
    let rows = [];
    if (readable.length) {
      const prompt = buildPrompt({ channel: w.channel || w.name, tables, burst: readable, context: context.before(w.name, ids) });
      const r1 = await runModel({ cfg, paths, prompt, model: cfg.model_draft || 'sonnet', env: cfg._cleanEnv, log, route });
      if (!r1.ok && r1.why === 'login') { claudeDown = { since: iso(), route: route.name }; return 'held'; }
      if (!r1.ok && r1.why === 'route') {
        log('draft.route-breach', { watcher: w.name, want: r1.route.want, got: String(r1.route.got) });
        await pauseDrafting('route', { exit_code: EXIT.BREACH, reason: `route breach: Claude came up on ${sourceLabel(r1.route.got)}, the switch says ${sourceLabel(r1.route.want)}`, next: 'run claude_route.py status, then watcher.py check at the computer' },
          w_.routeBreach(r1.route.got, r1.route.want), `route-breach:${localDay()}`);
        return 'held';
      }
      if (!r1.ok && r1.why === 'cage') {
        await pauseDrafting('cage', PAUSED, w_.breach, `breach:${localDay()}`);
        return 'held';
      }
      const parsed = r1.ok ? parseAnswer(r1.answer, { tables, burstIds: ids, cite: prompt.cite }) : { ok: false };
      const unreadNote = (k) => say(`${k} 则读不出来 (AI 的回答不成形), 请自己看一下原讯息`, `${k} messages could not be read (the AI's answer had no shape); please look at them yourself`);
      if (!parsed.ok) {
        notes.push(unreadNote(readable.length));
        for (const id of ids) ledger.mark(id, { state: 'unreadable' });
        log('draft.unreadable', { watcher: w.name, items: ids.length, why: r1.ok ? 'shape' : r1.why });
      } else {
        rows = markRows(parsed.drafts, { burst: readable, tables, open: openKeys(w), existing: await existingKeys(w, parsed.drafts, tables) });
        const money = rows.filter((r) => r.money);
        if (money.length) {
          const cited = new Set(money.flatMap((r) => r.from));
          const moneyTables = tables.filter((x) => money.some((r) => r.table === x.table));
          const p2 = buildPrompt({ channel: w.channel || w.name, tables: moneyTables, burst: readable.filter((m) => cited.has(m.id)), withContext: false });
          const r2 = await runModel({ cfg, paths, prompt: p2, model: cfg.model_check || 'opus', env: cfg._cleanEnv, log, route });
          if (!r2.ok && r2.why === 'route') {
            log('draft.route-breach', { watcher: w.name, want: r2.route.want, got: String(r2.route.got), read: 'second' });
            await pauseDrafting('route', { exit_code: EXIT.BREACH, reason: `route breach: Claude came up on ${sourceLabel(r2.route.got)}, the switch says ${sourceLabel(r2.route.want)}`, next: 'run claude_route.py status, then watcher.py check at the computer' },
              w_.routeBreach(r2.route.got, r2.route.want), `route-breach:${localDay()}`);
            return 'held';
          }
          const parsed2 = r2.ok ? parseAnswer(r2.answer, { tables: moneyTables, burstIds: [...cited], cite: p2.cite }) : { ok: false };
          // A second-read draft that cites nothing it was given is dropped and logged; the money row
          // it would have matched is then marked "the second read found no such record" (compareReads).
          if (parsed2.ok && parsed2.nDropped) log('draft.dropped', { watcher: w.name, read: 'second', ...parsed2.dropped });
          if (parsed2.ok) compareReads(money, parsed2.drafts, tables);
          else for (const r of money) r.unsure.push({ field: null, rule: 'reads-differ', why: 'the second read did not run' });
          log('draft.second-read', { watcher: w.name, rows: money.length, ok: Boolean(parsed2.ok) });
        }
        const seenRef = new Map();
        for (const r of rows) {
          const base = refOf(r);
          const n = seenRef.get(base) || 0;
          seenRef.set(base, n + 1);
          const tbl = tables.find((x) => x.table === r.table);
          Object.assign(r, { watcher: w.name, channel: w.channel || w.name, ref: refOf(r, n), approval: Boolean(tbl?.approval) });
        }
        // Nothing silently lost: only a message the model itself listed under not_records is "not a
        // record". One no draft cites (a dropped draft, a citation that matches nothing, a message the
        // answer left out) is unreadable, and the card says so.
        const cited = new Set(rows.flatMap((r) => r.from));
        const listed = new Set(parsed.notRecords);
        let lost = 0;
        for (const id of ids) {
          if (cited.has(id)) ledger.mark(id, { state: 'drafted', rows: rows.filter((r) => r.from.includes(id)).map((r) => r.id) });
          else if (listed.has(id)) ledger.mark(id, { state: 'not-record' });
          else { ledger.mark(id, { state: 'unreadable' }); lost += 1; }
        }
        if (lost) notes.push(unreadNote(lost));
        if (parsed.nDropped || lost) log('draft.dropped', { watcher: w.name, read: 'first', ...parsed.dropped, unaccounted: lost });
        log('draft.done', { watcher: w.name, items: ids.length, rows: rows.length, not_records: listed.size, unreadable: lost });
      }
    }
    context.add(w.name, items.filter((m) => m.text));
    ledger.save();
    if (rows.length) cards.addRows(rows);
    for (const n of notes) cards.addNote(w.name, n);
    st.last_draft = iso(); status(st.state);
    const kind = w.batch?.kind || 'at';
    if (kind === 'each' && (rows.length || notes.length)) await doBatch(w);
    if (kind === 'every' && cards.pending(w.name).length >= (w.batch.n || 10)) await doBatch(w);
    return 'done';
  }

  // [route d] a paired person's private chat with the bot.
  const fwd = () => okWatchers().find((w) => w.name === cfg.forward_watcher) || null;
  async function onMessage(raw) {
    const hit = senderOf(raw, people());
    const m0 = normalise(raw, { chat_id: null });
    if (!hit) { log('msg.dropped', { chat_type: m0.chat_type || 'none', known: Boolean(slugOfOpen(m0.sender_id)) }); return; }
    const w = fwd();
    if (!w) { log('msg.no-forward-watcher', {}); return; }
    if (ledger.seen(`lark:${hit.msg.message_id}`)) { log('msg.duplicate', {}); return; }
    try { await lark.react(hit.msg.message_id); } catch {}
    const items = await toMaterialFromLark(hit.msg, { channel: w.channel || w.name, sender: hit.person.name || hit.slug, lark, paths, log });
    for (const m of items) if (!ledger.seen(m.id)) queueItem(w, m);
    ledger.save();
    st.last_read = iso();
    log('msg.queued', { watcher: w.name, items: items.length });
  }

  // [Intake]
  async function pollIntake(w) {
    if (w.route !== 'intake' || !cfg.intake_base) return;
    let recs;
    try { recs = await readIntake({ lark, cfg, w, log }); } catch (err) { log('intake.read-failed', { table: w.intake_table, code: err.code ?? null }); return; }
    const L = ledger.raw;
    const seen = new Set((L.intake[w.intake_table] ||= { seen: [] }).seen);
    const fresh = newIntakeRows(recs, w, seen);
    if (!fresh.length) return;
    const toModel = [];
    let tables;
    try { tables = await tablesFor(w); } catch { await startAuthorise(w.confirmer); return; }
    const rows = [];
    for (const r of fresh) {
      L.intake[w.intake_table].seen.push(r.record);
      const item = { id: r.id, channel: w.channel || w.name, source: 'intake', key: { record: r.record }, sender: lang === 'en' ? 'form' : '表单', sentAt: now(), kind: 'text', text: r.text, media: null, missingMedia: false, hash: r.hash, record: r.record };
      ledger.mark(r.id, { state: 'queued', channel: w.name, source: 'intake', key: item.key });
      if (r.attachments) cards.addNote(w.name, lang === 'en' ? `${r.attachments} attachments on a form row were not read in this version` : `表单附件 ${r.attachments} 个, 这一版没读`);
      if (r.mapped && Object.keys(r.mapped).length && tables[0]) {
        // No model: the form's own columns, mapped (no model is needed when the form already has the columns).
        const marked = markRows([{ table: tables[0].table, fields: r.mapped, from: [r.id], dropped: [], modelUnsure: [] }], { burst: [item], tables, open: openKeys(w), existing: await existingKeys(w, [{ table: tables[0].table, fields: r.mapped }], tables) });
        for (const row of marked) Object.assign(row, { watcher: w.name, channel: w.channel || w.name, ref: refOf(row), source: 'intake', intake: { table: w.intake_table, record: r.record }, approval: Boolean(tables[0].approval) });
        rows.push(...marked);
        ledger.mark(r.id, { state: 'drafted', rows: marked.map((x) => x.id) });
      } else toModel.push(item);
      await stampIntake({ lark, cfg, tableId: w.intake_table, recordId: r.record, status: 'Drafted', at: `${day(now())} ${hhmm(now())}`, log });
    }
    ledger.save();
    if (rows.length) cards.addRows(rows);
    if (toModel.length) { jobs.push({ watcher: w.name, items: toModel }); drain(); }
    log('intake.new', { table: w.intake_table, mapped: rows.length, to_model: toModel.length });
  }
  async function stampIntakeRow(row, statusName, slug) {
    const rec = row.intake || (row.source === 'intake' ? { table: row.from[0].split(':')[1], record: row.from[0].split(':')[2] } : null);
    if (!rec) return;
    const by = slug ? people()[slug]?.open_id : null;
    await stampIntake({ lark, cfg, tableId: rec.table, recordId: rec.record, status: statusName, record: row.record ? `${row.table} ${row.record}` : null, by, at: `${day(now())} ${hhmm(now())}`, log });
  }

  // [a batch] at its times, by count, or each one (drafting calls it then).
  async function doBatch(w) {
    await pollIntake(w);
    const days = (ledger.raw.days[w.name] ||= {});
    const extraNotes = [];
    const queued = jobs.filter((j) => j.watcher === w.name).reduce((n, j) => n + j.items.length, 0);
    if (claudeDown && queued) extraNotes.push(w_.claudeDownNote(queued, cfg.machine, claudeDown.route));
    const res = await cards.batch(w, { extraNotes });
    const since = days.lastBatchAt ? hhmm(Date.parse(days.lastBatchAt)) : hhmm(startedAt);
    days.lastBatchAt = iso();
    if (res === 'sent') { st.last_card = iso(); days.lastCardDay = localDay(); }
    if (res === 'empty' && (w.batch?.kind || 'at') === 'at') {
      const daily = (w.empty_line || 'daily') === 'daily';
      if (!daily || days.lastLineDay !== localDay()) {
        await tell(w.confirmer, w_.empty(w.channel || w.name, since, days.read || 0), `empty:${w.name}:${days.lastBatchAt}`);
        days.lastLineDay = localDay();
        days.read = 0;
      }
    }
    if (res === 'sent') days.read = 0;
    ledger.save();
    log('batch.done', { watcher: w.name, result: res });
    return res;
  }

  // [edited or deleted messages] before a press, and every few minutes for open rows.
  function recheckRow(row) {
    if (row.source !== 'whatsapp' || !wa) return 'same';
    const keys = (row.keys || []).filter((k) => k.key?.jid);
    if (!keys.length) return 'same';
    const again = readAgain(wa, keys.map((k) => k.key));
    for (const k of keys) {
      const r = again.get(`${k.key.jid}:${k.key.stanza}`);
      if (!r) return 'deleted';
      if (k.hash && textHash(r) !== k.hash) return 'edited';
    }
    return 'same';
  }
  async function requeueRow(row) {
    if (row.source !== 'whatsapp' || !wa) return;
    const w = cfg.watchers.find((x) => x.name === row.watcher);
    const again = readAgain(wa, (row.keys || []).map((k) => k.key).filter(Boolean));
    let n = 0;
    for (const r of again.values()) {
      if (!r) continue;
      const m = toMaterial(r, { channel: w.channel || w.name, mediaRoot: waMedia, me: cfg.me_name || 'me' });
      if (!m) continue;
      ledger.mark(m.id, { state: 'redraft' });
      queueItem(w, m);
      n++;
    }
    if (!n) cards.addNote(w.name, w_.deleted(w.channel || w.name));
    ledger.save();
    log('row.redraft', { row: row.id, items: n });
  }
  async function checkEdits() {
    if (!wa) return;
    const cut = now() - D.EDIT_WINDOW_MS;
    for (const w of waWatchers()) {
      for (const r of cards.rowsOf(w.name)) {
        if (r.source !== 'whatsapp') continue;
        if (r.state === 'open') {
          const s = recheckRow(r);
          if (s !== 'same' && await cards.markStale(r.id)) await requeueRow(r);
        } else if (r.state === 'written' && !r.editNoted && Date.parse(r.writtenAt || 0) > cut) {
          const s = recheckRow(r);
          if (s !== 'same') {
            r.editNoted = true; cards.save();
            cards.addNote(w.name, lang === 'en' ? `${r.sender} edited a message after its record was written: ${r.table} ${r.record}` : `${r.sender} 在记录写好之后改了讯息: ${r.table} ${r.record}`);
          }
        }
      }
    }
  }

  // [a person's Lark login] the device flow, sent to them as a card; the five scopes only.
  const authorising = new Map();
  function runPersonCli(slug, args, timeoutMs = 60_000) {
    return new Promise((resolve) => {
      execFile(cfg.lark_bin, args, { env: personEnv(cfg, paths, slug), timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
        let json = null;
        for (const s of [stdout, stderr]) { const i = String(s).indexOf('{'); if (i >= 0 && !json) { try { json = JSON.parse(String(s).slice(i)); } catch {} } }
        resolve({ code: err ? (err.code ?? -1) : 0, json });
      });
    });
  }
  const findStr = (o, re) => {
    if (!o || typeof o !== 'object') return null;
    for (const [k, v] of Object.entries(o)) {
      if (typeof v === 'string' && re.test(k)) return v;
      if (v && typeof v === 'object') { const h = findStr(v, re); if (h) return h; }
    }
    return null;
  };
  async function startAuthorise(slug) {
    const last = authorising.get(slug) || 0;
    if (now() - last < D.AUTHORISE_GAP_MS) return;
    authorising.set(slug, now());
    const p = profileOf(slug);
    const r = await runPersonCli(slug, ['auth', 'login', '--profile', p, '--scope', FIVE_SCOPES.join(' '), '--no-wait', '--json']);
    const url = findStr(r.json, /^verification_ur[il](_complete)?$/);
    const device = findStr(r.json, /^device_code$/);
    if (!url || !device) { log('auth.start-failed', { person: slug, code: r.code }); return; }
    try {
      await lark.sendCard({ title: w_.authTitle, template: 'orange', markdown: w_.authBody(FIVE_SCOPES.join(', ')),
        extra: [{ tag: 'button', text: { tag: 'plain_text', content: w_.authButton }, type: 'primary', behaviors: [{ type: 'open_url', default_url: url }] }] },
      { to: { chat_id: people()[slug].chat_id }, idempotencyKey: `auth:${slug}:${now()}` });
    } catch (err) { log('auth.card-failed', { person: slug, code: err.code }); return; }
    log('auth.sent', { person: slug });
    const done = await runPersonCli(slug, ['auth', 'login', '--profile', p, '--device-code', device, '--json'], 11 * 60_000);
    if (done.code !== 0) { log('auth.not-done', { person: slug, code: done.code }); return; }
    const s = await runPersonCli(slug, ['auth', 'status', '--json', '--profile', p]);
    const granted = String(findStr(s.json, /^scopes?$/) || '').split(/[\s,]+/).filter(Boolean);
    const extra = extraScopes(granted);
    // Whose login it is (fail closed): none named, or another person's, and it is not used.
    const id = loginIdOf(s.json);
    const who = people()[slug];
    if (!id) { log('auth.no-login-id', { person: slug }); await tellOwner(w_.authNoId(who?.name || slug), `auth-noid:${slug}:${now()}`); return; }
    if (who?.login_open_id && who.login_open_id !== id) {
      otherLogin.add(slug);
      log('auth.other-person', { person: slug });
      await tellOwner(w_.authOther(who?.name || slug), `auth-other:${slug}:${now()}`);
      return;
    }
    if (who && !who.login_open_id) { who.login_open_id = id; log('login.id-filled', { person: slug, source: 'sign-in' }); }
    otherLogin.delete(slug);
    if (extra.length) { await tellOwner(w_.authExtra(extra.join(' ')), `auth-extra:${slug}:${localDay()}`); log('auth.extra-scopes', { person: slug, n: extra.length }); }
    await tell(slug, w_.authDone, `auth-done:${slug}:${now()}`);
    authorising.delete(slug);
    log('auth.done', { person: slug });
    heldUntil = 0;
    drain();
  }

  // [the ticker] heartbeat, route a, batches, sweeps, the daily round.
  let lastTick = now(); let lastSweep = 0; let lastEdit = now(); let lastClaude = now(); let lastPf = now();
  const lastIntake = new Map();
  async function daily() {
    const L = ledger.raw;
    if (L.dailyDone === localDay()) return;
    L.dailyDone = localDay();
    ledger.save();
    for (const slug of Object.keys(people())) {
      if (!existsSync(join(paths.logins, slug))) continue;
      const lg = createLogins({ cfg: { ...cfg, owner_lark_profile: profileOf(slug) }, env: personEnv(cfg, paths, slug), cwd: paths.state, log, probeGapMs: D.PROBE_GAP_MS });
      if (!(await lg.lark({ force: true }))) await startAuthorise(slug);
    }
    try {
      const dir = join(paths.media, 'lark');
      for (const n of existsSync(dir) ? readdirSync(dir) : []) {
        const p = join(dir, n);
        if (now() - statSync(p).mtimeMs > D.MEDIA_KEEP_MS) rmSync(p, { recursive: true, force: true });
      }
    } catch {}
  }
  async function tick() {
    const t = now();
    lastTick = t;
    heart.beat({ waiting: jobs.reduce((n, j) => n + j.items.length, 0), drafting: draining }, t);
    if (paused) {
      const c = checkStamp();
      if (c && c !== paused.check) { paused = null; rmSync(join(paths.state, 'paused.json'), { force: true }); status('running'); drain(); }
    }
    if (t - lastPf > 60 * 60_000) { lastPf = t; PF = await preflightRaw(); pfAt = t; await announceWatchers(); }
    // Route a: the -wal doorbell, and once a minute anyway.
    if (waWatchers().length) {
      if (!wa && t - lastWaPoll > 60 * 60_000) { lastWaPoll = t; openRouteA(); }
      const b = bell(waPath);
      if (b !== lastBell) { lastBell = b; lastBellAt = t; waStaleTold = false; }
      if (wa && (b !== null)) { try { readRouteA(); } catch (err) { log('wa.read-failed', { error: err.code || err.name }); } }
      if (t - lastBellAt > D.WA_STALE_HOURS * 3600_000 && !waStaleTold) {
        waStaleTold = true;
        await tellOwner(w_.waStale(cfg.machine, `${day(lastBellAt)} ${hhmm(lastBellAt)}`), `wa-stale:${lastBellAt}`);
      }
    }
    if (claudeDown && t - lastClaude > D.CLAUDE_RETRY_MS) {
      lastClaude = t;
      if (await logins.claude({ force: true })) { claudeDown = null; log('draft.claude-back', {}); drain(); }
    }
    for (const w of okWatchers()) {
      const days = (ledger.raw.days[w.name] ||= {});
      if (!days.lastBatchAt) { days.lastBatchAt = iso(startedAt); ledger.save(); }
      const kind = w.batch?.kind || 'at';
      if (kind === 'at') {
        const slot = lastSlot(w.batch?.times || [], t);
        if (slot && Date.parse(days.lastBatchAt) < slot) await doBatch(w);
      } else {
        if (w.route === 'intake' && t - (lastIntake.get(w.name) || 0) > D.INTAKE_EACH_MS) { lastIntake.set(w.name, t); await pollIntake(w); if (kind === 'each' && cards.pending(w.name).length) await doBatch(w); }
        const lineAt = lastSlot([w.daily_line_at || D.DAILY_LINE_AT], t);
        if (lineAt && days.lastLineDay !== localDay() && days.lastCardDay !== localDay() && Date.parse(days.lastBatchAt) < lineAt && !cards.pending(w.name).length) {
          await tell(w.confirmer, w_.emptyDay(w.channel || w.name, days.read || 0), `empty-day:${w.name}:${localDay()}`);
          days.lastLineDay = localDay(); days.read = 0; ledger.save();
        }
      }
    }
    if (t - lastSweep > 60_000) { lastSweep = t; await cards.sweep(okWatchers()); }
    if (t - lastEdit > D.EDIT_CHECK_MS) { lastEdit = t; await checkEdits(); }
    await daily();
    status(paused ? 'paused' : 'running', paused ? (paused.status || PAUSED) : {});
  }
  let ticking = false;
  const ticker = setInterval(async () => {
    if (ticking) return;
    ticking = true;
    try { await tick(); } catch (err) { log('daemon.tick-error', { error: err.name }); } finally { ticking = false; }
  }, D.TICK_MS);
  const burstTicker = setInterval(() => { try { settleBursts(); } catch (err) { log('daemon.burst-error', { error: err.name }); } }, D.BURST_TICK_MS);

  // [restart] messages that were queued but never drafted are read again from their source.
  const queued = Object.entries(ledger.raw.messages).filter(([, m]) => ['queued', 'redraft'].includes(m.state));
  for (const [id, m] of queued) {
    const w = cfg.watchers.find((x) => x.name === m.channel);
    if (!w) continue;
    if (m.source === 'whatsapp' && wa && m.key?.jid) {
      const r = readAgain(wa, [m.key]).get(`${m.key.jid}:${m.key.stanza}`);
      const mat = r && toMaterial(r, { channel: w.channel || w.name, mediaRoot: waMedia, me: cfg.me_name || 'me' });
      if (mat) queueItem(w, mat);
    } else if (m.source === 'intake') {
      const s = ledger.raw.intake[w.intake_table];
      if (s) s.seen = s.seen.filter((x) => x !== m.key?.record);
      delete ledger.raw.messages[id];
    } else if (m.source === 'lark' && m.key?.message_id) {
      try {
        const got = (await lark.mget([m.key.message_id]))[0];
        const hit = got && senderOf({ ...got, chat_type: 'p2p' }, people());
        if (hit) for (const mat of await toMaterialFromLark(hit.msg, { channel: w.channel || w.name, sender: hit.person.name || hit.slug, lark, paths, log })) queueItem(w, mat);
      } catch {}
    }
  }
  ledger.save();

  // [whose login] A person paired before the login's own id was read right (lark-cli 1.0.97 says
  // identities.user.openId) has none stored: it is read from their own profile here, so nobody scans
  // again (watcher.py check stores it). A login that is someone else's account is never written under.
  for (const [slug, p] of Object.entries(people())) {
    if (!existsSync(join(paths.logins, slug))) continue;
    const s = await runPersonCli(slug, ['auth', 'status', '--json', '--profile', profileOf(slug)]);
    const id = loginIdOf(s.json);
    if (!p.login_open_id) {
      if (id) { p.login_open_id = id; log('login.id-filled', { person: slug, source: 'auth-status' }); } else log('login.id-missing', { person: slug });
    } else if (id && id !== p.login_open_id) {
      otherLogin.add(slug);
      log('login.other-person', { person: slug });
      await tellOwner(w_.authOther(p.name || slug), `login-other:${slug}:${localDay()}`);
    }
  }

  status(paused ? 'paused' : 'running', paused ? (paused.status || PAUSED) : {});
  log('daemon.start', { pid: process.pid, watchers: okWatchers().length, queued: queued.length });
  const onFatal = (info) => park(EXIT.LARK, `lark-cli refused the Watcher app three times in a row (${[info.type, info.subtype].filter(Boolean).join('/') || info.code})`, 'check the App ID and Secret, and that the app version with both events is published');
  const msgStream = lark.consume('im.message.receive_v1', (ev) => { onMessage(ev).catch((err) => log('msg.handler-error', { error: err.name })); }, { onFatal });
  await sleep(D.STREAM_DELAY_MS);
  const cardStream = lark.consume('card.action.trigger', (ev) => { cards.handlePress(ev); }, { onFatal });
  tick().catch(() => {});

  const shutdown = async (sig) => {
    log('daemon.stop', { signal: sig });
    clearInterval(ticker); clearInterval(burstTicker);
    msgStream.close(); cardStream.close();
    await cards.settled();
    try { wa?.close(); } catch {}
    status('stopped');
    rmSync(paths.lock, { force: true });
    process.exit(EXIT.OK);
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));
}

if (process.argv[1] && fileURLToPath(import.meta.url) === realpathSync(process.argv[1])) {
  main().catch((err) => {
    process.stderr.write(`FAILED: the Watcher daemon hit an unexpected error (${err.name}).\nNext: read the log, then run watcher.py check.\n`);
    setInterval(() => {}, 1 << 30);
  });
}
