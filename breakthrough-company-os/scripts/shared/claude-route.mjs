// The Claude route of this computer: the daemons' side of the API key
// switch. The rules live in claude-route.json beside this file, shared with claude_route.py (the
// install verbs and the switch itself), so the two cannot drift.
//
// Off (the default; an absent file is off): every `claude -p` runs on the subscription login this
// computer already has, exactly as before. On: the company's Claude Console key, which only the
// login Keychain holds; Claude Code fetches it itself through the `apiKeyHelper` in the machine's
// own settings file. The key is never in the environment, a file, a log, a prompt or an argv.
//
// What a daemon does with this file:
//   readRoute(home)        which route this computer is on, read fresh before every job
//   routeProblems(...)     a static mismatch (settings, his own Claude settings, a missing key)
//                          that would make the run come up on the wrong route: the job waits
//   checkInit(ev, route)   the run's own word (system/init `apiKeySource`): a wrong route is
//                          refused there, before the model is asked anything (claude-run.mjs)
//   recordCost(...)        each run's cost from its result line, added to this month's file
//   rateLimitReading(ev)   a rate_limit_event line -> the reading kept on disk
//   recordRateLimit(...)   the newest one, in <dir>/claude-usage.json, for the heartbeat

import { readFileSync, appendFileSync, mkdirSync, readdirSync, writeFileSync, chmodSync, renameSync } from 'node:fs';
import { execFile } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const RULES = JSON.parse(readFileSync(join(HERE, 'claude-route.json'), 'utf8'));
export const ROUTES = Object.freeze({ SUBSCRIPTION: 'subscription', API_KEY: 'api-key' });

export const routeDir = (home) => join(home, RULES.dir);

// { name, apiKey, file, dir, costDir, unreadable }. A file that exists but does not parse is not
// read as off: it is `unreadable`, and routeProblems stops every run until it is fixed.
export function readRoute(home) {
  const dir = routeDir(home);
  const file = join(dir, RULES.route_file);
  let raw = null;
  let unreadable = false;
  try { raw = JSON.parse(readFileSync(file, 'utf8')); } catch (err) { if (err.code !== 'ENOENT') unreadable = true; }
  if (raw !== null && (typeof raw !== 'object' || typeof raw.api_key !== 'boolean')) unreadable = true;
  const apiKey = !unreadable && raw?.api_key === true;
  return { name: apiKey ? ROUTES.API_KEY : ROUTES.SUBSCRIPTION, apiKey, file, dir, costDir: join(dir, RULES.cost_dir), unreadable };
}

// The same quoting as Python's shlex.quote, so both sides write and compare one exact string.
export function shq(s) {
  const v = String(s);
  return /^[\w@%+=:,./-]+$/.test(v) ? v : `'${v.replaceAll("'", `'"'"'`)}'`;
}

// The one helper command: macOS's own `security` prints the key on stdout, straight into Claude Code.
export function helperCommand(securityBin = RULES.security_bin) {
  const { service, account } = RULES.keychain;
  return `${shq(securityBin || RULES.security_bin)} find-generic-password -s ${shq(service)} -a ${shq(account)} -w`;
}

export const expectedSource = (route) => RULES.api_key_source[route.name];

// What an init word means, in his words, for the chat and the status line.
export function sourceLabel(source, lang = 'en') {
  const zh = { none: '这台电脑的 Claude 订阅登入', apiKeyHelper: '公司的 API key (Keychain)', ANTHROPIC_API_KEY: '环境变量里的 key (ANTHROPIC_API_KEY)' };
  const en = { none: "this computer's Claude subscription login", apiKeyHelper: "the company's API key (from the Keychain)", ANTHROPIC_API_KEY: 'a key in the environment (ANTHROPIC_API_KEY)' };
  const t = lang === 'zh' ? zh : en;
  if (source === null || source === undefined) return lang === 'zh' ? '没写明的登入' : 'an unnamed login';
  return t[source] || String(source);
}

// null when the run came up on the route this computer asks for; otherwise { want, got }.
// A missing field is a mismatch: a route nobody can see is not trusted with the bill.
export function checkInit(ev, route) {
  const want = expectedSource(route);
  const got = ev?.apiKeySource ?? null;
  return got === want ? null : { want, got };
}

// Every variable that would point a run at another key, account or provider: gone from the env a
// run gets (cleanEnv), whatever the parent or a test passed in.
export function stripKeyEnv(env) {
  for (const k of Object.keys(env)) {
    if (RULES.key_env.includes(k) || k.startsWith(RULES.key_env_prefix)) delete env[k];
  }
  return env;
}

// The machine's own settings file against the route: the helper there exactly when the switch is
// on, and no key variable in its env block either way. null or a sentence.
export function settingsProblem(settings, route, securityBin) {
  const s = settings && typeof settings === 'object' ? settings : {};
  const keys = Object.keys(s.env || {}).filter((k) => RULES.key_env.includes(k));
  if (keys.length) return `the machine's Claude settings set ${keys.join(', ')}`;
  if (route.apiKey && s.apiKeyHelper !== helperCommand(securityBin)) return 'the switch is on but the machine\'s Claude settings do not hand Claude the key';
  if (!route.apiKey && 'apiKeyHelper' in s) return 'the switch is off but the machine\'s Claude settings still hand Claude a key';
  return null;
}

// His own Claude settings (loaded by a run with --setting-sources user): a key variable in their env
// block bills a key whatever the switch says (ANTHROPIC_AUTH_TOKEN even while init says `none`), and
// an apiKeyHelper there takes over when the switch is off. Names only, never a value.
export function userSettingsProblems(home, route) {
  const out = [];
  for (const rel of RULES.user_settings) {
    let s = null;
    try { s = JSON.parse(readFileSync(join(home, rel), 'utf8')); } catch { continue; }
    if (!s || typeof s !== 'object') continue;
    const keys = Object.keys(s.env || {}).filter((k) => RULES.key_env.includes(k));
    if (keys.length) out.push(`~/${rel} sets ${keys.join(', ')}`);
    if (!route.apiKey && 'apiKeyHelper' in s) out.push(`~/${rel} sets apiKeyHelper`);
  }
  return out;
}

// The key is there: `security` without -w prints the item's attributes, never its value.
export function keyPresent({ securityBin, env }) {
  const { service, account } = RULES.keychain;
  return new Promise((resolve) => {
    execFile(securityBin || RULES.security_bin, ['find-generic-password', '-s', service, '-a', account], { env, timeout: 30_000 },
      (err) => resolve(!err));
  });
}

// The first thing that would put a run on the wrong route, as { code, why, next }, or null.
export async function routeProblems({ home, route, settings, securityBin, env }) {
  const { service, account } = RULES.keychain;
  if (route.unreadable) return { code: 'route-file', why: `the API key switch file ${route.file} cannot be read`, next: 'run `claude_route.py status` at the computer, then `claude_route.py off` or `on` to write it again' };
  const user = userSettingsProblems(home, route);
  if (user.length) return { code: 'user-settings', why: `${user.join('; ')}, which would decide the Claude login instead of the switch`, next: 'remove those entries from your Claude settings at the computer, then run the check again' };
  const own = settingsProblem(settings, route, securityBin);
  if (own) return { code: 'settings', why: own, next: 'run prepare-schedule again at the computer, then the check' };
  if (route.apiKey && !(await keyPresent({ securityBin, env }))) {
    return { code: 'no-key', why: `the switch is on but the login Keychain has no item ${service} / ${account}`, next: `type the key in Terminal at the computer: security add-generic-password -U -s ${service} -a ${account} -w` };
  }
  return null;
}

const month = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;

// One line per run in <dir>/claude-cost/YYYY-MM.jsonl: when, which machine, which route, the
// dollars Claude Code's own result line gave (null when the run ended without one). Appended, so
// two daemons on one computer never overwrite each other. Never throws.
export function recordCost(route, { by, usd, model = null, at = new Date() }) {
  if (!route?.costDir) return;
  try {
    mkdirSync(route.costDir, { recursive: true, mode: 0o700 });
    const line = { at: at.toISOString(), by, route: route.name, usd: typeof usd === 'number' && Number.isFinite(usd) ? usd : null, model };
    appendFileSync(join(route.costDir, `${month(at)}.jsonl`), JSON.stringify(line) + '\n', { mode: 0o600 });
  } catch {}
}

// Usage comes from the rate_limit_event line in each run's own
// stream-json output. The kept reading holds only the fields claude-route.json's rate_limit block
// names (the real event's: status, rateLimitType, isUsingOverage, overageStatus, resetsAt, and each
// window's utilization and resetsAt), never an account, uuid or session id. A window the event does
// not carry is left out, never zero. `at` is when this run saw it. null when the line is not one.
export function rateLimitReading(ev, at = new Date()) {
  const rl = RULES.rate_limit;
  const info = ev?.type === rl.event_type ? ev[rl.info_key] : null;
  if (!info || typeof info !== 'object') return null;
  const out = { from: rl.event_type, at: at.toISOString().replace(/\.\d{3}Z$/, '+00:00') };
  for (const k of rl.info_fields) if (info[k] !== undefined && info[k] !== null) out[k] = info[k];
  const windows = {};
  for (const [name, w] of Object.entries(info[rl.windows_key] || {})) {
    if (!w || typeof w !== 'object') continue;
    const kept = {};
    for (const k of rl.window_fields) if (w[k] !== undefined && w[k] !== null) kept[k] = w[k];
    if (Object.keys(kept).length) windows[name] = kept;
  }
  out.windows = windows;
  return out;
}

// Written atomically, mode 0644, beside the route switch; a file holding a newer reading is left as
// it is (every daemon of one user writes here, and the newest event wins). Never throws.
export function recordRateLimit(route, reading) {
  if (!reading || !route?.dir) return false;
  const file = join(route.dir, RULES.rate_limit.file);
  try {
    mkdirSync(route.dir, { recursive: true, mode: 0o700 });
    let old = null;
    try { old = JSON.parse(readFileSync(file, 'utf8')); } catch {}
    const t = (x) => { const v = Date.parse(String(x ?? '')); return Number.isFinite(v) ? v : null; };
    if (old && t(old.at) !== null && t(reading.at) !== null && t(old.at) > t(reading.at)) return false;
    const tmp = `${file}.tmp-${process.pid}`;
    writeFileSync(tmp, JSON.stringify(reading) + '\n', { mode: 0o644 });
    chmodSync(tmp, 0o644);
    renameSync(tmp, file);
    return true;
  } catch { return false; }
}

// This month's spend, by route: { month, routes: { name: { usd, runs, unknown } } }. What the company computer's
// heartbeat warning reads when the switch is on; extra information on the subscription route.
export function monthSpend(home, m = month()) {
  const out = { month: m, routes: {} };
  let text = '';
  try { text = readFileSync(join(routeDir(home), RULES.cost_dir, `${m}.jsonl`), 'utf8'); } catch { return out; }
  for (const l of text.split('\n')) {
    let x;
    try { x = JSON.parse(l); } catch { continue; }
    const r = (out.routes[x.route] ||= { usd: 0, runs: 0, unknown: 0 });
    r.runs += 1;
    if (typeof x.usd === 'number') r.usd = Math.round((r.usd + x.usd) * 1e6) / 1e6; else r.unknown += 1;
  }
  return out;
}

export const costMonths = (home) => { try { return readdirSync(join(routeDir(home), RULES.cost_dir)).filter((n) => n.endsWith('.jsonl')).sort(); } catch { return []; } };
