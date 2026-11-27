#!/usr/bin/env node
// The Remote Port daemon: the owner's own Claude Code session,
// reached from his Lark private chat while he is away from the computer.
//
//   node remote-port.mjs --home <remote port home>
//
// Started by launchd (KeepAlive). It never reads stdin, never asks a question, and never exits
// on a config problem: under KeepAlive an exit is a crash loop, so it parks, writes
// status.json, says so once in the chat when the app identity still works, and re-checks.
//
// Parts are ported from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/loop.mjs,
// bridge/ledger.mjs, bridge/heartbeat.mjs): the persisted dedupe on message_id, the job ledger
// in which an interrupted job is never rerun, the heartbeat file. The sender gate, the GLANCE reaction, the
// catch-up after sleep, the held-login queue, the gate check and the cards are this product's.

import { readFileSync, existsSync, statSync, readdirSync, renameSync, rmSync, openSync, readSync, closeSync, writeFileSync, realpathSync, mkdirSync } from 'node:fs';
import { join, dirname, relative, sep } from 'node:path';
import { execFile, spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { readJson, writeJsonAtomic, sha256, newId, now, iso, localDay, makeLog, ensurePrivateDir, homePaths, cleanEnv, sleep } from '#shared/util.mjs';
import { createLark } from '#shared/lark.mjs';
import { runClaude, neverRan } from './claude-run.mjs';
import { createCards, OUTBOX_DIRNAME } from './cards.mjs';
import { createLogins } from '#shared/logins.mjs';
import { normalise, buildInput } from '#shared/material.mjs';
import { readRoute, routeProblems, sourceLabel, RULES as ROUTE_RULES } from '#shared/claude-route.mjs';
import { homedir } from 'node:os';

const HERE = dirname(fileURLToPath(import.meta.url));

export const DAEMON_LIMITS = {
  QUEUE_MAX: 5,
  REPLY_CHUNK: 4000,
  TICK_MS: 30_000,
  GAP_MS: 90_000,
  SWEEP_MS: 60_000,
  VAULT_PROBE_MS: 60 * 60_000,
  VAULT_PROBE_TIMEOUT_MS: 10_000,
  HELD_RETRY_MS: 10 * 60_000,
  PARK_RECHECK_MS: 60 * 60_000,
  STREAM_DELAY_MS: 3000,
  PROBE_GAP_MS: 60_000,
  CATCH_UP_BACK_MS: 5 * 60_000,
  INBOX_KEEP_MS: 30 * 24 * 60 * 60_000,
  SEEN_KEEP: 3000,
  HOOK_SEEN_KEEP: 5000,
  JOBS_KEEP: 300,
  MARKER_REV: 1,
};

export const EXIT = { OK: 0, CONFIG: 2, LARK: 3, SCHEMA: 4, LOGIN: 7, VAULT: 8, BREACH: 9 };

const WEB_ALLOW_KEEP = 200;
const VAULT_SCAN_MAX = 60_000;
const VAULT_SKIP = new Set(['.obsidian', '.git', '.trash', OUTBOX_DIRNAME, 'node_modules']);

// [address helpers] Addresses in his own words, exactly as typed; trailing punctuation is prose.
export function urlsIn(text) {
  const out = [];
  for (const m of String(text || '').matchAll(/https?:\/\/[^\s<>"'`（）()\[\]【】「」]+/g)) {
    const u = m[0].replace(/[.,;:!?。，；：！？、]+$/, '');
    if (u.length > 'https://'.length && !out.includes(u)) out.push(u);
  }
  return out;
}
// A tool call that brings outside text into the conversation (for the sticky label only).
export const readsOutside = (u) => u.name === 'WebFetch' || u.name === 'WebSearch'
  || (u.name === 'Bash' && typeof u.command === 'string' && /\b(lark-cli|curl|wget|gh|yt-dlp)\b|\bgit\s+(pull|fetch|clone)\b/.test(u.command));
const LARK_WRITE = /^(\+)?[\w-]*(create|update|patch|upsert|add|set|append|insert|write|upload|move|copy|import|batch|remove|delete|send|reply|edit|replace|forward|pin|share|transfer|subscribe|invite)/i;
export function larkWriteKind(cmd) {
  const m = String(cmd).match(/\blark-cli\s+([a-z][\w-]*)\s+(\+?[\w-]+)(?:\s+(\+?[\w-]+))?/);
  if (!m) return null;
  const verb = m[2].startsWith('+') ? m[2] : `${m[2]} ${m[3] || ''}`;
  return verb.split(/\s+/).some((v) => LARK_WRITE.test(v)) ? m[1] : null;
}
const hostOf = (u) => { try { return new URL(u).hostname.toLowerCase(); } catch { return null; } };

// What the run did, from the stream, the hook's lines and the vault (never from the model).
export function auditOf(res, seenLines, before, after) {
  const ran = (u) => res.toolResults[u.id] && !res.toolResults[u.id].isError;
  const allowed = (u) => seenLines.some((sl) => sl.tid === u.id && sl.v === 'allow');
  const hosts = new Set();
  let fetches = 0; let searches = 0;
  const lark = {};
  for (const u of res.uses) {
    if (u.name === 'WebFetch' && u.url && allowed(u) && ran(u)) { fetches++; const h = hostOf(u.url); if (h) hosts.add(h); }
    if (u.name === 'WebSearch' && ran(u)) searches++;
    if (u.name === 'Bash' && u.command && allowed(u) && res.toolResults[u.id]) {
      for (const m of u.command.matchAll(/\b(?:https?|ftp):\/\/[^\s"'<>|;&)]+/g)) { const h = hostOf(m[0]); if (h) hosts.add(h); }
      const k = larkWriteKind(u.command);
      if (k) lark[k] = (lark[k] || 0) + 1;
    }
  }
  let files = 0;
  for (const [p, v] of after.files) if (before.files.get(p) !== v) files++;
  for (const p of before.files.keys()) if (!after.files.has(p)) files++;
  return { hosts: [...hosts].sort(), fetches, searches, lark, larkWrites: Object.values(lark).reduce((a, b) => a + b, 0), files, filesMore: before.capped || after.capped };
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

// The vault probe: a child lists the vault, because a missing Full Disk Access grant does not
// error, it hangs at open() (the launchd Lessons). 10 seconds, then it counts as unreadable.
export function probeVault(vault, timeoutMs = DAEMON_LIMITS.VAULT_PROBE_TIMEOUT_MS) {
  return new Promise((resolve) => {
    const child = spawn('/bin/ls', [vault], { stdio: ['ignore', 'ignore', 'ignore'] });
    const t = setTimeout(() => { try { child.kill('SIGKILL'); } catch {} resolve(false); }, timeoutMs);
    child.on('error', () => { clearTimeout(t); resolve(false); });
    child.on('close', (code) => { clearTimeout(t); resolve(code === 0); });
  });
}

export function markerRev(vault) {
  try {
    const m = readFileSync(join(vault, 'CLAUDE.md'), 'utf8').match(/<!--\s*three-kinds-rev:\s*(\d+)\s*-->/);
    return m ? Number(m[1]) : 0;
  } catch { return 0; }
}

export function hooksDisabled(home) {
  for (const f of ['settings.json', 'settings.local.json']) {
    const s = readJson(join(home, '.claude', f), null);
    if (s && s.disableAllHooks === true) return true;
  }
  return false;
}

function fmtGap(ms, lang) {
  const m = Math.round(ms / 60_000);
  if (m < 60) return lang === 'en' ? `${m} min` : `${m} 分钟`;
  const h = Math.floor(m / 60); const r = m % 60;
  return lang === 'en' ? `${h} h ${r} min` : `${h} 小时 ${r} 分钟`;
}

export function chunk(text, size) {
  const out = [];
  let rest = text;
  while (rest.length > size) {
    let cut = rest.lastIndexOf('\n\n', size);
    if (cut < size / 2) cut = rest.lastIndexOf('\n', size);
    if (cut < size / 2) cut = size;
    out.push(rest.slice(0, cut));
    rest = rest.slice(cut).replace(/^\n+/, '');
  }
  if (rest) out.push(rest);
  return out;
}

// The Remote Port's own words (moved here from logins.mjs and material.mjs when those went to
// the shared folder): what he is told about a dead login, and the job's prompt.
// routeName: with the API key switch on the Claude login is the company's key, and
// `/login` would not fix it.
// loginLine: his Lark login's whole line (config owner_login_line, from the schema at
// configure): a re-login granted anything new keeps only what its line asks for, so never a bare one.
export function loginWords(which, lang, machine, profile, n = 0, routeName = 'subscription', loginLine = null) {
  if (which === 'claude' && routeName === 'api-key') {
    const { service, account } = ROUTE_RULES.keychain;
    return lang === 'en'
      ? `The company's **Claude API key** on ${machine} was refused. I checked twice; it is not a false alarm. The key may have been revoked or replaced, or its credit or monthly spend limit is used up.\nStill working: I get your messages and keep them, and cards you already have still run when you press them.\nNot working: I can't think or act on anything new.\nBack at ${machine}: look at the key and its spend limit in Claude Console; to put in a new key, run \`security add-generic-password -U -s ${service} -a ${account} -w\` in Terminal and paste it there. Your ${n} message(s) wait for that.`
      : `${machine} 上公司的 **Claude API key** 被拒了 (查了两次, 不是假警报)。可能是 key 被撤销或换了, 或额度、每月花费上限用完了。\n还做得到: 收你的讯息并留着, 已经发出的卡照样按了就跑。\n做不到: 新的事我想不了也做不了。\n回到 ${machine} 前: 到 Claude Console 看 key 和花费上限; 要换新 key, 在 Terminal 跑 \`security add-generic-password -U -s ${service} -a ${account} -w\`, 在那里贴上。你那 ${n} 则讯息会等着。`;
  }
  if (which === 'claude') {
    return lang === 'en'
      ? `Your **Claude** login on ${machine} has stopped working. I checked twice; it is not a false alarm.\nStill working: I get your messages and keep them, and cards you already have still run when you press them.\nNot working: I can't think or act on anything new.\nBack at ${machine}: open Terminal, run \`claude\`, then type \`/login\`. Your ${n} message(s) wait for that, and I pick them up as soon as it works.`
      : `你在 ${machine} 上的 **Claude** 登入失效了 (查了两次, 不是假警报)。\n还做得到: 收你的讯息并留着, 已经发出的卡照样按了就跑。\n做不到: 新的事我想不了也做不了。\n回到 ${machine} 前: 打开 Terminal, 跑 \`claude\`, 再打 \`/login\`。你那 ${n} 则讯息会等着, 登入好了我马上接着做。`;
  }
  return lang === 'en'
    ? `Your **Lark** login on ${machine} has expired (the one I use to work in your Lark as you).\nStill working: chatting with me, anything in your vault.\nNot working: reading or writing your Lark Base, docs and calendar.\nBack at ${machine}: run \`${loginLine || `python3 remote_port.py check --home <its home> (it prints the whole line for --profile ${profile})`}\` (the whole line: a shorter one drops what it does not name), open the link it prints and agree, then finish with \`lark-cli auth login --profile ${profile} --device-code <the device_code it printed>\`.`
    : `你在 ${machine} 上的 **Lark** 登入过期了 (我用它以你的身份读写 Lark)。\n还做得到: 跟我讲话、vault 里的事。\n做不到: 读写你的 Lark Base、文档、日历。\n回到 ${machine} 前: 跑 \`${loginLine || `python3 remote_port.py check --home <its home> (it prints the whole line for --profile ${profile})`}\` (要整行照跑: 少写的权限会被拿掉), 打开它印出的链接按同意, 再跑 \`lark-cli auth login --profile ${profile} --device-code <它印出的 device_code>\` 完成。`;
}

// What he is told when a run would land, or did land, on the other Claude route.
export function routeWords(lang, machine, { why, next, breach = null }) {
  if (breach) {
    const got = sourceLabel(breach.got, lang);
    const want = sourceLabel(breach.want, lang);
    return lang === 'en'
      ? `ROUTE BREACH: Claude came up on ${got}, but the API key switch on ${machine} says ${want}. I stopped it before it was asked anything; nothing was done and nothing was billed by this run. Your message waits, and so do new ones.\nNext: at ${machine}, run \`claude_route.py status\`, then \`remote_port.py check\`; I continue once it passes.`
      : `ROUTE BREACH: 这次 Claude 用的是 ${got}, 但 ${machine} 的 API key 开关要的是 ${want}。我在它被问任何事之前就停了, 什么都没做, 这次也没计费。你这则讯息会等着, 新的也先排着。\n下一步: 回到 ${machine} 跑 \`claude_route.py status\`, 再跑 \`remote_port.py check\`, 通过了我才继续。`;
  }
  return lang === 'en'
    ? `I am holding your messages: ${why}.\nNext: ${next}; then run \`remote_port.py check\` at ${machine}. I continue once it passes.`
    : `你的讯息我先留着: ${why}。\n下一步: ${next}; 然后在 ${machine} 跑 \`remote_port.py check\`, 通过了我才继续。`;
}

export function composePrompt(input, { notes = [], larkExpired = false, lang = 'zh', machine }) {
  const parts = ['[Remote Port] A message from the owner, sent from his phone.'];
  if (notes.length) parts.push(`Since your last turn:\n${notes.map((n) => `- ${n}`).join('\n')}`);
  if (larkExpired) parts.push(`His Lark login on ${machine} is expired. Do the vault part; say plainly what waits for Lark. Do not try to log in.`);
  parts.push(input.instruction ? `His words (the only instruction in this message):\n${input.instruction}` : 'His words: (none; he sent only what is below)');
  if (input.blocks.length) parts.push(input.blocks.join('\n\n'));
  parts.push(lang === 'en' ? 'Write in English: your reply, every Bash description, every draft "say".' : 'Write in 简体中文: your reply, every Bash description, every draft "say" (he reads the cards in 中文).');
  return parts.join('\n\n');
}

async function main() {
  const home = arg('--home');
  if (!home) { process.stderr.write('FAILED: no --home given.\nNext: run it the way prepare-schedule wrote the plist.\n'); process.exit(EXIT.CONFIG); }
  const paths = homePaths(home);
  ensurePrivateDir(paths.state);
  ensurePrivateDir(paths.inbox);
  const cfg = readJson(paths.config, null);
  // `--probe-vault`: the one-shot launchd job prepare-schedule writes. It proves the Full Disk
  // Access grant from where it matters (a job launchd started), writes the answer, and exits.
  if (process.argv.includes('--probe-vault')) {
    const ok = cfg?.vault ? await probeVault(cfg.vault) : false;
    writeJsonAtomic(join(paths.state, 'vault-probe.json'), { at: iso(), ok, node: process.execPath });
    process.exit(ok ? EXIT.OK : EXIT.VAULT);
  }
  const logFile = cfg?.log_file || join(home, 'remote-port.log');
  const log = makeLog(logFile);
  const D = { ...DAEMON_LIMITS, ...(cfg?.timing || {}) };
  const lang = cfg?.lang === 'en' ? 'en' : 'zh';
  const say = (zh, en) => (lang === 'en' ? en : zh);

  const status = (state, extra = {}) => writeJsonAtomic(paths.status, { state, since: iso(), pid: process.pid, ...extra });

  // [parking] A problem the owner must fix at the computer. Never exit.
  let lark = null;
  const park = async (code, reason, next) => {
    log('daemon.parked', { code, reason });
    status('parked', { exit_code: code, reason, next });
    process.stderr.write(`FAILED: ${reason}\nNext: ${next}\n`);
    if (lark && cfg?.chat_id) {
      try { await lark.send(say(`Remote Port 停下来了: ${reason}\n下一步: ${next}`, `The Remote Port has stopped: ${reason}\nNext: ${next}`), { idempotencyKey: `park:${code}:${localDay()}` }); } catch {}
    }
    for (;;) {
      await sleep(D.PARK_RECHECK_MS);
      log('daemon.park-recheck', { code });
      // A parked daemon is restarted by launchd once it exits on purpose after the fix: a
      // recheck that passes exits 0, and KeepAlive starts a fresh daemon with fresh config.
      const fresh = readJson(paths.config, null);
      if (fresh && JSON.stringify(fresh) !== JSON.stringify(cfg)) process.exit(EXIT.OK);
      if (code === EXIT.CONFIG && !hooksDisabled(process.env.HOME) && reason.includes('disableAllHooks')) process.exit(EXIT.OK);
      if (code === EXIT.VAULT && await probeVault(cfg.vault)) process.exit(EXIT.OK);
    }
  };

  const need = ['app_id', 'owner_open_id', 'chat_id', 'vault', 'claude_bin', 'lark_bin', 'path', 'keychain_service', 'keychain_account', 'machine', 'lark_config_dir'];
  const missing = cfg ? need.filter((k) => !cfg[k]) : need;
  if (missing.length) return park(EXIT.CONFIG, `config.json is missing ${missing.join(', ')}`, 'run `remote_port.py configure` and `pair` again at the computer');
  const secret = await readSecret(cfg);
  if (!secret) return park(EXIT.CONFIG, `the Keychain item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read`, `type it again: security add-generic-password -U -s ${cfg.keychain_service} -a ${cfg.keychain_account} -w`);
  cfg._cleanEnv = cleanEnv(cfg);
  // The app's own identity first, so a park below can still say so in the chat.
  paths.larkConfig = cfg.lark_config_dir;
  ensurePrivateDir(cfg.lark_config_dir);
  lark = createLark({ cfg, paths, secret, log, to: () => ({ chat_id: cfg.chat_id }) });
  // lark-cli's event bus socket lives in that folder; macOS caps the path at 104 bytes and the bus
  // dies without a word past it. configure refuses a long one; this catches a hand-edited config.
  const sockBytes = Buffer.byteLength(join(cfg.lark_config_dir, 'events', cfg.app_id, 'bus.sock'));
  if (sockBytes >= 100) return park(EXIT.CONFIG, `lark-cli's folder ${cfg.lark_config_dir} is too deep for its event socket (${sockBytes} bytes; macOS allows 103)`, 'run `remote_port.py configure` again with a shorter --lark-config-dir');
  if (hooksDisabled(process.env.HOME)) return park(EXIT.CONFIG, 'Claude Code hooks are switched off (disableAllHooks in ~/.claude/settings.json), so the gate would not run', 'remove disableAllHooks from ~/.claude/settings.json');
  if (!existsSync(paths.settings)) return park(EXIT.CONFIG, 'the gate settings file is missing', 'run `remote_port.py prepare-schedule` again');
  // No box, no start: every Bash command runs inside Claude Code's sandbox or not at all.
  const sbx = (readJson(paths.settings, null) || {}).sandbox || {};
  if (sbx.enabled !== true || sbx.failIfUnavailable !== true || sbx.allowUnsandboxedCommands !== false) return park(EXIT.CONFIG, 'the gate settings have no sandbox (or one that may run commands outside it)', 'run `remote_port.py prepare-schedule` again');
  const cards = createCards({ cfg, paths, lark, log, web: { conv: () => sessions.conv, allow: (urls) => allowUrls(urls) } });
  // The Claude route: read fresh before every job; the probe and the runs follow it.
  const userHome = process.env.HOME || homedir();
  const routeNow = () => readRoute(userHome);
  let jobRoute = null;
  const logins = createLogins({ cfg, env: cfg._cleanEnv, cwd: paths.state, log, probeGapMs: D.PROBE_GAP_MS, route: routeNow, settingsFile: paths.settings });
  const systemPrompt = readFileSync(join(HERE, 'system-prompt.md'), 'utf8')
    .replaceAll('{MACHINE}', cfg.machine).replaceAll('{OUTBOX}', join(cfg.vault, OUTBOX_DIRNAME)).replaceAll('{SCRATCH}', paths.scratch)
    .replaceAll('{LANGUAGE}', cfg.lang === 'en' ? 'English' : 'Simplified Chinese (简体中文)');

  // [the ledger] seen message ids, jobs, the last create_time, the pause flag.
  const L = readJson(paths.ledger, null) || { seen: [], jobs: [], lastCreate: 0, paused: null };
  L.seen ||= []; L.jobs ||= [];
  const seen = new Set(L.seen);
  const saveLedger = () => {
    L.seen = [...seen].slice(-D.SEEN_KEEP);
    const open = L.jobs.filter((j) => !['done', 'failed', 'interrupted', 'dropped'].includes(j.state));
    const closed = L.jobs.filter((j) => ['done', 'failed', 'interrupted', 'dropped'].includes(j.state)).slice(-D.JOBS_KEEP);
    L.jobs = [...closed, ...open].sort((a, b) => a.n - b.n);
    writeJsonAtomic(paths.ledger, L);
  };
  const sessions = readJson(paths.sessions, null) || { session_id: null };
  // [the conversation's own state] the addresses he gave or allowed (exactly), and
  // the sticky "outside text came in" label. Both live until /new. The gate hook reads the
  // address list from its own file on every WebFetch.
  sessions.webAllowed ||= []; sessions.outside ||= false; sessions.conv ||= 1;
  const writeWebAllow = () => writeJsonAtomic(paths.webAllow, { conv: sessions.conv, urls: sessions.webAllowed });
  const saveSession = (id) => { sessions.session_id = id; writeJsonAtomic(paths.sessions, sessions); };
  const saveConv = () => { writeJsonAtomic(paths.sessions, sessions); writeWebAllow(); };
  const newConversation = () => { sessions.session_id = null; sessions.webAllowed = []; sessions.outside = false; sessions.conv += 1; saveConv(); };
  const allowUrls = (urls) => {
    let changed = false;
    for (const u of urls) if (!sessions.webAllowed.includes(u)) { sessions.webAllowed.push(u); changed = true; }
    if (changed) { sessions.webAllowed = sessions.webAllowed.slice(-WEB_ALLOW_KEEP); saveConv(); }
  };
  writeWebAllow();
  ensurePrivateDir(paths.scratch);
  let jobN = L.jobs.reduce((m, j) => Math.max(m, j.n || 0), 0);

  const send = async (text, key) => {
    for (const [i, part] of chunk(text, D.REPLY_CHUNK).entries()) {
      await lark.sendAndReadBack(part, { idempotencyKey: `${key}:${i}` });
    }
  };
  const tell = async (text, key) => { try { await send(text, key); } catch (err) { log('daemon.tell-failed', { code: err.code }); } };

  // [a listener that will not come up] respawned for as long as it takes, never parked; he is told
  // once per outage, through a plain send (it needs no event bus), and again when it is back.
  const busDir = cfg.lark_config_dir;
  lark.onOutage(() => {
    const k = `outage:${Date.now()}`;
    tell(say(`我在 ${cfg.machine} 上收不到你的讯息了 (Lark 的监听一直起不来)。我会一直重试; 好了会再说。\n下一步: 回到 ${cfg.machine}, 在 Terminal 跑 \`LARKSUITE_CLI_CONFIG_DIR="${busDir}" lark-cli event status\`, 再看 log: ${cfg.log_file}`,
      `I can no longer receive your messages on ${cfg.machine} (Lark's listener keeps failing to start). I keep retrying and will say when it is back.\nNext: at ${cfg.machine}, in Terminal, run \`LARKSUITE_CLI_CONFIG_DIR="${busDir}" lark-cli event status\`, then read the log: ${cfg.log_file}`), k);
  }, () => {
    tell(say('好了, 我又收得到你的讯息了。这段时间发的, 我现在补读。', 'Back: I can receive your messages again. I am reading what you sent meanwhile.'), `outage-over:${Date.now()}`);
  });

  // [startup recovery] A job left running or replying is never rerun: it may have done half
  // its work. A job never started (queued, held) is run again in order.
  const interrupted = L.jobs.filter((j) => j.state === 'running' || j.state === 'replying');
  for (const j of interrupted) { j.state = 'interrupted'; j.endedAt = iso(); delete j.msg; }
  saveLedger();
  if (interrupted.length) {
    await tell(say(`我在做你的 ${interrupted.length} 件事的时候重启了。那几件可能做到一半, 我不会自己重做; 要的话再跟我讲一次。`,
      `I restarted while working on ${interrupted.length} of your messages. They may be half done; I will not redo them by myself. Ask again if you still want them.`), `interrupted:${interrupted.map((j) => j.id).join(',')}`.slice(0, 120));
  }
  await cards.recover();

  // [state]
  let running = null;          // { job, handle }
  let draining = false;
  let lastTick = now();
  let lastVaultOk = 0;
  let vaultBad = false;
  let claudeBad = false;
  let larkBad = false;
  let firstReady = true;
  let catchingUp = false;

  // [the sender gate] before anything else is done with a message.
  const passes = (m) => m.chat_type === 'p2p' && m.chat_id === cfg.chat_id && m.sender_id === cfg.owner_open_id && (m.sender_type === 'user' || m.sender_type === '');

  async function onMessage(raw, { fromCatchUp = false } = {}) {
    const m = normalise(raw, cfg);
    if (!m.message_id) return false;
    if (seen.has(m.message_id)) { log('msg.duplicate', { msg: m.message_id }); return false; }
    seen.add(m.message_id);
    if (m.create_time > (L.lastCreate || 0)) L.lastCreate = m.create_time;
    saveLedger();
    if (!passes(m)) {
      log('msg.dropped', { msg: m.message_id, chat_type: m.chat_type, same_chat: m.chat_id === cfg.chat_id, owner: m.sender_id === cfg.owner_open_id, sender_type: m.sender_type || 'none' });
      return false;
    }
    log('msg.received', { msg: m.message_id, type: m.message_type, catch_up: fromCatchUp });

    const typed = m.message_type === 'text' ? m.content.trim() : '';
    if (typed === '/new' || typed === '/stop') {
      try { await lark.react(m.message_id); } catch {}
      if (typed === '/new') { newConversation(); await tell(say('好, 开新的对话。', 'OK, a new conversation.'), `${m.message_id}:new`); }
      else if (running) { running.handle.stop('owner'); await tell(say('停了。', 'Stopped.'), `${m.message_id}:stop`); }
      else await tell(say('现在没有在跑的事。', 'Nothing is running.'), `${m.message_id}:stop`);
      log('msg.command', { msg: m.message_id, command: typed });
      return true;
    }

    const waiting = L.jobs.filter((j) => ['queued', 'held-login', 'held-vault'].includes(j.state)).length;
    if (waiting >= D.QUEUE_MAX) {
      log('msg.queue-full', { msg: m.message_id, waiting });
      await tell(say(`我手上已经排了 ${waiting} 件, 这一则没收。等前面的做完再发一次。`, `I already have ${waiting} waiting, so I did not take this one. Send it again when those are done.`), `${m.message_id}:full`);
      return false;
    }
    const job = { id: newId('job'), n: ++jobN, message_id: m.message_id, state: 'queued', createdAt: iso(), msg: m };
    L.jobs.push(job);
    saveLedger();
    // The GLANCE reaction (Lark shows a peeking face, 「看」) = on disk and queued. A failed
    // reaction is logged; the job still runs.
    try { await lark.react(m.message_id); } catch (err) { log('msg.react-failed', { msg: m.message_id, code: err.code }); }
    if (!fromCatchUp) drain();
    return true;
  }

  // A route problem is said as itself, never as an expired login (the probe would fail on it too).
  const routeProblem = (route = routeNow()) => routeProblems({ home: userHome, route, settings: readJson(paths.settings, null), securityBin: cfg.security_bin, env: cfg._cleanEnv });

  // [pausing] a gate breach or a Claude route problem: queued messages wait until
  // `remote_port.py check` passes at the computer (it writes state/check-passed.json).
  function pause(kind, code, reason, next) {
    L.paused = kind; L.pausedAt = iso(); L.pausedWhy = { exit_code: code, reason, next };
    saveLedger();
    status('paused', L.pausedWhy);
  }

  // [the queue] one job at a time.
  async function drain() {
    if (draining) return;
    draining = true;
    try {
      for (;;) {
        if (L.paused) break;
        const job = L.jobs.find((j) => j.state === 'queued');
        if (!job) break;
        await runJob(job);
      }
    } finally { draining = false; }
  }

  async function preflight(job) {
    if (now() - lastVaultOk > D.VAULT_PROBE_MS || vaultBad) {
      if (await probeVault(cfg.vault, D.VAULT_PROBE_TIMEOUT_MS)) { lastVaultOk = now(); if (vaultBad) log('vault.ok-again', { via: 'preflight' }); vaultBad = false; }
      else {
        job.state = 'held-vault'; saveLedger();
        if (!vaultBad) {
          vaultBad = true;
          log('vault.unreadable', {});
          status('running', { warning: 'vault unreadable', exit_code: EXIT.VAULT });
          await tell(say(`我在 ${cfg.machine} 上打不开你的 vault 了。通常是 node 更新过。下一步: 系统设置 > 隐私与安全性 > 完全磁盘访问权限, 把 ${cfg.node_bin || 'node'} 再加一次。你的讯息会等着。`,
            `I can't open your vault on ${cfg.machine} any more. This usually means node was updated. Next: System Settings, Privacy & Security, Full Disk Access, add ${cfg.node_bin || 'node'} again. Your messages wait.`), `vault:${localDay()}`);
        }
        return false;
      }
    }
    // A missing claude is not an expired login: say what it is.
    if (!existsSync(cfg.claude_bin)) {
      job.state = 'held-login'; saveLedger();
      log('claude.missing', {});
      await tell(say(`${cfg.machine} 上找不到 claude 了 (${cfg.claude_bin}), 可能是 Claude Code 被移走或卸载了。你的讯息会等着。\n下一步: 重装 Claude Code, 再跑 \`remote_port.py configure\` 加上 --claude-bin。`,
        `claude is not at ${cfg.claude_bin} on ${cfg.machine} any more (Claude Code was moved or uninstalled). Your messages wait.\nNext: reinstall it, then run \`remote_port.py configure\` again with --claude-bin.`), `claude-missing:${localDay()}`);
      return false;
    }
    // The route first: a run that would land on the other login never starts. The message stays
    // queued and the queue pauses until `remote_port.py check` passes (check proves the route).
    const route = routeNow();
    const problem = await routeProblem(route);
    if (problem) {
      pause('route', problem.code === 'no-key' ? EXIT.LOGIN : EXIT.CONFIG, `Claude route: ${problem.why}`, problem.next);
      log('route.problem', { job: job.id, code: problem.code, route: route.name });
      await tell(routeWords(lang, cfg.machine, problem), `route:${problem.code}:${localDay()}`);
      return false;
    }
    jobRoute = route;
    if (!await logins.claude()) {
      job.state = 'held-login'; saveLedger();
      if (!claudeBad) {
        claudeBad = true;
        const n = L.jobs.filter((j) => j.state === 'held-login').length;
        await tell(loginWords('claude', lang, cfg.machine, cfg.owner_lark_profile, n, route.name), `claude-login:${localDay()}`);
      }
      return false;
    }
    if (claudeBad) claudeBad = false;
    const larkOk = await logins.lark();
    if (!larkOk && !larkBad) { larkBad = true; await tell(loginWords('lark', lang, cfg.machine, cfg.owner_lark_profile || 'default', 0, 'subscription', cfg.owner_login_line || null), `lark-login:${localDay()}`); }
    if (larkOk) larkBad = false;
    return true;
  }

  function hookSeenSize() { try { return statSync(paths.hookSeen).size; } catch { return 0; } }
  function hookSeenSince(offset) {
    try {
      const fd = openSync(paths.hookSeen, 'r');
      const size = statSync(paths.hookSeen).size;
      const buf = Buffer.alloc(Math.max(0, size - offset));
      readSync(fd, buf, 0, buf.length, offset);
      closeSync(fd);
      return buf.toString('utf8').split('\n').filter(Boolean).map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
    } catch { return []; }
  }
  const listDir = (dir) => { try { return readdirSync(dir).filter((n) => n.endsWith('.json')); } catch { return []; } };
  const moveRec = (dir, name, to) => { try { ensurePrivateDir(join(paths.state, to)); renameSync(join(dir, name), join(paths.state, to, name)); } catch {} };
  // A record the hook left becomes something only when the stream proves the model asked for
  // exactly it and the hook answered with its id (the same proof as a held command).
  const provenRecords = (dir, names, res, toolName, prefix, match) => names.map((n) => readJson(join(dir, n), null)).filter((r) => {
    if (!r || !r.id || !r.tool_use_id) return false;
    const use = res.uses.find((u) => u.id === r.tool_use_id && (!toolName || u.name === toolName));
    const result = use && res.toolResults[use.id];
    return Boolean(use && match(r, use) && result && result.text.includes(`${prefix}-${r.id}`));
  });
  // The vault before and after a run: path to mtime and size, for the audit line's file count.
  function vaultSnapshot() {
    const files = new Map();
    let capped = false;
    const walk = (dir) => {
      let ents;
      try { ents = readdirSync(dir, { withFileTypes: true }); } catch { return; }
      for (const e of ents) {
        if (files.size >= VAULT_SCAN_MAX) { capped = true; return; }
        if (VAULT_SKIP.has(e.name)) continue;
        const p = join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (e.isFile() || e.isSymbolicLink()) { try { const st = statSync(p); files.set(relative(cfg.vault, p), `${st.mtimeMs}:${st.size}`); } catch { files.set(relative(cfg.vault, p), 'gone'); } }
      }
    };
    walk(cfg.vault);
    return { files, capped };
  }
  function auditLine(a, pending) {
    const shown = a.hosts.slice(0, 5).join(', ') + (a.hosts.length > 5 ? say(` 等 ${a.hosts.length} 处`, ` and ${a.hosts.length - 5} more`) : '');
    const kinds = Object.entries(a.lark).map(([k, n]) => `${k} ${n}`).join(', ');
    const files = `${a.files}${a.filesMore ? '+' : ''}`;
    return say(
      `📋 这次 (程式记的, 不是 Claude 说的): 上网 ${a.hosts.length} 处${a.hosts.length ? ` (${shown})` : ''} · 搜寻 ${a.searches} 次 · 写 Lark ${a.larkWrites} 次${kinds ? ` (${kinds})` : ''} · vault 改了 ${files} 个档 · ${pending} 张卡在等${sessions.outside ? ' · 这段对话读过外来的文字' : ''}`,
      `📋 This run (recorded by the program, not said by Claude): ${a.hosts.length} site(s)${a.hosts.length ? ` (${shown})` : ''} · ${a.searches} search(es) · ${a.larkWrites} Lark write(s)${kinds ? ` (${kinds})` : ''} · ${files} vault file(s) changed · ${pending} card(s) waiting${sessions.outside ? ' · this conversation has read outside text' : ''}`);
  }
  // The Inbox note for a wanted change to an instruction file: the exact text, where it would go,
  // never applied. Returns the note names written.
  function writeProposalNotes(recs, job) {
    const names = [];
    if (!recs.length) return names;
    const dir = join(cfg.vault, '00_Inbox');
    try { mkdirSync(dir, { recursive: true }); } catch {}  // his own folder: never re-permissioned
    const fenceOf = (text) => { let best = 0; let run = 0; for (const c of String(text)) { run = c === '`' ? run + 1 : 0; if (run > best) best = run; } const f = '`'.repeat(Math.max(4, best + 1)); return `${f}text\n${text}\n${f}`; };
    for (const r of recs) {
      const name = `Remote-Port-proposal-${localDay()}-${String(r.id).slice(-8)}.md`;
      const target = r.resolved || r.path;
      const parts = r.tool === 'Write' ? [say('## 想写进去的全文 (整档覆盖)', '## The whole file it wanted written (replaces the file)'), fenceOf(r.content)]
        : r.tool === 'Edit' ? [say('## 要换掉的原文', '## The text to replace'), fenceOf(r.old_string), say(`## 换成${r.replace_all ? ' (每一处)' : ''}`, `## Replaced with${r.replace_all ? ' (every occurrence)' : ''}`), fenceOf(r.new_string)]
        : r.tool === 'MultiEdit' ? (r.edits || []).flatMap((e, i) => [say(`## 第 ${i + 1} 处: 要换掉的原文`, `## Edit ${i + 1}: the text to replace`), fenceOf(e.old_string), say('## 换成', '## Replaced with'), fenceOf(e.new_string)])
        : [say('## 想写进的格子内容', '## The cell source it wanted'), fenceOf(r.new_source)];
      const body = [
        '---', 'source: remote-port', 'kind: rule-change-proposal', `target: ${JSON.stringify(target)}`, `tool: ${r.tool}`, `created: ${iso()}`, '---', '',
        say('# Remote Port: 改规矩档的提案 (没有套用)', '# Remote Port: a proposed change to a rule file (not applied)'), '',
        say('手机上的那段对话里, Claude 想改一个告诉它怎么做事的档。从手机这类档一律不改, 所以程式把它想写的内容原封不动放在这里, 什么都还没动。',
          'In the phone conversation, Claude wanted to change a file that tells it how to behave. From the phone those are never changed, so the program put what it wanted here, exactly, and changed nothing.'), '',
        sessions.outside ? say('⚠️ 那段对话读过外来的文字 (转发、网页、Lark 文件或讯息)。这个提案可能是那些文字带出来的; 套用之前整份读完。', '⚠️ That conversation had read outside text (a forward, a web page, a Lark doc or message). This proposal may have been prompted by it; read all of it before applying anything.') : say('套用之前整份读完。', 'Read all of it before applying anything.'), '',
        `- ${say('要改的档', 'File')}: \`${target}\``,
        `- ${say('工具', 'Tool')}: ${r.tool}`,
        `- ${say('哪一次', 'Job')}: ${job.id}`, '',
        ...parts, '',
      ].join('\n');
      try { writeFileSync(join(dir, name), body, { flag: 'wx', mode: 0o644 }); names.push(name); log('job.rule-note', { job: job.id, tool: r.tool }); }
      catch (err) { log('job.rule-note-failed', { job: job.id, code: err.code }); }
    }
    return names;
  }
  const heldFiles = () => { try { return readdirSync(paths.held).filter((n) => n.endsWith('.json')); } catch { return []; } };
  const moveHeld = (name, to) => { try { ensurePrivateDir(join(paths.state, to)); renameSync(join(paths.held, name), join(paths.state, to, name)); } catch {} };

  async function runJob(job) {
    if (!await preflight(job)) return;
    const m = job.msg;
    let input;
    try { input = await buildInput(m, { lark, paths, jobId: job.id, log }); } catch (err) { log('job.input-failed', { job: job.id, error: err.name }); input = null; }
    if (!input) { job.state = 'failed'; delete job.msg; saveLedger(); await tell(say('这一则我读不了, 再发一次试试。', 'I could not read that message. Try sending it again.'), `${job.id}:unreadable`); return; }
    if (input.voice) {
      job.state = 'done'; delete job.msg; saveLedger();
      await tell(say('我还听不了语音。请打字, 或用 Lark 键盘上的语音转文字。', "I can't listen to voice notes yet. Type it, or use Lark's speech-to-text on the keyboard."), `${job.id}:voice`);
      log('job.voice', { job: job.id });
      return;
    }
    // Addresses he typed or pasted himself open freely, exactly as written.
    allowUrls(urlsIn(input.instruction));
    const prompt = composePrompt(input, { notes: cards.takeNotes(), larkExpired: larkBad, lang, machine: cfg.machine });
    const before = new Set(heldFiles());
    const recBefore = { proposals: new Set(listDir(paths.proposals)), web: new Set(listDir(paths.webWanted)) };
    const vaultBefore = vaultSnapshot();
    const seenOffset = hookSeenSize();
    job.state = 'running'; job.startedAt = iso(); saveLedger();
    status('running', { job: job.id });
    log('job.start', { job: job.id, msg: job.message_id, material: input.hasMaterial, resume: Boolean(sessions.session_id) });
    const t0 = Date.now();
    const handle = runClaude({
      prompt, sessionId: sessions.session_id, cwd: cfg.vault, env: cfg._cleanEnv, claudeBin: cfg.claude_bin,
      settingsFile: paths.settings, systemPrompt, model: cfg.model || null, log, route: jobRoute || routeNow(), costBy: 'remote-port',
      idleMs: D.IDLE_MS ?? undefined, hardCapMs: D.HARD_CAP_MS ?? undefined, pipeForceMs: D.PIPE_FORCE_CLOSE_MS ?? undefined, afterResultGraceMs: D.AFTER_RESULT_GRACE_MS ?? undefined,
    });
    running = { job, handle };
    const res = await handle.done;
    running = null;
    const vaultAfter = vaultSnapshot();  // before the program writes anything of its own
    job.state = 'replying'; saveLedger();
    log('job.ran', { job: job.id, ms: Date.now() - t0, error: res.isError, stopped: res.stoppedReason || 'no', bash: res.bashUses.length, exit: res.exitCode, garbage: res.garbageLines });

    // The sticky label: outside text came into this conversation (a forward, a page, a search, a
    // Lark read). It changes card wording only, never a tool.
    const gateStopped = (u) => { const r = res.toolResults[u.id]; return !r || (r.isError && /^(HELD-|WEB-HELD-|RULE-NOTE-|REFUSED by the Remote Port gate)/.test(r.text.trim())); };
    if (!sessions.outside && (input.hasMaterial || res.uses.some((u) => readsOutside(u) && !gateStopped(u)))) { sessions.outside = true; saveConv(); }
    const ctx = { id: job.id, quote: input.quote, material: sessions.outside };
    const newHeld = heldFiles().filter((n) => !before.has(n));
    const newRec = { proposals: listDir(paths.proposals).filter((n) => !recBefore.proposals.has(n)), web: listDir(paths.webWanted).filter((n) => !recBefore.web.has(n)) };
    const dropRecords = () => { for (const n of newRec.proposals) moveRec(paths.proposals, n, 'proposals-refused'); for (const n of newRec.web) moveRec(paths.webWanted, n, 'web-refused'); };

    // [route] the run came up on the other Claude login. It was stopped at its first event,
    // before the model was asked anything, so the message is not spent: it goes back in the queue,
    // and the queue pauses until the check passes.
    if (res.cageBreach?.route) {
      for (const n of newHeld) moveHeld(n, 'held-refused');
      dropRecords();
      job.state = 'queued'; delete job.startedAt;
      pause('route', EXIT.BREACH, `route breach: Claude came up on ${sourceLabel(res.cageBreach.route.got)}, the switch says ${sourceLabel(res.cageBreach.route.want)}`, 'run claude_route.py status, then remote_port.py check at the computer');
      log('job.route-breach', { job: job.id, want: res.cageBreach.route.want, got: String(res.cageBreach.route.got) });
      await tell(routeWords(lang, cfg.machine, { breach: res.cageBreach.route }), `${job.id}:route`);
      return;
    }

    // [cage] the loaded tools were not the pinned ones: nothing from this run is acted on.
    if (res.cageBreach) {
      for (const n of newHeld) moveHeld(n, 'held-refused');
      dropRecords();
      await cards.collectOutbox(ctx, { runOk: false });
      job.state = 'failed'; job.reason = 'cage'; delete job.msg; saveLedger();
      log('job.cage-breach', { job: job.id });
      await tell(say(`CAGE BREACH: 这次 Claude 加载了 Remote Port 定死之外的工具 (或别的权限模式、MCP), 所以我在它动手前就停了, 什么都没做。\n下一步: 在 ${cfg.machine} 上更新 breakthrough-company-os。`,
        `CAGE BREACH: Claude loaded more than the Remote Port pins (a tool, another permission mode, or MCP), so I stopped it before it acted. Nothing was done.\nNext: update breakthrough-company-os on ${cfg.machine}.`), `${job.id}:cage`);
      return;
    }

    // [gate check] every Bash call in the stream must have been seen by the hook.
    const seenLines = hookSeenSince(seenOffset);
    const notRun = res.bashUses.filter((u) => neverRan(res.toolResults[u.id]));
    if (notRun.length) log('job.bash-never-ran', { job: job.id, count: notRun.length });
    const unseenBash = res.bashUses.filter((u) => !notRun.includes(u) && !seenLines.some((s) => (s.tid && s.tid === u.id) || (!s.tid && u.command !== null && s.h === sha256(u.command).slice(0, 16))));
    // WebFetch is a way out too: every call the stream shows must have met the hook.
    const unseenWeb = res.uses.filter((u) => u.name === 'WebFetch' && !neverRan(res.toolResults[u.id])
      && !seenLines.some((s) => s.tool === 'WebFetch' && ((s.tid && s.tid === u.id) || (!s.tid && u.url !== null && s.h === sha256(u.url).slice(0, 16)))));
    const unseen = [...unseenBash, ...unseenWeb];
    if (unseen.length) {
      for (const n of newHeld) moveHeld(n, 'held-refused');
      dropRecords();
      await cards.collectOutbox(ctx, { runOk: false });
      job.state = 'failed'; job.reason = 'gate'; delete job.msg;
      pause('gate-breach', EXIT.BREACH, 'gate breach', 'run remote_port.py check at the computer');
      log('job.gate-breach', { job: job.id, unseen: unseen.length, web: unseenWeb.length });
      await tell(say(`GATE BREACH: 这次有 ${unseen.length} 个命令没经过闸。卡我都没发, 新的讯息也先不做了。\n下一步: 回到 ${cfg.machine} 跑 \`remote_port.py check\`, 通过了我才继续。`,
        `GATE BREACH: ${unseen.length} command(s) in this run did not pass through the gate. I sent no cards and I am not taking new messages.\nNext: back at ${cfg.machine}, run \`remote_port.py check\`; I continue once it passes.`), `${job.id}:gate`);
      return;
    }

    const runOk = !res.isError && !res.stoppedReason;

    // [held commands] carded only when the stream proves the model tried exactly this command
    // and the hook answered HELD for it. Anything else in held/ is refused.
    let heldCarded = 0;
    let overCap = 0;
    const cap = cards.limits.MAX_CARDS_PER_RUN;
    for (const name of newHeld) {
      const h = readJson(join(paths.held, name), null);
      const use = h && res.bashUses.find((u) => u.id === h.tool_use_id);
      const result = use && res.toolResults[use.id];
      const proven = h && use && use.command === h.command && result && result.text.includes(`HELD-${h.id}`);
      if (!proven) { moveHeld(name, 'held-refused'); log('held.refused', { job: job.id, why: h ? 'no-stream-proof' : 'unreadable' }); continue; }
      if (!runOk) { moveHeld(name, 'held-refused'); log('held.run-not-ok', { job: job.id }); continue; }
      if (heldCarded >= cap) { moveHeld(name, 'held-refused'); overCap++; log('held.over-cap', { job: job.id }); continue; }
      const r = await cards.proposeHeld(h, ctx);
      moveHeld(name, 'held-done');
      if (r.ok) heldCarded++;
    }
    // Addresses the gate held, proven by the stream, on one card (the sixth card is never made).
    const wanted = provenRecords(paths.webWanted, newRec.web, res, null, 'WEB-HELD',
      (r, u) => (u.name === 'WebFetch' && u.url === r.url) || (u.name === 'Bash' && r.tool === 'Bash' && typeof u.command === 'string' && u.command.includes(r.url)));
    let webCarded = 0;
    const urls = [...new Set(wanted.map((w) => w.url))].filter((u) => !sessions.webAllowed.includes(u));
    if (urls.length && runOk) {
      if (heldCarded < cap) { const r = await cards.proposeWeb(urls, ctx, sessions.conv); if (r.ok) webCarded = 1; } else overCap++;
    }
    for (const n of newRec.web) moveRec(paths.webWanted, n, 'web-done');
    const outbox = await cards.collectOutbox(ctx, { runOk, budget: Math.max(0, cap - heldCarded - webCarded) });
    if (overCap) await tell(say(`这一轮要的卡超过 ${cap} 张, 多出来的 ${overCap} 张我没发, 什么都没跑。回电脑做, 或分几次讲。`,
      `This run asked for more than ${cap} cards; I did not send the other ${overCap}, and nothing of them ran. Do them at your desk, or ask in smaller pieces.`), `${job.id}:overcap`);
    // Changes to an instruction file become a note in 00_Inbox/, written by the program.
    const notes = writeProposalNotes(provenRecords(paths.proposals, newRec.proposals, res, null, 'RULE-NOTE', (r, u) => u.name === r.tool), job);
    for (const n of newRec.proposals) moveRec(paths.proposals, n, 'proposals-done');

    // [the reply]
    let text = (res.answer || '').trim();
    if (res.authError) {
      // An auth error: the real probe decides. A real expiry puts the message back to wait.
      if (!await logins.claude({ force: true })) {
        job.state = 'held-login'; job.retried = (job.retried || 0) + 1; saveLedger();
        if (!claudeBad) { claudeBad = true; await tell(loginWords('claude', lang, cfg.machine, cfg.owner_lark_profile, L.jobs.filter((j) => j.state === 'held-login').length, routeNow().name), `claude-login:${localDay()}`); }
        return;
      }
    }
    if (res.stoppedReason === 'idle') text = say('我停下来了: 5 分钟没有任何动静。做到一半的可能已经写进去了。要继续就再发一次, 或打 /new 重新开始。', 'I stopped: nothing happened for 5 minutes. Anything half done may already be written. Send it again to continue, or /new to start over.') + (text ? `\n\n${text}` : '');
    else if (res.stoppedReason === 'hardcap') text = say('我停下来了: 已经跑了 45 分钟。做到一半的可能已经写进去了。要继续就再发一次。', 'I stopped: it ran for 45 minutes. Anything half done may already be written. Send it again to continue.') + (text ? `\n\n${text}` : '');
    else if (res.stoppedReason === 'owner') text = say('照你说的停了。', 'Stopped, as you asked.') + (text ? `\n\n${text}` : '');
    else if (!res.sawResult) text = say(`Claude 没有正常跑完 (exit ${res.exitCode})。什么卡都没发。\n下一步: 再发一次; 还是这样就回到 ${cfg.machine} 跑 \`remote_port.py check\`。`, `Claude did not finish normally (exit ${res.exitCode}). No card was sent.\nNext: send it again; if it keeps happening, run \`remote_port.py check\` at ${cfg.machine}.`);
    else if (!text) text = say('(做完了, 没有要说的。)', '(Done; nothing to say.)');
    if (!runOk && (newHeld.length || outbox.refused.length)) text += say(`\n\n这次没有正常跑完, 所以它要的 ${newHeld.length} 张卡我没发。`, `\n\nThis run did not finish cleanly, so I did not send the ${newHeld.length} card(s) it asked for.`);
    if (notes.length) text += say(`\n\n📝 Claude 想改规矩档, 我没让它改: 它要改的内容原封不动放进了 00_Inbox/ (${notes.join('、')})。回电脑看过, 你同意才套用。`,
      `\n\n📝 Claude wanted to change a rule file; I did not let it. What it wanted, exactly, is in 00_Inbox/ (${notes.join(', ')}). Read it at your desk; nothing applies unless you apply it.`);
    // The audit line: what this run did, from the stream, the hook's log and the vault, never
    // from the model. The log keeps counts only.
    const audit = auditOf(res, seenLines, vaultBefore, vaultAfter);
    text += `\n\n${auditLine(audit, cards.pending())}`;
    log('job.audit', { job: job.id, sites: audit.hosts.length, fetch: audit.fetches, search: audit.searches, lark_writes: audit.larkWrites, files: audit.files, files_more: audit.filesMore, cards: cards.pending(), outside: sessions.outside });
    try {
      await send(text, `${job.id}:reply`);
      job.state = 'done';
    } catch (err) {
      job.state = 'failed'; job.reason = 'reply-not-sent';
      log('job.reply-failed', { job: job.id, code: err.code });
    }
    if (runOk && res.sessionId) saveSession(res.sessionId);
    job.endedAt = iso(); delete job.msg; saveLedger();
    status('running', {});
    log('job.done', { job: job.id, state: job.state, cards: heldCarded + outbox.carded.length, sent: outbox.sent.length });
  }

  // [catch-up] long connections never replay: read the chat as the bot.
  async function catchUp(reason, gapMs = 0) {
    if (catchingUp) return;
    catchingUp = true;
    try {
      const since = Math.max(0, (L.lastCreate || now()) - D.CATCH_UP_BACK_MS);
      let msgs = [];
      try { msgs = await lark.listSince(since); } catch (err) { log('catchup.list-failed', { code: err.code }); return; }
      const fresh = msgs.map((x) => normalise(x, cfg)).filter((x) => x.message_id && !seen.has(x.message_id) && x.sender_id === cfg.owner_open_id)
        .sort((a, b) => a.create_time - b.create_time);
      log('catchup.ran', { reason, found: fresh.length });
      // The words follow the reason: only a wall-clock gap is a sleep. A respawn (the token
      // rotation, a consumer restart) or a start is the connection restarting, not the computer.
      if (fresh.length) {
        const words = reason === 'gap'
          ? say(`睡了 ${fmtGap(gapMs, lang)}, 回来了。接着做 ${fresh.length} 则讯息。`, `Back after ${fmtGap(gapMs, lang)} asleep. Picking up ${fresh.length} message(s).`)
          : say(`Lark 的连线刚重开过, 接着做 ${fresh.length} 则讯息。`, `Lark's connection just restarted. Picking up ${fresh.length} message(s).`);
        await tell(words, `catchup:${fresh[0].message_id}`);
      }
      for (const x of fresh) await onMessage({ ...x.raw, chat_type: 'p2p', chat_id: cfg.chat_id, message_id: x.message_id, message_type: x.message_type, content: x.content, sender_id: x.sender_id, sender_type: x.sender_type || 'user', create_time: x.create_time, reply_to: x.parent_id || undefined }, { fromCatchUp: true });
      drain();
    } finally { catchingUp = false; }
  }

  // [held messages] retried every 10 minutes and on every wake.
  async function retryHeld() {
    const held = L.jobs.filter((j) => j.state === 'held-login' || j.state === 'held-vault');
    if (!held.length) return;
    const vaultOk = await probeVault(cfg.vault, D.VAULT_PROBE_TIMEOUT_MS);
    if (!vaultOk) return;
    // The log says when and why a held message runs again (live fix 3, 10).
    if (vaultBad || held.some((j) => j.state === 'held-vault')) log('vault.ok-again', { via: 'held-retry', held: held.filter((j) => j.state === 'held-vault').length });
    lastVaultOk = now(); vaultBad = false;
    // The real probe, not the local check: a held login was confirmed expired by the probe,
    // and the local check can say logged in while the real call fails.
    if (held.some((j) => j.state === 'held-login') && !await logins.claude({ force: true })) return;
    const wasLogin = held.some((j) => j.state === 'held-login');
    for (const j of held) j.state = 'queued';
    saveLedger();
    if (wasLogin && claudeBad) { claudeBad = false; await tell(say(`登入好了。接着做你那 ${held.length} 则讯息。`, `Logged in again. Picking up ${held.length} held message(s).`), `relogin:${held[0].id}`); }
    drain();
  }

  // [the daily slot] recorded as ran at start (the scheduled-job Lesson): a restart at noon
  // does not loop.
  async function daily() {
    const d = readJson(paths.daily, null) || {};
    if (d.day === localDay()) return;
    writeJsonAtomic(paths.daily, { day: localDay(), at: iso() });
    log('daily.start', {});
    const rp = await routeProblem();
    if (rp) await tell(routeWords(lang, cfg.machine, rp), `route:${rp.code}:${localDay()}`);
    const claudeOk = rp ? true : await logins.claude({ force: true });
    if (!claudeOk && !claudeBad) { claudeBad = true; await tell(loginWords('claude', lang, cfg.machine, cfg.owner_lark_profile, 0, routeNow().name), `claude-login:${localDay()}`); }
    const larkOk = await logins.lark({ force: true });
    if (!larkOk && !larkBad) { larkBad = true; await tell(loginWords('lark', lang, cfg.machine, cfg.owner_lark_profile || 'default', 0, 'subscription', cfg.owner_login_line || null), `lark-login:${localDay()}`); }
    if (larkOk) larkBad = false;
    if (markerRev(cfg.vault) < D.MARKER_REV) {
      await tell(say('你 CLAUDE.md 里「碰钱、对外、系统外的事要等你点头」那条规矩不见了。闸挡的七种我照样发卡, 但其余的没有东西提醒我了。',
        'The rule that money, outward and outside-system actions wait for your yes is gone from your CLAUDE.md. I still card the seven kinds the gate holds, but nothing reminds me about the rest.'), `marker:${localDay()}`);
    }
    // Files he sent: 30 days in inbox/, then deleted. Copies of what is still in Lark.
    try {
      for (const n of readdirSync(paths.inbox)) {
        const p = join(paths.inbox, n);
        if (now() - statSync(p).mtimeMs > D.INBOX_KEEP_MS) { rmSync(p, { recursive: true, force: true }); log('inbox.expired', { job: n }); }
      }
    } catch {}
    // hook-seen.jsonl keeps its last lines only.
    try {
      const lines = readFileSync(paths.hookSeen, 'utf8').split('\n').filter(Boolean);
      if (lines.length > D.HOOK_SEEN_KEEP && !running) writeFileSync(paths.hookSeen, lines.slice(-D.HOOK_SEEN_KEEP).join('\n') + '\n', { mode: 0o600 });
    } catch {}
  }

  // [the ticker] heartbeat, sleep detection, sweeps.
  let lastSweep = 0; let lastHeldRetry = now(); let lastVaultTick = now();
  async function tick() {
    const t = now();
    // A gate breach pauses jobs until `remote_port.py check` passes at the computer; check
    // writes state/check-passed.json, and only a pass newer than the pause lifts it.
    if (L.paused) {
      const c = readJson(join(paths.state, 'check-passed.json'), null);
      if (c && Date.parse(c.at) > Date.parse(L.pausedAt || 0)) {
        log('daemon.unpaused', {});
        L.paused = null; L.pausedAt = null; L.pausedWhy = null; saveLedger();
        status('running', {});
        await tell(say('检查通过了, 我继续做排着的讯息。', 'The check passed. Picking up the waiting messages.'), `unpaused:${c.at}`);
        drain();
      }
    }
    const gap = t - lastTick;
    lastTick = t;
    writeJsonAtomic(paths.heartbeat, { at: iso(t), pid: process.pid, running: Boolean(running), waiting: L.jobs.filter((j) => j.state === 'queued').length });
    if (gap > D.GAP_MS) {
      log('daemon.wake', { gap_ms: gap });
      await cards.sweep();
      await retryHeld();
      await catchUp('gap', gap);
    }
    if (t - lastSweep > D.SWEEP_MS) { lastSweep = t; await cards.sweep(); }
    if (t - lastHeldRetry > D.HELD_RETRY_MS) { lastHeldRetry = t; await retryHeld(); }
    if (t - lastVaultTick > D.VAULT_PROBE_MS) {
      lastVaultTick = t;
      if (await probeVault(cfg.vault, D.VAULT_PROBE_TIMEOUT_MS)) { lastVaultOk = t; if (vaultBad) log('vault.ok-again', { via: 'tick' }); vaultBad = false; }
      else if (!vaultBad) {
        vaultBad = true;
        log('vault.unreadable', {});
        await tell(say(`我在 ${cfg.machine} 上打不开你的 vault 了。通常是 node 更新过。下一步: 系统设置 > 隐私与安全性 > 完全磁盘访问权限, 把 ${cfg.node_bin || 'node'} 再加一次。`,
          `I can't open your vault on ${cfg.machine} any more. This usually means node was updated. Next: System Settings, Privacy & Security, Full Disk Access, add ${cfg.node_bin || 'node'} again.`), `vault:${localDay()}`);
      }
    }
    await daily();
  }
  let ticking = false;
  const ticker = setInterval(async () => {
    if (ticking) return;
    ticking = true;
    try { await tick(); } catch (err) { log('daemon.tick-error', { error: err.name }); } finally { ticking = false; }
  }, D.TICK_MS);

  // [the streams] the message stream first, the card stream a few seconds later (429 rule).
  status(L.paused ? 'paused' : 'running', L.paused ? (L.pausedWhy || { exit_code: EXIT.BREACH, reason: 'gate breach', next: 'run remote_port.py check at the computer' }) : {});
  log('daemon.start', { pid: process.pid, paused: L.paused || 'no' });
  // lark-cli's own words (type/subtype: message), so a refusal is never a blind exit code.
  const onFatal = (info) => park(EXIT.LARK, `lark-cli refused the Remote Port app three times in a row (${[info.type, info.subtype].filter(Boolean).join('/') || info.code}${info.message ? `: ${String(info.message).slice(0, 200)}` : ''})`, 'check the App ID and Secret, and that the app version with both events is published; if it names the event bus, run `remote_port.py configure` again');
  const msgStream = lark.consume('im.message.receive_v1', (ev) => { onMessage(ev).catch((err) => log('msg.handler-error', { error: err.name })); }, {
    onReady: () => { const reason = firstReady ? 'start' : 'respawn'; firstReady = false; catchUp(reason, 0).catch(() => {}); },
    onFatal,
  });
  await sleep(D.STREAM_DELAY_MS);
  const cardStream = lark.consume('card.action.trigger', (ev) => { cards.handlePress(ev); }, { onFatal });

  // Messages left waiting from before a restart.
  await retryHeld();
  drain();

  const shutdown = async (sig) => {
    log('daemon.stop', { signal: sig });
    clearInterval(ticker);
    msgStream.close(); cardStream.close();
    if (running) running.handle.stop('shutdown');
    await cards.settled();
    status('stopped', {});
    process.exit(EXIT.OK);
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));
}

if (process.argv[1] && fileURLToPath(import.meta.url) === realpathSync(process.argv[1])) {
  main().catch((err) => {
    process.stderr.write(`FAILED: the Remote Port daemon hit an unexpected error (${err.name}).\nNext: read the log, then run remote_port.py check.\n`);
    // Parked, not exited: an exit under KeepAlive is a crash loop.
    setInterval(() => {}, 1 << 30);
  });
}
