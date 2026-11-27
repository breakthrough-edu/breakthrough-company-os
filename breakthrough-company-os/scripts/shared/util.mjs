// Small helpers shared by the Remote Port and Watcher daemons.
//
// Parts are ported from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/state-file.mjs):
// every state write goes to a temp file and is renamed over the real one, so a crash leaves
// the old file or the new one, never half of each.

import { readFileSync, writeFileSync, renameSync, mkdirSync, appendFileSync, chmodSync, realpathSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { createHash, randomBytes } from 'node:crypto';
import { stripKeyEnv } from './claude-route.mjs';

// How the owner types a machine's key here, in words (machine_status.py key_line): on the
// company computer (its keyfile-security) the fixed script `bcos-fixed install-key`, never a Keychain line.
export function keyLine(securityBin, service, account, who = 'the owner or the Super Admin') {
  const sec = securityBin || '/usr/bin/security';
  const base = sec.split('/').pop();
  if (base === 'keyfile-security') {
    const fixed = sec.slice(0, sec.length - base.length) + 'bcos-fixed';
    return `${who} types it on the company computer: sudo ${fixed} install-key --service ${service} --account ${account} (it asks for it; paste it there, never into a chat)`;
  }
  return `${who} types it in Terminal: security add-generic-password -U -s ${service} -a ${account} -w (it asks for it; paste it there, never into a chat)`;
}

// On the company computer (its keyfile-security), the kit's machine.json beside fixed/, or null.
export function kitLayout(securityBin) {
  const sec = securityBin || '';
  if (sec.split('/').pop() !== 'keyfile-security') return null;
  try { return JSON.parse(readFileSync(join(dirname(dirname(sec)), 'machine.json'), 'utf8')); } catch { return null; }
}

// On the company computer (its keyfile-security), the name the kit knows this machine by, from machine.json
// beside fixed/ (machine_status.py kit_machine): it can differ from the registry Name, and the
// heartbeat writes it in Machine Health. Matched by home; by kind only when the kit has one of that kind.
export function kitMachineName(securityBin, home, kind = null) {
  const lay = kitLayout(securityBin);
  if (!lay) return null;
  const machines = Array.isArray(lay?.machines) ? lay.machines.filter((m) => m && typeof m === 'object') : [];
  const real = (p) => { try { return realpathSync(p); } catch { return resolve(p); } };
  const want = home ? real(home) : null;
  let hits = machines.filter((m) => want && m.home && real(m.home) === want);
  if (!hits.length && kind) { hits = machines.filter((m) => m.kind === kind); if (hits.length !== 1) hits = []; }
  return hits[0]?.name || null;
}

export function readJson(file, fallback) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch (err) {
    if (err.code !== 'ENOENT') process.stderr.write(`state file ${file} unreadable, starting from empty: ${err.message}\n`);
    return fallback;
  }
}

export function writeJsonAtomic(file, value, mode = 0o600) {
  mkdirSync(dirname(file), { recursive: true, mode: 0o700 });
  const tmp = `${file}.tmp-${process.pid}-${randomBytes(3).toString('hex')}`;
  writeFileSync(tmp, JSON.stringify(value, null, 1) + '\n', { mode });
  renameSync(tmp, file);
}

export const sha256 = (s) => createHash('sha256').update(String(s), 'utf8').digest('hex');
export const newId = (prefix) => `${prefix}-${Date.now().toString(36)}-${randomBytes(4).toString('hex')}`;
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The clock. Tests point RP_CLOCK_FILE at a file holding milliseconds since the epoch, so a
// 24-hour expiry or a new day can be tested without waiting. Unset in production.
export function now() {
  const f = process.env.RP_CLOCK_FILE;
  if (f) {
    try { const v = Number(readFileSync(f, 'utf8').trim()); if (Number.isFinite(v) && v > 0) return v; } catch {}
  }
  return Date.now();
}
export const iso = (ms = now()) => new Date(ms).toISOString();
export const localDay = (ms = now()) => {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

// The log: ids, kinds, codes, counts and durations only. Never what he typed, a
// command, a file name he sent, or model output. Every call names its fields, and a field
// whose value is longer than 80 characters or holds a newline is refused, so a careless
// call cannot leak a message into the log.
export function makeLog(logFile) {
  mkdirSync(dirname(logFile), { recursive: true });
  return function log(event, fields = {}) {
    const parts = [];
    for (const [k, v] of Object.entries(fields)) {
      let s = typeof v === 'string' ? v : JSON.stringify(v);
      if (s === undefined) continue;
      if (s.length > 80 || /[\r\n]/.test(s)) s = `<${s.length} chars withheld>`;
      parts.push(`${k}=${s}`);
    }
    try { appendFileSync(logFile, `${new Date().toISOString()} ${event}${parts.length ? ' ' + parts.join(' ') : ''}\n`); } catch {}
  };
}

export function ensurePrivateDir(dir) {
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  try { chmodSync(dir, 0o700); } catch {}
  return dir;
}

export function homePaths(home) {
  return {
    config: join(home, 'config.json'),
    state: join(home, 'state'),
    ledger: join(home, 'state', 'ledger.json'),
    sessions: join(home, 'state', 'sessions.json'),
    cards: join(home, 'state', 'cards.json'),
    held: join(home, 'state', 'held'),
    hookSeen: join(home, 'state', 'hook-seen.jsonl'),
    catchUp: join(home, 'state', 'catch-up.json'),
    status: join(home, 'state', 'status.json'),
    heartbeat: join(home, 'state', 'heartbeat.json'),
    daily: join(home, 'state', 'daily.json'),
    inbox: join(home, 'inbox'),
    scratch: join(home, 'scratch'),
    webAllow: join(home, 'state', 'web-allow.json'),
    webWanted: join(home, 'state', 'web-wanted'),
    proposals: join(home, 'state', 'proposals'),
    larkConfig: null, // set from config.json's lark_config_dir: a short folder, for the event bus socket
    settings: join(home, 'claude-settings.json'),
    token: join(home, 'state', 'token.json'),
  };
}

// The clean env a `claude` child (and a held command) runs with: what a login shell needs and
// nothing of the daemon's own app (no app id, Secret, token or config folder), so the model's
// lark-cli is the owner's own login. His own lark-cli profile is pinned with
// LARKSUITE_CLI_PROFILE, so a call without --profile lands on his Station 5 profile and never on
// whatever happens to be the default on this computer. USER and SHELL are not optional: without
// them claude cannot find its login in the Keychain and falsely reports "OAuth session expired".
//
// No key variable either (the API key switch): ANTHROPIC_API_KEY in a run's env beats both
// the subscription login and the switch's helper, and ANTHROPIC_AUTH_TOKEN bills while Claude Code
// still reports no key (a probe showed it). They are taken out last, after test_env, so nothing
// any caller passes can put one back: on either route a stray key never silently bills.
export function cleanEnv(cfg, parent = process.env) {
  const env = {
    HOME: parent.HOME,
    USER: parent.USER || parent.LOGNAME || '',
    LOGNAME: parent.LOGNAME || parent.USER || '',
    SHELL: '/bin/zsh',
    PATH: cfg.path,
    TERM: 'xterm-256color',
    LANG: parent.LANG || 'en_US.UTF-8',
    ...(parent.RP_CLOCK_FILE ? { RP_CLOCK_FILE: parent.RP_CLOCK_FILE } : {}),
    ...(cfg.test_env || {}),
  };
  if (cfg.owner_lark_profile) env.LARKSUITE_CLI_PROFILE = cfg.owner_lark_profile;
  for (const k of ['LARKSUITE_CLI_APP_ID', 'LARKSUITE_CLI_APP_SECRET', 'LARKSUITE_CLI_TENANT_ACCESS_TOKEN', 'LARKSUITE_CLI_USER_ACCESS_TOKEN', 'LARKSUITE_CLI_CONFIG_DIR']) delete env[k];
  return stripKeyEnv(env);
}
