// A daemon's own Lark app, through lark-cli (shared by the Remote Port, the Watcher and the
// machines after them).
//
// Ported in part from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/platform-lark.mjs):
// the long-running `event consume` with stdin held open and respawn with backoff, the ready
// line as the only proof of listening, the config-error report scan, the card JSON shape, and
// the image-link neutraliser.
//
// Every call runs as the daemon's own app, never as a lark-cli profile on this computer:
//   LARKSUITE_CLI_APP_ID + LARKSUITE_CLI_APP_SECRET (read once from the login Keychain),
//   LARKSUITE_CLI_CONFIG_DIR = paths.larkConfig (a short folder of its own, empty
//   of profiles so none can stand in; short because the event bus socket lives in it and macOS
//   caps a socket path at 104 bytes), and the daemon's own tenant token
//   (LARKSUITE_CLI_TENANT_ACCESS_TOKEN), fetched once and kept until shortly before it runs out,
//   because lark-cli otherwise asks for one on every call and Lark answers that with 429 about
//   one time in five.
// `event consume` gets the token too: with env credentials lark-cli 1.0.97 does not trade the
// Secret for one and exits 3 (token_missing; seen on a real Mac). A consumer started on a token
// lives longer than the token (about 2 hours), so both consumers are restarted together, cleanly
// (SIGTERM), on a fresh token before it runs out. The shared event bus outlives its last consumer
// by 30 seconds, so once both are down the bus itself is stopped (`event stop --app-id`, `--force`
// only if that fails) before both start again: they then start a new bus on the new token, and
// the message stream's ready line runs the catch-up as on any respawn. The check runs on the wall
// clock every ROTATE_CHECK_MS, so a computer that slept past the deadline rotates as soon as it
// wakes.
// A bus that will not come up (exit 5 and the like) is respawned with backoff for as long as it
// takes, never parked; after OUTAGE_STARTS failed starts in a row the daemon is told once per
// outage (onOutage), and again when a ready line comes back.
// A 429 means nothing was sent, so it is retried with backoff. A send that timed out is NOT
// retried: it may have arrived.

import { spawn, execFile } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { request } from 'node:https';
import { readJson, writeJsonAtomic, sleep, now } from './util.mjs';

export const LIMITS = {
  CALL_TIMEOUT_MS: 60_000,
  RETRIES_429: 4,
  BACKOFF_MS: 2000,
  RESPAWN_BASE_MS: 1000,
  RESPAWN_MAX_MS: 30_000,
  FATAL_CONFIG_FAILURES: 3,
  FATAL_WINDOW_MS: 60_000,
  ROTATE_LEAD_MS: 20 * 60_000,   // restart the consumers this long before their token runs out
  ROTATE_CHECK_MS: 30_000,
  ROTATE_GAP_MS: 1500,           // after the bus stopped, before both consumers start again
  BUS_STOP_TIMEOUT_MS: 15_000,
  OUTAGE_STARTS: 5,              // failed starts in a row, with no ready line, before he is told
};
const RATE_LIMITED = /\b429\b|rate.?limit|800004135|too many requests|frequency limit/i;
const READY_RE = /\[event\] ready\b/;
const CONFIG_EXIT = 3;
const TOKEN_URL = 'https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal';

export class LarkError extends Error {
  constructor(message, { code = null, rateLimited = false, timedOut = false, larkCode = null, larkType = null, larkSubtype = null, larkMessage = null, larkHint = null } = {}) {
    super(message);
    this.code = code;
    this.rateLimited = rateLimited;
    this.timedOut = timedOut;
    // Lark's own error code and type, when lark-cli printed its error envelope (the
    // Auditor tells "this app may not read that" from any other failure). `code` stays what it was:
    // the exit status of a failed run, or the envelope's code of an `ok: false` answer.
    this.larkCode = larkCode;
    this.larkType = larkType;
    // Lark's own words: every FAILED line keeps them.
    this.larkSubtype = larkSubtype;
    this.larkMessage = larkMessage;
    this.larkHint = larkHint;
  }
}

// The `{ ok: false, error: { code, type, subtype, message, hint } }` envelope lark-cli prints on
// stdout or stderr, or null.
const fromEnvelope = (e) => ({ larkCode: e.code ?? null, larkType: e.type ?? null, larkSubtype: e.subtype ?? null, larkMessage: e.message ?? null, larkHint: e.hint ?? null });
export function larkErrorOf(text) {
  const all = String(text || '');
  for (const part of all.split('\n')) {
    const line = part.trim();
    if (!line.startsWith('{')) continue;
    try {
      const e = JSON.parse(line)?.error;
      if (e && typeof e === 'object') return fromEnvelope(e);
    } catch {}
  }
  // A pretty-printed envelope spans lines: the whole object first, else its fields off the text.
  const at = all.indexOf('{');
  if (at >= 0) {
    try {
      const e = JSON.parse(all.slice(at))?.error;
      if (e && typeof e === 'object') return fromEnvelope(e);
    } catch {}
  }
  const code = /"code"\s*:\s*(\d+)/.exec(all);
  const type = /"type"\s*:\s*"([^"]+)"/.exec(all);
  const message = /"message"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(all);
  return code || type || message ? { larkCode: code ? Number(code[1]) : null, larkType: type ? type[1] : null, larkSubtype: null, larkMessage: message ? message[1] : null, larkHint: null } : null;
}

// [api calls and replies]
//
// lark-cli 1.0.97 refuses an api path that carries a query string ("path must not contain a query
// string or fragment", exit 2); query parameters go in `--params '<json>'`. apiArgs builds every api
// call and throws on a path with '?' or '#'. dev/shared-accept.py fails if any api path in scripts/
// carries '?'. shared/lark_api.py is the Python twin.
export function apiArgs(method, path, { params = null, data = undefined } = {}) {
  if (/[?#]/.test(path)) throw new LarkError(`an api path carries no query string or fragment (lark-cli 1.0.97): ${path}`, { larkType: 'validation' });
  const out = ['api', String(method).toUpperCase(), path];
  if (params && Object.keys(params).length) out.push('--params', JSON.stringify(params));
  if (data !== undefined) out.push('--data', typeof data === 'string' ? data : JSON.stringify(data));
  return out;
}

// lark-cli 1.0.97 answers { ok, identity, data }; an older answer or a fake may be the bare body.
// Every reader of an api reply goes through replyData.
const ENVELOPE_KEYS = new Set(['ok', 'identity', 'code', 'msg', 'data', '_notice']);
export function replyData(answer) {
  if (answer && typeof answer === 'object' && ('ok' in answer || 'identity' in answer) && 'data' in answer) return answer.data ?? {};
  if (answer && typeof answer === 'object' && 'code' in answer && answer.data && typeof answer.data === 'object') return answer.data;
  // { data: {...} } with nothing but envelope keys beside it is a wrapper too. A bare Base body also
  // carries `data` (its row matrix, a list), beside fields and record_id_list, so it stays whole.
  if (answer && typeof answer === 'object' && answer.data && typeof answer.data === 'object' && !Array.isArray(answer.data)
      && Object.keys(answer).every((k) => ENVELOPE_KEYS.has(k))) return answer.data;
  return answer ?? {};
}
export function listOf(answer, ...keys) {
  const d = replyData(answer);
  if (Array.isArray(d)) return d;
  for (const k of keys.length ? keys : ['items']) if (Array.isArray(d?.[k])) return d[k];
  return [];
}

// GET /open-apis/bot/v3/info: Lark's body keeps `bot` beside `data`, not in it. lark-cli 1.0.94 and
// later keep non-data payloads in the success envelope, so `bot` may sit at the top, under data, or be
// the data itself. Any of them; never a guess: null when no open_id is there.
export function botOpenIdOf(answer) {
  const d = replyData(answer);
  for (const c of [answer?.bot, d?.bot, d?.data?.bot, d]) {
    const id = c && typeof c === 'object' ? c.open_id : null;
    if (typeof id === 'string' && /^ou_/.test(id)) return id;
  }
  return null;
}

// What kind of refusal, before a Next line is chosen. 'scope' (a missing permission, named),
// 'lag' (timeout, 5xx, rate limit: the only kind that says "again once Lark answers"), 'invalid' (a
// configuration fault), 'denied' (no access to that object), 'login', 'other'.
const SCOPE_CODES = new Set([99991672, 99991679]);
const DENIED = new Set([131006, 1063002, 91403, 230027, 232011, 1770032, 1254302, 1254304]);
const INVALID = new Set([1063001, 99992402, 1254001, 9499]);
const LAG = new Set([99991400, 1254290, 1255040, 800004135, 429]);
const SCOPE_RE = /\b(?:im|base|bitable|wiki|drive|docs|docx|sheets|contact|cardkit|auth|space)(?::[A-Za-z0-9_.]+)+\b/g;
export function larkKind(err) {
  if (err?.timedOut || err?.rateLimited) return 'lag';
  const text = [err?.larkMessage, err?.larkHint, err?.larkSubtype, err?.larkType].filter(Boolean).join(' ').toLowerCase();
  const code = Number(err?.larkCode);
  if (SCOPE_CODES.has(code) || /missing[_ ]scope|\bmissing\b.*\b[a-z]+:[a-z_.]+/.test(text)) return 'scope';
  if (LAG.has(code) || (code >= 500 && code < 600) || /rate.?limit|too many requests|timeout|timed out|internal server error|service unavailable|bad gateway/.test(text)) return 'lag';
  if (INVALID.has(code) || err?.larkType === 'validation' || /invalid parameter|invalid_argument/.test(text)) return 'invalid';
  if (DENIED.has(code) || /^permission/.test(String(err?.larkType || '')) || /permission denied|no permission|forbidden/.test(text)) return 'denied';
  if (['config', 'authentication'].includes(err?.larkType)) return 'login';
  return 'other';
}
export const scopesIn = (err) => [...new Set(String([err?.larkMessage, err?.larkHint].filter(Boolean).join(' ')).match(SCOPE_RE) || [])].sort();
// Lark's own words, for a FAILED line: its message (and hint), then its code.
export function larkSaid(err) {
  const bits = [];
  if (err?.larkMessage) bits.push(String(err.larkMessage).trim().replace(/\.$/, ''));
  if (err?.larkHint) bits.push(`hint: ${String(err.larkHint).trim().replace(/\.$/, '')}`);
  bits.push(String(err?.larkCode ?? err?.larkSubtype ?? err?.larkType ?? (err?.code != null ? `exit ${err.code}` : 'no answer')));
  return bits.join('; ');
}
// The publish sentence and the Export step are my-second-brain's words,
// read from registry-schema.json scope_check (publish_rule, export_rule); lark_api.py reads the same keys.
// What follows stands in only while the synced copy lacks them, and says the same as lark_api.py's.
const PUBLISH_FALLBACK = 'If the console then shows a version to publish, publish it (an admin approves it where the tenant asks); '
  + 'if the change already shows as on, there is nothing to publish or wait for.';
const EXPORT_FALLBACK = "Before Export, clear the scope search box: the console's Export copies only the scopes the search box shows.";
export const publishRule = (schema) => String(schema?.scope_check?.publish_rule || PUBLISH_FALLBACK).trim();
export const exportRule = (schema) => String(schema?.scope_check?.export_rule || EXPORT_FALLBACK).trim();
// A rule sentence placed mid-sentence: first letter lower, no closing period (lark_api.mid).
export const midSentence = (t) => { const s = String(t).trim().replace(/\.$/, ''); return s.slice(0, 1).toLowerCase() + s.slice(1); };

// { kind, why, next } for an app's refused call; what: the call in words. shipped: the app's own list
// (its scopes.json `app`). Lark names every scope that would do, the broadest
// too (wiki:wiki reads and writes every wiki the app sees); when one of them is on the shipped list, the
// Next names that one alone.
export function larkRefusal(err, what, { onInvalid = null, onDenied = null, shipped = null, schema = null } = {}) {
  const kind = larkKind(err);
  const said = larkSaid(err);
  if (kind === 'scope') {
    const named = scopesIn(err);
    const onList = named.filter((x) => (shipped || []).includes(x));
    const sc = onList.length ? onList : named;
    return { kind, why: `lark-cli refused ${what}: a permission is missing (${said})`, next: `the Chief turns on ${sc.length ? sc.join(' or ') : 'the permission Lark names'} for the app in the developer console (Permissions & Scopes); ${midSentence(publishRule(schema))}; then start it again` };
  }
  if (kind === 'lag') return { kind, why: `lark-cli did not get an answer for ${what} (${said})`, next: 'it tries again once Lark answers' };
  if (kind === 'invalid') return { kind, why: `Lark refused ${what} as an invalid request (${said})`, next: onInvalid || 'a configuration fault, not Lark being slow: fix what Lark\'s message names, then start it again' };
  if (kind === 'denied') return { kind, why: `Lark refused ${what}: no access to that object (${said})`, next: onDenied || 'the Chief shares that object with the app, then start it again' };
  if (kind === 'login') return { kind, why: `lark-cli could not act as the app for ${what} (${said})`, next: 'check the App ID, that the app is published (a version the console shows to publish is published), and the App Secret in the key store' };
  return { kind, why: `lark-cli refused ${what} (${said})`, next: 'read Lark\'s message; it names what to change, then start it again' };
}

// to: the default recipient, { chat_id } or { open_id }, or a function returning one (read on every
// call); each send can name its own with `to`. With neither, the send fails before any call: a
// message is never sent to a chat the caller did not name.
export function createLark({ cfg, paths, secret, log, limits = {}, to: defaultTo = null }) {
  const L = { ...LIMITS, ...limits, ...(cfg.timing || {}) };
  const base = {
    PATH: cfg.path,
    HOME: process.env.HOME,
    LARKSUITE_CLI_APP_ID: cfg.app_id,
    LARKSUITE_CLI_APP_SECRET: secret,
    LARKSUITE_CLI_BRAND: 'lark',
    LARKSUITE_CLI_CONFIG_DIR: paths.larkConfig,
    LARKSUITE_CLI_NO_UPDATE_NOTIFIER: '1',
    LARKSUITE_CLI_NO_SKILLS_NOTIFIER: '1',
    ...(cfg.test_env || {}),
  };
  // As the app, never as a profile: a profile would let a lark-cli profile on this computer
  // stand in for the daemon's own identity.
  delete base.LARKSUITE_CLI_PROFILE;

  // [the tenant token]
  // minLifeMs: a cached token with less life left than this is not used. Lark hands out a new
  // token only when the old one has under 30 minutes left, so a consumer's fresh token always
  // has close to 2 hours.
  async function tokenInfo({ minLifeMs = 10 * 60_000 } = {}) {
    const c = readJson(paths.token, null);
    if (c && c.app_id === cfg.app_id && c.expires > now() + minLifeMs) return { token: c.token, expires: c.expires };
    const url = cfg.token_url || TOKEN_URL;
    let answer;
    if (url.startsWith('file://')) {
      answer = JSON.parse(readFileSync(url.slice(7), 'utf8'));
    } else {
      answer = await postJson(url, { app_id: cfg.app_id, app_secret: secret });
    }
    if (!answer || answer.code !== 0 || !answer.tenant_access_token) {
      throw new LarkError(`Lark gave no token for app ${cfg.app_id} (${answer?.msg || 'no answer'})`, { code: answer?.code ?? null });
    }
    const expires = now() + (answer.expire || 7200) * 1000;
    writeJsonAtomic(paths.token, { app_id: cfg.app_id, token: answer.tenant_access_token, expires });
    return { token: answer.tenant_access_token, expires };
  }
  const token = async () => (await tokenInfo()).token;

  // [one call]
  function once(args, { cwd, timeoutMs = L.CALL_TIMEOUT_MS, env } = {}) {
    return new Promise((resolve, reject) => {
      execFile(cfg.lark_bin, [...args, '--as', 'bot'], { env, cwd, timeout: timeoutMs, maxBuffer: 8 * 1024 * 1024 },
        (err, stdout, stderr) => {
          const text = `${stdout}\n${stderr}`;
          let parsed = null;
          try { parsed = JSON.parse(stdout); } catch {}
          if (err) {
            return reject(new LarkError(`lark-cli ${args.slice(0, 2).join(' ')} failed (exit ${err.code ?? 'signal'})`, {
              code: err.code ?? null, rateLimited: RATE_LIMITED.test(text), timedOut: Boolean(err.killed), ...(larkErrorOf(text) || {}),
            }));
          }
          if (parsed && parsed.ok === false) {
            return reject(new LarkError(`lark-cli ${args.slice(0, 2).join(' ')} refused (${parsed.error?.code ?? parsed.error?.type ?? 'error'})`, {
              code: parsed.error?.code ?? null, rateLimited: RATE_LIMITED.test(text), ...fromEnvelope(parsed.error || {}),
            }));
          }
          if (!parsed) return reject(new LarkError(`lark-cli ${args.slice(0, 2).join(' ')} answered with something that is not JSON`));
          resolve(parsed);
        });
    });
  }

  async function call(args, opts = {}) {
    let lastErr;
    for (let attempt = 0; attempt <= L.RETRIES_429; attempt++) {
      let tok;
      try { tok = await token(); } catch (err) {
        lastErr = err;
        log('lark.token-failed', { attempt, code: err.code });
        await sleep(L.BACKOFF_MS * 2 ** attempt);
        continue;
      }
      try {
        return await once(args, { ...opts, env: { ...base, LARKSUITE_CLI_TENANT_ACCESS_TOKEN: tok } });
      } catch (err) {
        lastErr = err;
        // `code` is lark-cli's exit status; Lark's own code and subtype sit beside it,
        // so a missing scope, a denial and a timeout can be told apart in the log.
        log('lark.call-failed', { verb: args.slice(0, 2).join(' '), attempt, code: err.code, lark_code: err.larkCode ?? null, subtype: err.larkSubtype ?? err.larkType ?? null, rate_limited: err.rateLimited, timed_out: err.timedOut });
        if (!err.rateLimited || err.timedOut) throw err;
        await sleep(L.BACKOFF_MS * 2 ** attempt);
      }
    }
    throw lastErr;
  }

  // [the event streams]
  // onReady fires on every ready line (each start and each respawn): the catch-up keys on it,
  // never on `connected` (on a shared event bus `connected` may never print).
  const streams = new Set();
  let rotateAt = null;
  let rotateTimer = null;
  let outage = false;
  const outageHooks = { down: () => {}, up: () => {} };

  // `event stop` is not an API call: no `--as`, and the same env as the consumers.
  function stopBus(tok, force) {
    const args = ['event', 'stop', '--app-id', cfg.app_id, ...(force ? ['--force'] : [])];
    return new Promise((resolve) => {
      execFile(cfg.lark_bin, args, { env: { ...base, LARKSUITE_CLI_TENANT_ACCESS_TOKEN: tok }, timeout: L.BUS_STOP_TIMEOUT_MS },
        (err) => resolve(err ? (err.killed ? 'timeout' : err.code ?? 'error') : 0));
    });
  }
  async function restartAfterRotation() {
    let tok = null;
    try { tok = (await tokenInfo({ minLifeMs: L.ROTATE_LEAD_MS + 5 * 60_000 })).token; } catch (err) { log('lark.token-failed', { stream: 'bus-stop', code: err.code ?? null }); }
    let code = await stopBus(tok, false);
    log('lark.bus-stop', { code, force: 'no' });
    if (code !== 0) { code = await stopBus(tok, true); log('lark.bus-stop', { code, force: 'yes' }); }
    for (const x of streams) if (x.rotating) x.resume();
  }

  // Both consumers stop together and start together, so the shared bus does not outlive them on
  // the old token. A stream that is down already (in its respawn backoff) is left alone: its
  // next start takes a fresh token anyway.
  function rotateAll(why) {
    const live = [...streams].filter((s) => !s.closed && s.child);
    rotateAt = null;
    log('lark.rotate', { streams: live.length, why });
    for (const s of live) { s.rotating = true; s.stop(); }
  }
  function armRotation(expires) {
    const at = expires - L.ROTATE_LEAD_MS;
    if (rotateAt === null || at < rotateAt) rotateAt = at;
    if (!rotateTimer) {
      rotateTimer = setInterval(() => {
        if (rotateAt !== null && now() >= rotateAt && [...streams].some((s) => !s.closed)) rotateAll('token');
      }, L.ROTATE_CHECK_MS);
      rotateTimer.unref?.();
    }
  }

  function consume(eventKey, onEvent, { onReady = () => {}, onDown = () => {}, onFatal = () => {} } = {}) {
    const s = { closed: false, child: null, rotating: false, fails: 0 };
    streams.add(s);
    let attempt = 0;
    let configFailures = [];
    const failed = ({ isConfig, code, err, startedAt, wasReady }) => {
      s.fails = wasReady ? 0 : s.fails + 1;
      if (!outage && s.fails >= L.OUTAGE_STARTS) {
        outage = true;
        log('lark.outage', { stream: eventKey, starts: s.fails, code, type: err?.type });
        try { outageHooks.down({ stream: eventKey, code, type: err?.type, subtype: err?.subtype }); } catch {}
      }
      const t = Date.now();
      configFailures = isConfig ? [...configFailures.filter((x) => t - x < L.FATAL_WINDOW_MS), t] : [];
      if (configFailures.length >= L.FATAL_CONFIG_FAILURES) {
        s.closed = true;
        log('lark.consumer-fatal', { stream: eventKey, code: err?.code ?? code, type: err?.type, subtype: err?.subtype });
        const said = [err?.type, err?.subtype].filter(Boolean).join('/');
        return onFatal({ stream: eventKey, code: err?.code ?? (said || code), message: err?.message || `exit ${code}`, type: err?.type, subtype: err?.subtype });
      }
      attempt = t - startedAt > 60_000 ? 0 : attempt + 1;
      const wait = Math.min(L.RESPAWN_BASE_MS * 2 ** Math.max(attempt - 1, 0), L.RESPAWN_MAX_MS);
      log('lark.consumer-exit', { stream: eventKey, code, type: err?.type, subtype: err?.subtype, restart_ms: wait });
      setTimeout(start, wait);
    };
    const start = async () => {
      if (s.closed) return;
      const startedAt = Date.now();
      // A fresh token on every spawn and respawn: one with too little life left would only be
      // rotated out again at once.
      let tok;
      try {
        tok = await tokenInfo({ minLifeMs: L.ROTATE_LEAD_MS + 5 * 60_000 });
      } catch (err) {
        // Lark answered and refused (a wrong Secret, an unpublished app) counts toward the
        // three-strikes park; no answer at all (no network after a wake) just waits and retries.
        log('lark.token-failed', { stream: eventKey, code: err.code ?? null });
        return failed({ isConfig: err instanceof LarkError && err.code != null, code: 'token', err: { code: err.code ?? null, type: 'token' }, startedAt, wasReady: false });
      }
      if (s.closed) return;
      armRotation(tok.expires);
      const child = spawn(cfg.lark_bin, ['event', 'consume', eventKey, '--as', 'bot'], {
        env: { ...base, LARKSUITE_CLI_TENANT_ACCESS_TOKEN: tok.token }, stdio: ['pipe', 'pipe', 'pipe'],
      });
      s.child = child;
      let printed = '';
      let wasReady = false;
      const take = (line, isErr) => {
        printed = (printed + line + '\n').slice(-64 * 1024);
        if (isErr) {
          if (READY_RE.test(line)) {
            wasReady = true;
            s.fails = 0;
            log('lark.ready', { stream: eventKey });
            if (outage && ![...streams].some((x) => x.fails >= L.OUTAGE_STARTS)) {
              outage = false;
              log('lark.outage-over', { stream: eventKey });
              try { outageHooks.up({ stream: eventKey }); } catch {}
            }
            onReady();
          }
          return;
        }
        let ev;
        try { ev = JSON.parse(line); } catch { return; }
        if (!ev || ev.ok === false) return;
        try { onEvent(ev); } catch (err) { log('lark.handler-failed', { stream: eventKey, error: err.name }); }
      };
      const lines = (stream, isErr) => {
        let buf = '';
        stream.on('data', (chunk) => {
          buf += chunk;
          let nl;
          while ((nl = buf.indexOf('\n')) >= 0) {
            const line = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (line) take(line, isErr);
          }
        });
      };
      lines(child.stdout, false);
      lines(child.stderr, true);
      child.on('error', (err) => log('lark.consumer-error', { stream: eventKey, error: err.code || err.name }));
      child.on('close', (code) => {
        if (s.child === child) s.child = null;
        if (s.closed) return;
        if (s.rotating) {
          // Planned: start again once every rotating stream is down, after a short gap.
          if (![...streams].some((x) => x.rotating && x.child)) restartAfterRotation();
          return;
        }
        onDown();
        const err = findErrorReport(printed);
        failed({ isConfig: code === CONFIG_EXIT || err?.type === 'config', code, err, startedAt, wasReady });
      });
    };
    s.stop = () => { try { s.child?.kill('SIGTERM'); } catch {} };
    s.resume = () => {
      s.rotating = false;
      attempt = 0;
      setTimeout(start, L.ROTATE_GAP_MS);
    };
    start();
    return { close() { s.closed = true; streams.delete(s); try { s.child?.kill('SIGTERM'); } catch {} } };
  }

  const target = (to = defaultTo) => {
    const t = typeof to === 'function' ? to() : to;
    if (t && typeof t.chat_id === 'string' && t.chat_id) return ['--chat-id', t.chat_id];
    if (t && typeof t.open_id === 'string' && t.open_id) return ['--user-id', t.open_id];
    throw new LarkError('no recipient named for this send');
  };

  // A daemon's stop ends its event bus too (the bus otherwise outlives its last consumer by 30
  // seconds, and a Ctrl-C left it running). `event stop --app-id`, `--force` only if that fails.
  async function stopBusNow() {
    let tok = null;
    try { tok = await token(); } catch {}
    let code = await stopBus(tok, false);
    if (code !== 0) code = await stopBus(tok, true);
    log('lark.bus-stop', { code, why: 'stop' });
    return code;
  }

  return {
    token,
    call,
    consume,
    rotateAll,
    stopBus: stopBusNow,
    onOutage(down, up) { outageHooks.down = down; outageHooks.up = up; },

    async send(markdown, { idempotencyKey, to } = {}) {
      const out = await call(['im', '+messages-send', ...target(to), '--markdown', argSafe(larkMarkdownFix(revealLinks(neutraliseImageLinks(markdown)))),
        ...(idempotencyKey ? ['--idempotency-key', shortKey(idempotencyKey)] : [])]);
      const id = findKey(out, 'message_id');
      if (!id) throw new LarkError('the send returned no message_id');
      return id;
    },

    // A send is done only when it reads back (exit 0 and ok:true prove nothing).
    async sendAndReadBack(markdown, opts = {}) {
      const id = await this.send(markdown, opts);
      const back = await this.mget([id]);
      if (!back.some((m) => m.message_id === id)) throw new LarkError(`message ${id} did not read back`);
      return id;
    },

    // A file or image to him, as the bot (the model has no messaging path of its own).
    // lark-cli takes only a cwd-relative path, so the call runs in the file's own folder.
    async sendFile(dir, name, { image = false, idempotencyKey, to } = {}) {
      const out = await call(['im', '+messages-send', ...target(to), image ? '--image' : '--file', `./${name}`,
        ...(idempotencyKey ? ['--idempotency-key', shortKey(idempotencyKey)] : [])], { cwd: dir, timeoutMs: 5 * 60_000 });
      const id = findKey(out, 'message_id');
      if (!id) throw new LarkError('the file send returned no message_id');
      return id;
    },

    async react(messageId, emoji = 'GLANCE') {
      await call(['im', 'reactions', 'create', '--message-id', messageId, '--data', JSON.stringify({ reaction_type: { emoji_type: emoji } })]);
    },

    async sendCard(card, { idempotencyKey, to } = {}) {
      const recipient = target(to);
      const created = await call(apiArgs('POST', '/open-apis/cardkit/v1/cards', { data: { type: 'card_json', data: JSON.stringify(renderCard(card)) } }));
      const cardId = findKey(created, 'card_id');
      if (!cardId) throw new LarkError('card create returned no card_id');
      const sent = await call(['im', '+messages-send', ...recipient, '--msg-type', 'interactive',
        '--content', JSON.stringify({ type: 'card', data: { card_id: cardId } }),
        ...(idempotencyKey ? ['--idempotency-key', shortKey(idempotencyKey)] : [])]);
      const messageId = findKey(sent, 'message_id');
      if (!messageId) throw new LarkError('card send returned no message_id');
      return { cardId, messageId };
    },

    async updateCard(cardId, card, sequence) {
      await call(apiArgs('PUT', `/open-apis/cardkit/v1/cards/${cardId}`, { data: { card: { type: 'card_json', data: JSON.stringify(renderCard(card)) }, sequence } }));
    },

    async mget(ids) {
      if (!ids.length) return [];
      const out = await call(['im', '+messages-mget', '--message-ids', ids.join(','), '--no-reactions']);
      return messagesIn(out);
    },

    async listSince(startMs, { to } = {}) {
      const out = await call(['im', '+chat-messages-list', ...target(to), '--start', new Date(startMs).toISOString(),
        '--order', 'asc', '--page-all', '--no-reactions']);
      return messagesIn(out);
    },

    // One chat's messages since startMs, newest first, through the raw list (GET /open-apis/im/v1/messages,
    // the fallback lark-cli's own +chat-messages-list reference names). Its items carry what a reader must
    // judge before it keeps anything: parent_id and root_id, mentions with their ids, sender.sender_type,
    // create_time in ms and the raw content (+chat-messages-list renders text and documents no parent_id).
    // At most `pages` pages of 50: newest first, so a cap drops the oldest, never the newest. capped: the
    // cap was reached (some older ones were not read).
    async listChat(chatId, startMs, { pages = 40 } = {}) {
      const out = await call([...apiArgs('GET', '/open-apis/im/v1/messages', { params: {
        container_id_type: 'chat', container_id: chatId, start_time: String(Math.floor(startMs / 1000)),
        sort_type: 'ByCreateTimeDesc', page_size: 50 } }), '--page-all', '--page-limit', String(pages)]);
      const list = messagesIn(out).filter((m) => !m.upper_message_id);
      return { list, capped: list.length >= pages * 50 };
    },

    async download(messageId, fileKey, type, outName, inboxDir) {
      await call(['im', '+messages-resources-download', '--message-id', messageId, '--file-key', fileKey,
        '--type', type, '--output', outName], { cwd: inboxDir, timeoutMs: 5 * 60_000 });
    },
  };
}

function postJson(url, body) {
  return new Promise((resolve, reject) => {
    const data = JSON.stringify(body);
    const req = request(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) }, timeout: 30_000 }, (res) => {
      let buf = '';
      res.on('data', (c) => { buf += c; });
      res.on('end', () => {
        if (res.statusCode === 429) return reject(new LarkError('token request rate limited', { rateLimited: true, code: 429 }));
        try { resolve(JSON.parse(buf)); } catch { reject(new LarkError(`token request answered HTTP ${res.statusCode}`)); }
      });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', (e) => reject(new LarkError(`token request failed (${e.code || e.message})`)));
    req.end(data);
  });
}

// Every message object in a lark-cli answer, whatever the envelope (data.messages, data.items,
// nested lists): anything with a message_id string.
export function messagesIn(obj) {
  const out = [];
  const seen = new Set();
  const walk = (o) => {
    if (Array.isArray(o)) { o.forEach(walk); return; }
    if (!o || typeof o !== 'object') return;
    if (typeof o.message_id === 'string' && !seen.has(o.message_id)) { seen.add(o.message_id); out.push(o); }
    for (const v of Object.values(o)) if (v && typeof v === 'object') walk(v);
  };
  walk(obj);
  return out;
}

export function findErrorReport(text) {
  if (typeof text !== 'string' || !text.includes('{')) return null;
  let found = null;
  for (let i = text.indexOf('{'); i >= 0; i = text.indexOf('{', i + 1)) {
    let depth = 0; let inStr = false; let end = -1;
    for (let j = i; j < text.length; j++) {
      const c = text[j];
      if (inStr) { if (c === '\\') j++; else if (c === '"') inStr = false; }
      else if (c === '"') inStr = true;
      else if (c === '{') depth++;
      else if (c === '}' && --depth === 0) { end = j; break; }
    }
    if (end < 0) continue;
    try {
      const obj = JSON.parse(text.slice(i, end + 1));
      // `ok: false` when lark-cli prints it; the auth envelope of 1.0.97 carries only `error`.
      if (obj && obj.ok !== true && obj.error && typeof obj.error === 'object') { found = obj.error; i = end; }
    } catch {}
  }
  return found;
}

export function findKey(obj, key) {
  if (!obj || typeof obj !== 'object') return undefined;
  if (typeof obj[key] === 'string') return obj[key];
  for (const v of Object.values(obj)) {
    const hit = findKey(v, key);
    if (hit) return hit;
  }
  return undefined;
}

function shortKey(key) {
  if (key.length <= 50) return key;
  let h = 0;
  for (const ch of key) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return `${key.slice(0, 38)}-${h.toString(16)}`;
}

// lark-cli reads `--markdown @name` as a file and `--markdown -` as stdin. A reply that starts
// with either must be sent as text, so it gets a zero-width space in front.
export function argSafe(text) {
  return typeof text === 'string' && /^[@-]/.test(text) ? `\u200B${text}` : text;
}

// Card 2.0 JSON. `template` colours the header: orange waits, blue runs, green done,
// grey not done, red failed (the card changes colour once pressed).
// `extra`: more Card 2.0 elements (a form, a collapsible panel, an image), placed between the body
// and the buttons, as given: the caller builds them and neutralises any text it puts in them.
export function renderCard({ title, markdown, buttons = [], template = 'orange', extra = [] }) {
  const elements = [{ tag: 'markdown', element_id: 'body', content: revealLinks(neutraliseImageLinks(markdown || ' ')) }];
  for (const el of extra) elements.push(el);
  if (buttons.length) {
    elements.push({
      tag: 'column_set',
      columns: buttons.map((b) => ({
        tag: 'column', width: 'auto',
        elements: [{ tag: 'button', text: { tag: 'plain_text', content: b.text }, type: b.type || 'default',
          behaviors: [{ type: 'callback', value: b.value }] }],
      })),
    });
  }
  return {
    schema: '2.0',
    config: { update_multi: true },
    header: { title: { tag: 'plain_text', content: title }, template },
    body: { elements },
  };
}

// Images in markdown become plain text, so nothing downstream fetches a URL the model chose.
export function neutraliseImageLinks(text) {
  if (typeof text !== 'string' || !text) return text;
  const label = (alt) => `[image: ${String(alt).replace(/[[\]]/g, '').trim() || 'no description'}]`;
  return text
    .replace(/!\[([^\]]*)\]\(([^)]*)\)/g, (_, alt, url) => `${label(alt)} \`${String(url).replace(/`/g, '')}\``)
    .replace(/<img\b[^>]*>/gi, '[image]')
    .replace(/!\[/g, '! [');
}

// Every link shows its full address: `[words](address)` becomes `words (address)`,
// and an HTML link the same, outside code blocks, so the words on a link can never hide where it
// goes. A bare address Lark links by itself, already in full. Display only.
export function revealLinks(text) {
  if (typeof text !== 'string' || !text) return text;
  let inFence = false;
  return text.split('\n').map((line) => {
    if (/^\s*(```|~~~)/.test(line)) { inFence = !inFence; return line; }
    if (inFence) return line;
    return line
      .replace(/\[([^\]\n]*)\]\(\s*<?([^)\s>]*)>?(?:\s+"[^"]*")?\s*\)/g, (_, label, url) => {
        const l = String(label).trim();
        return !l || l === url ? url : `${l} (${url})`;
      })
      .replace(/<a\b[^>]*\bhref\s*=\s*["']?([^"'\s>]*)["']?[^>]*>([\s\S]*?)<\/a>/gi, (_, url, label) => {
        const l = String(label).replace(/<[^>]*>/g, '').trim();
        return !l || l === url ? url : `${l} (${url})`;
      });
  }).join('\n');
}

// Lark's renderer (lark lessons §15): a bold that opens right after a CJK character does not
// render, and blank lines collapse. Deterministic, so it lives here, not in a prompt.
export function larkMarkdownFix(text) {
  if (typeof text !== 'string') return text;
  let inFence = false;
  return text.split('\n').map((line) => {
    if (/^\s*(```|~~~)/.test(line)) { inFence = !inFence; return line; }
    if (inFence) return line;
    if (line.trim() === '') return '​';
    let n = 0;
    return line.replace(/\*\*/g, (m, off) => {
      n++;
      if (n % 2 === 1 && off > 0 && /[^\s(（「『【]/.test(line[off - 1])) return ' **';
      return m;
    });
  }).join('\n');
}
