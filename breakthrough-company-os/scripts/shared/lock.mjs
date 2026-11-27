// One daemon per home: the lock every daemon takes. One helper for the Gate bot, the
// Watcher, the Support bot and the Auditor, never four copies.
//
// A live test found the old lock, {pid, at}, held by any live pid. After an unclean stop the file stays,
// the next boot gives its pid to another process (root's AppleQEMUGuestAgent on a test machine), and a
// kill(pid, 0) that answers EPERM was read as "alive": the new daemon parked for good. Now a lock is
// held only when all of these are true:
//   1. its pid answers kill(pid, 0) without an error: EPERM is another user's process, never ours,
//      and ESRCH is a pid that is gone;
//   2. it was written in this boot: its `at` is not before the computer's boot time (os.uptime),
//      less BOOT_SLACK_MS for a clock set right after the boot;
//   3. where `ps` can say, that pid is node running this same daemon file for this same home.
// Anything else is a stale lock: it is taken over, with one log line saying why.
//
//   takeLock(file, { script, home, log })  -> { ok: true, took: null | why } | { ok: false, pid }
//   lockStale(lock, { script, home })      -> why it is stale, or null when a live daemon holds it
//
// A daemon refused by the lock exits non-zero (it does not park and wait): launchd's KeepAlive, or
// the Auditor's next calendar run, tries again, and by then the other daemon is gone or still holds it.

import { execFileSync } from 'node:child_process';
import { uptime } from 'node:os';
import { basename } from 'node:path';
import { readJson, writeJsonAtomic } from './util.mjs';

export const LOCK = { BOOT_SLACK_MS: 2 * 60_000 };

// When this computer booted, by the real clock (never the tests' RP_CLOCK_FILE: the lock is about
// processes, not about the days a test moves).
export function bootMs() {
  return Date.now() - uptime() * 1000;
}

function pidState(pid) {
  try { process.kill(pid, 0); return 'ours'; } catch (err) { return err.code === 'EPERM' ? 'other-user' : 'gone'; }
}

// The command line of a pid, or null when ps cannot say.
function commandOf(pid) {
  try {
    return execFileSync('/bin/ps', ['-ww', '-o', 'command=', '-p', String(pid)], { encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch (err) {
    // ps exits 1 when the pid is gone; any other failure (no ps) leaves this check out
    return err && err.status === 1 ? '' : null;
  }
}

export function lockStale(lock, { script, home } = {}) {
  const pid = Number(lock?.pid);
  if (!Number.isInteger(pid) || pid <= 0) return 'it names no pid';
  const s = pidState(pid);
  if (s === 'gone') return `pid ${pid} is gone`;
  if (s === 'other-user') return `pid ${pid} belongs to another user's process`;
  const at = Date.parse(lock.at);
  if (!Number.isFinite(at)) return 'it has no start time';
  if (at < bootMs() - LOCK.BOOT_SLACK_MS) return `it was written before this boot (${lock.at})`;
  const cmd = commandOf(pid);
  if (cmd === '') return `pid ${pid} is gone`;
  if (cmd !== null) {
    const words = cmd.split(/\s+/);
    const isNode = /^node/.test(basename(words[0] || ''));
    const same = script && words.some((w) => basename(w) === script) && (!home || cmd.includes(home));
    if (!isNode || !same) return `pid ${pid} is not this daemon`;
  }
  return null;
}

export function takeLock(file, { script, home, log = () => {} } = {}) {
  const held = readJson(file, null);
  let took = null;
  if (held && Number(held.pid) !== process.pid) {
    took = lockStale(held, { script, home });
    if (!took) return { ok: false, pid: Number(held.pid) };
    log('daemon.lock-taken-over', { pid: Number(held.pid) || null, why: took });
  }
  // `at` by the real clock, for the boot comparison above
  writeJsonAtomic(file, { pid: process.pid, at: new Date().toISOString(), script: script || null });
  return { ok: true, took };
}

// A daemon whose home is held by a live daemon of its own kind: one log line, the plain lines on stderr
// (launchd's log), and an exit with `code` (non-zero). It never parks: a parked process is a live one
// that launchd lists as running.
export function lockHeld(log, code, reason) {
  log('daemon.lock-held', { code, reason });
  process.stderr.write(`FAILED: ${reason}. This start stops here; launchd tries again.\nNext: if it keeps saying so, stop the other one first, then let launchd start this one.\n`);
  process.exit(code);
}
