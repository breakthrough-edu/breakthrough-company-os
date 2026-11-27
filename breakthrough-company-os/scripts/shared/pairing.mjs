// A person's own Base login on a machine's app, made by the daemon itself. The
// Watcher's `watcher.py pair` does the same at the computer, with
// someone sitting there; a Gate bot lives on the company computer where nobody sits, so the daemon
// sends the person a card with the sign-in link and finishes the device flow itself. watcher.py is
// unchanged and keeps its own Python copy.
//
// Each person gets a lark-cli folder of their own under the machine's home (logins/<slug>/, 0700,
// marked so removal only ever clears a folder this module made), holding one profile `<prefix>-<slug>`
// on the machine's app. The App Secret goes from the caller straight into lark-cli's stdin (`profile
// add --app-secret-stdin`): never on a command line, never in a file, never logged.
//
// After the person agrees on their phone, three checks, each failing closed (the login is removed):
// the granted scopes are exactly the machine's list plus Lark's own two (Lark remembers
// every scope a person ever granted the app); the login's own open_id is the person the link was sent
// to (a forwarded link would pair someone else); and the caller's own check that the person is still
// allowed (for a Gate bot, Active on the Staff Roster).
//
//   createPairing({ cfg, paths, log, prefix, scopes, larkOwn, mark })
//     fresh(slug), addProfile(slug, secret), start(slug) -> { url, device }, finish(slug, device, { timeoutMs })
//     status(slug) -> { scopes, open_id }, problem(status, expectOpenId) -> null | { code, why }
//     touch(slug) -> bool (a verified call as the person: the daily keep-alive), remove(slug), has(slug)

import { execFile } from 'node:child_process';
import { mkdirSync, writeFileSync, existsSync, rmSync, lstatSync, chmodSync } from 'node:fs';
import { join } from 'node:path';
import { personEnv, loginDir, loginIdOf, profileFor, extraScopesOf } from './person-base.mjs';

export class PairError extends Error {
  constructor(message, code = 'other') { super(message); this.code = code; }
}

const parse = (text) => {
  const s = String(text || '').trim();
  const i = s.indexOf('{');
  if (i < 0) return null;
  try { const o = JSON.parse(s.slice(i)); return o && typeof o === 'object' ? o : null; } catch { return null; }
};

const findStr = (o, re) => {
  if (!o || typeof o !== 'object') return null;
  for (const [k, v] of Object.entries(o)) if (typeof v === 'string' && v && re.test(k)) return v;
  for (const v of Object.values(o)) { const h = v && typeof v === 'object' ? findStr(v, re) : null; if (h) return h; }
  return null;
};

// The scopes an `auth status --json` answer says the login holds, whatever its shape: a list under
// scope/scopes/granted_scopes, or one space-separated string. null when it names none.
export function grantedScopes(obj) {
  const found = [];
  const walk = (o) => {
    if (Array.isArray(o)) { o.forEach(walk); return; }
    if (!o || typeof o !== 'object') return;
    for (const [k, v] of Object.entries(o)) {
      if (/^(scope|scopes|granted_scopes)$/.test(k)) {
        if (typeof v === 'string') found.push(...v.split(/[\s,]+/).filter(Boolean));
        else if (Array.isArray(v)) found.push(...v.filter((x) => typeof x === 'string'));
      } else walk(v);
    }
  };
  walk(obj);
  return found.length ? [...new Set(found)] : null;
}

export function createPairing({ cfg, paths, log = () => {}, prefix, scopes, larkOwn = [], mark = '.breakthrough-login' }) {
  if (!prefix || !Array.isArray(scopes) || !scopes.length) throw new TypeError('pairing: prefix and scopes are required');
  const profileOf = (slug) => profileFor(prefix, slug);
  const dirOf = (slug) => loginDir(paths, slug);

  function run(slug, args, { stdin = null, timeoutMs = 60_000 } = {}) {
    return new Promise((resolve) => {
      const child = execFile(cfg.lark_bin, args, { env: personEnv(cfg, paths, slug), timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024 },
        (err, stdout, stderr) => resolve({ code: err ? (typeof err.code === 'number' ? err.code : -1) : 0, timedOut: Boolean(err?.killed), obj: parse(stdout) || parse(stderr) }));
      child.stdin?.on('error', () => {});
      if (stdin !== null) child.stdin.end(stdin); else child.stdin?.end();
    });
  }

  const ours = (slug) => {
    const d = dirOf(slug);
    try { return !lstatSync(d).isSymbolicLink() && existsSync(join(d, mark)); } catch { return false; }
  };

  return {
    profileOf,
    has: (slug) => ours(slug),

    // A folder this module made, cleared (never a symlink, never a folder without the mark).
    remove(slug) {
      if (!ours(slug)) return false;
      rmSync(dirOf(slug), { recursive: true, force: true });
      log('pair.removed', { person: slug });
      return true;
    },

    fresh(slug) {
      this.remove(slug);
      const d = dirOf(slug);
      mkdirSync(d, { recursive: true, mode: 0o700 });
      try { chmodSync(d, 0o700); } catch {}
      writeFileSync(join(d, mark), `lark-cli's folder for ${slug}'s Base login on this machine's app. Removing the person clears it.\n`, { mode: 0o600 });
    },

    async addProfile(slug, secret) {
      if (!secret) throw new PairError('no App Secret to give lark-cli', 'secret');
      const r = await run(slug, ['profile', 'add', '--name', profileOf(slug), '--app-id', cfg.app_id, '--app-secret-stdin', '--brand', 'lark'], { stdin: secret });
      if (r.code !== 0 || r.obj?.ok === false) throw new PairError(`lark-cli could not add the profile (${r.obj?.error?.type ?? r.obj?.error?.code ?? `exit ${r.code}`})`, 'profile');
      log('pair.profile', { person: slug });
    },

    async start(slug) {
      const r = await run(slug, ['auth', 'login', '--profile', profileOf(slug), '--scope', scopes.join(' '), '--no-wait', '--json']);
      const url = findStr(r.obj, /^verification_ur[il](_complete)?$/);
      const device = findStr(r.obj, /^device_code$/);
      if (r.code !== 0 || !url || !device) throw new PairError('lark-cli did not start the sign-in', 'start');
      log('pair.started', { person: slug });
      return { url, device };
    },

    // Waits for the person to agree (lark-cli polls). Returns the login's status.
    async finish(slug, device, { timeoutMs = 10 * 60_000 } = {}) {
      const r = await run(slug, ['auth', 'login', '--profile', profileOf(slug), '--device-code', device, '--json'], { timeoutMs });
      if (r.code !== 0) throw new PairError(r.timedOut ? 'the sign-in was not finished in time' : 'the sign-in was not finished', 'unfinished');
      return this.status(slug);
    },

    async status(slug) {
      const r = await run(slug, ['auth', 'status', '--json', '--profile', profileOf(slug)]);
      if (r.code !== 0 || !r.obj) throw new PairError('the login could not be read', 'status');
      return { scopes: grantedScopes(r.obj), open_id: loginIdOf(r.obj) };
    },

    // null when the login holds exactly the machine's scopes (and Lark's own two) and is the person
    // the link was sent to.
    problem(st, expectOpenId) {
      if (!st?.scopes) return { code: 'scopes', why: 'lark-cli did not say which permissions the login holds' };
      const extra = extraScopesOf(st.scopes, scopes, larkOwn);
      if (extra.length) return { code: 'extra', why: `the login holds more than this machine asks for: ${extra.sort().join(' ')}`, extra };
      const lack = scopes.filter((s) => !st.scopes.includes(s));
      if (lack.length) return { code: 'lack', why: `the login lacks ${lack.join(' ')}` };
      if (!st.open_id) return { code: 'no-id', why: 'lark-cli did not say whose login it is' };
      if (expectOpenId && st.open_id !== expectOpenId) return { code: 'other-person', why: 'the login is someone else\'s account' };
      return null;
    },

    // The daily keep-alive: a verified call made as the person, so the refresh token is used before
    // seven idle days end it (whether Lark rolls it over on use is not established: a known limitation).
    async touch(slug) {
      if (!ours(slug)) return false;
      const r = await run(slug, ['auth', 'status', '--json', '--verify', '--profile', profileOf(slug)]);
      const u = r.obj?.identities?.user;
      return r.code === 0 && Boolean(u) && u.available !== false && !/expired|invalid|revoked/i.test(String(u.tokenStatus || ''));
    },
  };
}
