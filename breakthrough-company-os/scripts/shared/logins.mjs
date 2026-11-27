// The two logins that can break (Plan U38 (3), U39 E14, E15; shared since U40 (6)).
//
// A daemon's own app identity never expires (Secret in the Keychain, tenant token renewed by
// the daemon), so it can always tell him. What breaks is this computer's Claude login and a
// person's lark-cli login (refresh token, 7 days unused): cfg.owner_lark_profile names it, in the
// env the caller passes. The words that tell him are each daemon's own.
//
// Before every message: a local, cheap check. On failure, and once a day: the real probe, in
// the same clean env a run gets (USER and SHELL present: without them claude falsely reports
// an expired login). Only a real probe that fails twice, a minute apart, counts as expired.
//
// The route (Plan Q0, build step 12a). Switch off: the local check is `claude auth status`, as
// before. Switch on: `auth status` only knows the subscription, so the local check is that the
// key's Keychain item is there (read without -w: its value never leaves the Keychain), and the
// probe runs with the machine's own settings file, where the helper is. Either way the probe reads
// the route Claude Code came up on (system/init `apiKeySource`) and fails on the wrong one, and on
// the first 401 retry instead of waiting out ten. Its cost goes into the month's file.

import { execFile, spawn } from 'node:child_process';
import { now, sleep } from './util.mjs';
import { checkInit, keyPresent, recordCost, rateLimitReading, recordRateLimit } from './claude-route.mjs';
import { killGroup } from './claude-run.mjs';

function run(bin, args, env, cwd, timeoutMs = 120_000) {
  return new Promise((resolve) => {
    execFile(bin, args, { env, cwd, timeout: timeoutMs, maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
      let json = null;
      try { json = JSON.parse(stdout); } catch {}
      resolve({ code: err ? (typeof err.code === 'number' ? err.code : -1) : 0, json, timedOut: Boolean(err?.killed), stderr: String(stderr).slice(0, 2000) });
    });
  });
}

// One probe run, read as a stream: false on the wrong route (stopped at init, before the model),
// on a 401 retry, on an error result, or with no result inside the time limit.
function probeRun(bin, args, { env, cwd, route, log, timeoutMs }) {
  return new Promise((resolve) => {
    let child;
    try { child = spawn(bin, args, { env, cwd, detached: true, stdio: ['ignore', 'pipe', 'pipe'] }); } catch { resolve(false); return; }
    let buf = '';
    let sawInit = false;
    let answer = null;
    let settled = false;
    const finish = (ok, kill) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (kill) killGroup(child);
      resolve(ok);
    };
    const timer = setTimeout(() => finish(false, true), timeoutMs);
    child.on('error', () => finish(false, false));
    child.stderr.on('data', () => {});
    child.stdout.on('data', (chunk) => {
      buf += chunk;
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        let ev;
        try { ev = JSON.parse(line); } catch { continue; }
        if (ev.type === 'rate_limit_event') {
          // Plan Q8 (re-ruled 2026-11-23): the probe's own usage reading, kept like any run's.
          if (route) recordRateLimit(route, rateLimitReading(ev));
        } else if (ev.type === 'system' && ev.subtype === 'init') {
          sawInit = true;
          const wrong = route ? checkInit(ev, route) : null;
          if (wrong) { log('login.route-mismatch', { want: wrong.want, got: String(wrong.got) }); finish(false, true); return; }
        } else if (ev.type === 'system' && ev.subtype === 'api_retry' && (ev.error_status === 401 || ev.error === 'authentication_failed')) {
          log('login.key-refused', { status: ev.error_status ?? null });
          finish(false, true);
          return;
        } else if (ev.type === 'result') {
          answer = ev;
          if (route) recordCost(route, { by: 'probe', usd: typeof ev.total_cost_usd === 'number' ? ev.total_cost_usd : null });
        }
      }
    });
    child.on('close', (code) => {
      // No init event: the route was never named, so it is not trusted (the switch fails closed).
      if (route && !sawInit) log('login.route-unverified', {});
      finish(code === 0 && Boolean(answer) && answer.is_error === false && (!route || sawInit), false);
    });
  });
}

// route: () => readRoute(home), asked fresh on every check (the switch may change while the
// daemon runs); settingsFile: the machine's own settings, where the helper is when it is on.
export function createLogins({ cfg, env, cwd, log, probeGapMs = 60_000, route = null, settingsFile = null }) {
  const larkArgs = cfg.owner_lark_profile ? ['--profile', cfg.owner_lark_profile] : [];
  const larkBin = cfg.owner_lark_bin || cfg.lark_bin;
  const routeNow = () => (typeof route === 'function' ? route() : route);

  const claudeLocal = async () => {
    const r = routeNow();
    if (r?.apiKey) return keyPresent({ securityBin: cfg.security_bin, env });
    const a = await run(cfg.claude_bin, ['auth', 'status', '--json'], env, cwd, 30_000);
    return a.code === 0 && a.json?.loggedIn === true;
  };
  const claudeProbe = async () => {
    const r = routeNow();
    if (r?.unreadable) return false;
    const args = ['-p', 'Reply with the single word OK.', '--output-format', 'stream-json', '--verbose',
      '--strict-mcp-config', '--setting-sources', 'user', '--tools', 'Read', '--max-turns', '1'];
    if (r?.apiKey && settingsFile) args.push('--settings', settingsFile);
    return probeRun(cfg.claude_bin, args, { env, cwd, route: r, log, timeoutMs: 120_000 });
  };
  const larkLocal = async () => {
    const r = await run(larkBin, ['auth', 'status', '--json', ...larkArgs], env, cwd, 30_000);
    const u = r.json?.identities?.user;
    if (r.code !== 0 || !u || u.available === false) return false;
    const exp = Date.parse(u.refreshExpiresAt || u.refresh_expires_at || '');
    return Number.isFinite(exp) ? exp > now() : !/expired|invalid/i.test(String(u.tokenStatus || ''));
  };
  // The real probe. It is also the daily refresh: a verified call made as him, so the refresh
  // token is used before seven idle days kill it (whether it rolls is on the live list).
  const larkProbe = async () => {
    const r = await run(larkBin, ['auth', 'status', '--json', '--verify', ...larkArgs], env, cwd, 60_000);
    const u = r.json?.identities?.user;
    return r.code === 0 && Boolean(u) && u.available !== false && !/expired|invalid|revoked/i.test(String(u.tokenStatus || ''));
  };

  // Twice, a minute apart, before saying expired.
  async function confirmed(probe, which) {
    if (await probe()) return true;
    log('login.probe-failed', { which, attempt: 1 });
    await sleep(probeGapMs);
    if (await probe()) { log('login.false-alarm', { which }); return true; }
    log('login.expired', { which });
    return false;
  }

  return {
    // { ok } for Claude: local first, the real probe only when the local one fails.
    async claude({ force = false } = {}) {
      if (!force && await claudeLocal()) return true;
      return confirmed(claudeProbe, 'claude');
    },
    async lark({ force = false } = {}) {
      if (!force && await larkLocal()) return true;
      return confirmed(larkProbe, 'lark');
    },
    claudeProbe, larkProbe, claudeLocal, larkLocal,
  };
}
