// Runs a pressed card's command and reads it back.
//
// The program runs the command, never the model: `/bin/zsh -f -c <command>` (`-f`: none of his
// startup files, so a planted `~/.zshenv` does not ride along on a press), byte for byte as
// the card showed it, in the folder the gate recorded, with the same clean env the model had (so a
// lark-cli call is the owner's own login, exactly as when the model tried it), 10-minute cap,
// the whole process group killed on the cap.
//
// Then the read-back, by kind, where the factory knows how. exit 0 and ok:true prove nothing
// (a watcher that trusts exit 0 misses real failures). Where no read-back exists the result says so plainly
// and carries the output, never a fake check.

import { spawn, execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve as resolvePath } from 'node:path';

export const EXEC_LIMITS = { CAP_MS: 10 * 60_000, OUTPUT_BYTES: 64 * 1024, READBACK_MS: 60_000 };

// A plain word split: quotes respected, no expansion. Returns null when the command uses
// anything that makes its effect depend on the shell (operators, substitution, globs,
// redirection, variables), because then the program cannot know what to read back.
export function simpleWords(cmd) {
  if (typeof cmd !== 'string' || /\n/.test(cmd.trim())) return null;
  const words = [];
  let w = ''; let inS = false; let inD = false; let has = false;
  for (let i = 0; i < cmd.length; i++) {
    const c = cmd[i];
    if (inS) { if (c === "'") inS = false; else w += c; continue; }
    if (inD) {
      if (c === '"') { inD = false; continue; }
      if (c === '$' || c === '`') return null;
      if (c === '\\' && i + 1 < cmd.length) { w += cmd[++i]; continue; }
      w += c; continue;
    }
    if (c === "'") { inS = true; has = true; continue; }
    if (c === '"') { inD = true; has = true; continue; }
    if (/\s/.test(c)) { if (has || w) words.push(w); w = ''; has = false; continue; }
    if (/[;&|<>$`*?[\](){}!]/.test(c)) return null;
    if (c === '\\' && i + 1 < cmd.length) { w += cmd[++i]; has = true; continue; }
    w += c;
  }
  if (inS || inD) return null;
  if (has || w) words.push(w);
  return words;
}

const flag = (words, name) => {
  const out = [];
  words.forEach((w, i) => {
    if (w === name && i + 1 < words.length) out.push(words[i + 1]);
    else if (w.startsWith(`${name}=`)) out.push(w.slice(name.length + 1));
  });
  return out;
};
const isLark = (w) => w === 'lark-cli' || w.endsWith('/lark-cli');
const larkPassThrough = (words) => [...flag(words, '--profile').slice(0, 1).flatMap((p) => ['--profile', p]), ...flag(words, '--as').slice(0, 1).flatMap((a) => ['--as', a])];

// Which read-back applies to this command, or null. Pure, so the accept script can test it.
export function readBackPlan(command, cwd, home) {
  const words = simpleWords(command);
  if (!words || !words.length) return null;
  const [first, ...rest] = words;
  if (isLark(first)) {
    if (rest[0] === 'im' && ['+messages-send', '+messages-reply'].includes(rest[1])) return { kind: 'lark-send', pass: larkPassThrough(words) };
    if (rest[0] === 'base' && rest[1] === '+record-delete') {
      const base = flag(words, '--base-token')[0]; const table = flag(words, '--table-id')[0]; const records = flag(words, '--record-id');
      if (base && table && records.length) return { kind: 'lark-record-delete', base, table, records, pass: larkPassThrough(words) };
    }
    return null;
  }
  if (['rm', 'rmdir', 'unlink', 'trash'].includes(first.split('/').pop())) {
    let opts = true;
    const paths = [];
    for (const w of rest) {
      if (opts && w === '--') { opts = false; continue; }
      if (opts && w.startsWith('-')) continue;
      paths.push(w);
    }
    if (!paths.length) return null;
    const abs = paths.map((p) => resolvePath(cwd || '/', p.replace(/^~(?=\/|$)/, home)));
    return { kind: 'paths-gone', paths: abs };
  }
  if (first === 'git') {
    let i = 0; let dir = cwd;
    if (rest[0] === '-C' && rest[1]) { dir = resolvePath(cwd || '/', rest[1].replace(/^~(?=\/|$)/, home)); i = 2; }
    if (rest[i] === 'push') {
      const args = rest.slice(i + 1).filter((a) => !a.startsWith('-'));
      if (args.length <= 2 && !rest.slice(i + 1).some((a) => /^(--delete|-d|--tags|--all|--mirror)$/.test(a))) {
        return { kind: 'git-push', dir, remote: args[0] || null, ref: args[1] || null };
      }
    }
  }
  return null;
}

// The read-back's words follow the owner's language (live fix 3, 3): they land on his card.
export const READ_SCOPES = ['im:message.p2p_msg:get_as_user', 'im:message.group_msg:get_as_user', 'im:message.reactions:read'];
const RB = {
  zh: {
    pathsLeft: (l, n) => `${n} 个路径里还有 ${l} 个在`, pathsGone: (n) => `${n} 个路径都已经不在了`,
    noId: '发送没有印出 message_id, 没法查', msgOk: (id) => `讯息 ${id} 读回来了`, msgNo: (id) => `讯息 ${id} 读不回来`,
    noScope: (id) => `已发出 (exit 0, 讯息 ${id}), 但这个登入没有读讯息的权限, 所以没法核对。缺的权限: ${READ_SCOPES.join(', ')}`,
    recTimeout: '查记录超时了', recLeft: (n) => `还查得到 ${n} 条记录`, recGone: (n) => `${n} 条记录都查不到了`,
    noCommit: '读不到本地的 commit', pushOk: (r, s) => `${r} 上有 commit ${s}`, pushNo: (r, s) => `${r} 上没有 commit ${s}`,
    rbFailed: (e) => `读回来这一步本身出错 (${e})`,
  },
  en: {
    pathsLeft: (l, n) => `${l} of ${n} path(s) still there`, pathsGone: (n) => `all ${n} path(s) are gone`,
    noId: 'the send printed no message_id to look for', msgOk: (id) => `message ${id} reads back`, msgNo: (id) => `message ${id} did not read back`,
    noScope: (id) => `sent (exit 0, message ${id}), but this login cannot read messages back, so it is not verified. Missing scopes: ${READ_SCOPES.join(', ')}`,
    recTimeout: 'the record lookup timed out', recLeft: (n) => `${n} record(s) still found`, recGone: (n) => `${n} record(s) no longer found`,
    noCommit: 'could not read the local commit', pushOk: (r, s) => `${r} has commit ${s}`, pushNo: (r, s) => `${r} does not show commit ${s}`,
    rbFailed: (e) => `the read-back failed (${e})`,
  },
};
// lark-cli refusing for lack of permission (a scope not granted, or no access at all), as
// opposed to the message not being there. 1.0.97 says `missing_scope`; the codes are Lark's.
const NO_PERMISSION = /missing_scope|missing scope|permission[_ ]denied|no permission|unauthori[sz]ed|forbidden|access denied|insufficient|99991672|99991679|230027/i;

function run(file, args, { cwd, env, timeoutMs }) {
  return new Promise((resolve) => {
    execFile(file, args, { cwd, env, timeout: timeoutMs, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) => {
      resolve({ code: err ? (typeof err.code === 'number' ? err.code : -1) : 0, stdout: String(stdout), stderr: String(stderr), timedOut: Boolean(err?.killed) });
    });
  });
}

// { ok, detail } when a read-back ran; null when none applies. `unreadable: true` (with ok false)
// when the send went out but this login may not read it back: not verified, and not "not found".
export async function readBack(plan, { stdout, env, cwd, larkBin, lang = 'en' }) {
  if (!plan) return null;
  const t = RB[lang] || RB.en;
  const R = EXEC_LIMITS.READBACK_MS;
  if (plan.kind === 'paths-gone') {
    const left = plan.paths.filter((p) => existsSync(p));
    return left.length ? { ok: false, detail: t.pathsLeft(left.length, plan.paths.length) } : { ok: true, detail: t.pathsGone(plan.paths.length) };
  }
  if (plan.kind === 'lark-send') {
    const id = (String(stdout).match(/"message_id"\s*:\s*"(om_[\w-]+)"/) || [])[1];
    if (!id) return { ok: false, detail: t.noId };
    const r = await run(larkBin, ['im', '+messages-mget', '--message-ids', id, '--no-reactions', ...plan.pass], { cwd, env, timeoutMs: R });
    if (r.code === 0 && r.stdout.includes(id)) return { ok: true, detail: t.msgOk(id) };
    if (!r.timedOut && NO_PERMISSION.test(r.stdout + r.stderr)) return { ok: false, unreadable: true, messageId: id, detail: t.noScope(id) };
    return { ok: false, detail: t.msgNo(id) };
  }
  if (plan.kind === 'lark-record-delete') {
    const r = await run(larkBin, ['base', '+record-get', '--base-token', plan.base, '--table-id', plan.table,
      ...plan.records.flatMap((id) => ['--record-id', id]), '--format', 'json', ...plan.pass], { cwd, env, timeoutMs: R });
    const still = plan.records.filter((id) => r.code === 0 && r.stdout.includes(`"${id}"`));
    if (r.timedOut) return { ok: false, detail: t.recTimeout };
    return still.length ? { ok: false, detail: t.recLeft(still.length) } : { ok: true, detail: t.recGone(plan.records.length) };
  }
  if (plan.kind === 'git-push') {
    const head = await run('git', ['-C', plan.dir, 'rev-parse', plan.ref ? `${plan.ref}^{commit}` : 'HEAD'], { cwd, env, timeoutMs: R });
    const sha = head.stdout.trim();
    if (head.code !== 0 || !/^[0-9a-f]{40}$/.test(sha)) return { ok: false, detail: t.noCommit };
    const remote = plan.remote || 'origin';
    const ls = await run('git', ['-C', plan.dir, 'ls-remote', remote], { cwd, env, timeoutMs: R });
    return ls.code === 0 && ls.stdout.includes(sha) ? { ok: true, detail: t.pushOk(remote, sha.slice(0, 10)) } : { ok: false, detail: t.pushNo(remote, sha.slice(0, 10)) };
  }
  return null;
}

// Run one pressed command. Resolves { code, output, timedOut, readBack } and never rejects.
export function execute({ command, cwd, env, home, larkBin, lang = 'en', capMs = EXEC_LIMITS.CAP_MS }) {
  return new Promise((resolve) => {
    // A relative path means something else in another folder, so a missing folder is a
    // refusal, never a fallback to home.
    if (!cwd || !existsSync(cwd)) {
      resolve({ code: null, output: '', timedOut: false, readBack: null, refused: `the folder it was meant to run in (${cwd || 'none recorded'}) is not there` });
      return;
    }
    const dir = cwd;
    let output = '';
    let timedOut = false;
    const child = spawn('/bin/zsh', ['-f', '-c', command], { cwd: dir, env, detached: true, stdio: ['ignore', 'pipe', 'pipe'] });
    const take = (c) => { if (output.length < EXEC_LIMITS.OUTPUT_BYTES) output += c; };
    child.stdout.on('data', take);
    child.stderr.on('data', take);
    const cap = setTimeout(() => {
      timedOut = true;
      try { process.kill(-child.pid, 'SIGKILL'); } catch { try { child.kill('SIGKILL'); } catch {} }
    }, capMs);
    child.on('error', (err) => { output += `\n${err.code || err.message}`; });
    child.on('close', async (code) => {
      clearTimeout(cap);
      let rb = null;
      if (!timedOut && code === 0) {
        try { rb = await readBack(readBackPlan(command, dir, home), { stdout: output, env, cwd: dir, larkBin, lang }); } catch (err) { rb = { ok: false, detail: (RB[lang] || RB.en).rbFailed(err.code || err.name) }; }
      }
      resolve({ code: timedOut ? null : code, output, timedOut, readBack: rb, refused: null });
    });
  });
}
