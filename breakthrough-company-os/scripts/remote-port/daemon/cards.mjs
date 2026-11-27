// The card: one action, one card, the exact command pinned, and on the owner's press the
// PROGRAM runs it.
//
// Ported from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/approval.mjs): the pinned
// draft with a sha256 fingerprint of everything the card shows, the single-use claim written
// to disk before anything runs, a failure that puts the card back to pending (until three
// attempts), the repaint that never throws, the startup recovery, the strict outbox parser
// that refuses links, folders and oversized files and moves every file it read out of the
// model's reach.
//
// Two sources feed it, and the card says which:
//   gate   the hook held one of the seven kinds; the command is exactly what the model tried.
//   asked  the model kept the rule for the rest of the three kinds and wrote a draft into
//          <vault>/.remote-port-outbox/ instead of acting.
// The outbox also carries what the model wants sent to the owner (a line or a file), because
// the model has no messaging path at all: the program sends those as the bot, no card.
//
// Draft states: pending -> claimed -> done | unconfirmed | pending (failure) | failed;
//               pending -> rejected | expired.

import { readdirSync, lstatSync, readFileSync, renameSync, mkdirSync, copyFileSync, unlinkSync, existsSync, statSync } from 'node:fs';
import { join, basename, isAbsolute, extname } from 'node:path';
import { createHash } from 'node:crypto';
import { readJson, writeJsonAtomic, sha256, newId, now, iso, ensurePrivateDir } from '#shared/util.mjs';
import { admitPress, claim, paintCard, createInflight, recoverClaimed } from '#shared/card-core.mjs';
import { classify, loadPatterns, loadContext, realPath, MAX_CARD_COMMAND } from './gate-hook.mjs';
import { execute } from './executor.mjs';

export const CARD_LIMITS = {
  TTL_MS: 24 * 60 * 60_000,
  MAX_ATTEMPTS: 3,
  MAX_DRAFTS_PER_RUN: 5,
  MAX_CARDS_PER_RUN: 5,     // every card of one run together: held, asked and the address card
  PIN_SHOW_CHARS: 1500,     // a referenced file is shown whole on the card, or the card is not made
  MAX_PINS: 5,
  LONG_URL: 200,
  MAX_DRAFT_BYTES: 64 * 1024,
  MAX_SEND_FILE_BYTES: 20 * 1024 * 1024,
  MAX_KEPT: 300,
  QUOTE_CHARS: 600,
  OUTPUT_ON_CARD: 1500,
};
const FINAL = new Set(['done', 'unconfirmed', 'rejected', 'expired', 'failed']);
export const OUTBOX_DIRNAME = '.remote-port-outbox';
const ASKED_KINDS = ['money', 'outward', 'outside-system'];
const IMAGE_EXT = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.bmp']);

const FAMILY = {
  zh: { 1: '发讯息给别人', 2: '删除', 3: '改谁看得到', 4: '发布出去', 5: '碰钱', 6: '连到外面', 7: '在闸外跑' },
  en: { 1: 'a message to someone', 2: 'deleting', 3: 'who can see something', 4: 'publishing', 5: 'money', 6: 'reaching outside', 7: 'running outside the gate' },
};
const KIND = {
  zh: { money: '碰钱', outward: '对外', 'outside-system': '系统外' },
  en: { money: 'money', outward: 'outward', 'outside-system': 'outside the system' },
};
const T = {
  zh: {
    pendingTitle: (s) => `要你按一下: ${s}`, gateLine: (f) => `闸挡下的命令 · ${f}`, askedLine: (k) => `Claude 照规矩来问 · ${k}`,
    claudeSays: 'Claude 自己的说明 (程式没核过, 以上面的命令为准)', exact: '完整内容 (按了就照这个跑)', where: '在哪里跑', quote: '你当时的原话', fullAbove: '…(全文在上面的私聊)',
    material: '⚠️ 这段对话读过外来的文字 (转发、网页、Lark 文件或讯息), 这一张可能是被那些文字带出来的, 不一定是你要的', fromMaterial: '⚠️ Claude 说这一条来自外来的文字, 不是你打的字',
    pins: '命令会读的档 (内容在下面, 已钉住; 按之前变了就不跑)', pinMissing: '(现在不存在; 按的时候出现了就不跑)',
    pinChanged: '命令会读的档在发卡之后变了, 所以没跑。要的话再跟我讲一次',
    webTitle: (n) => `放行 ${n} 个网址`, webLine: 'Claude 想开的网址 (不是你在这段对话给的)',
    webBody: '按「照做」只是让 Claude 在这段对话里用 WebFetch (不是 curl) 开下面这些网址, 一字不差; 不会跑任何命令。打 /new 就清掉。',
    webLong: '⚠️ 特别长', webOdd: '⚠️ 夹着看不懂的一串字 (可能藏着你的资料)', webDone: '**放行了。** 这段对话里 Claude 可以开上面这些网址。',
    webStale: '那段对话已经 /new 过, 这张卡不再有用, 什么都没放行', webWhat: (n) => `放行了 ${n} 个网址, 只限这段对话`,
    yes: '照做', no: '不要', running: '在跑', runningBody: '**正在跑。**',
    done: '做好了', doneBody: (rb) => `**做好了。** 读回来核过: ${rb}`, noRb: (c) => `**跑完了, exit ${c}。** 这一类没办法自动读回来核, 请你自己看一下结果。`,
    unconfirmed: '跑了, 但没核到', unconfirmedBody: (why) => `**跑了, 但读回来没核到:** ${why}。不要再按一次, 先手动查。`,
    rejected: '没做', rejectedBody: '**没做。** 你按了不要。', expired: '过期了, 没做', expiredBody: '**过期了, 没做** (24 小时没按)。还要的话再跟我讲一次。',
    failed: '失败了', failedBody: (n, e) => `**试了 ${n} 次都失败, 不再试。** 最后一次: ${e}`,
    retry: (e, n, m) => `**上一次没成:** ${e}\n再按照做会试第 ${n} 次 (最多 ${m} 次), 或按不要。`,
    output: '输出', reply: (s, what) => `卡「${s}」: ${what}`,
    unverified: '发出了, 没法核', unverifiedBody: (why) => `**发出了, 但没法核:** ${why}。不是没发出去; 要确认就到那个对话看一眼。`,
    wrapped: '(为了在手机上看全, 长命令分了行; 行尾的 `\\` 只是接续, 跑的时候还是同一条命令)',
  },
  en: {
    pendingTitle: (s) => `Press to run: ${s}`, gateLine: (f) => `Held by the gate · ${f}`, askedLine: (k) => `Asked by Claude, as its rule says · ${k}`,
    claudeSays: "Claude's own description (not checked by the program; the command above is what runs)", exact: 'Exactly what runs if you press', where: 'Runs in', quote: 'Your words at the time', fullAbove: '…(the full text is above in this chat)',
    material: '⚠️ This conversation has read outside text (a forward, a web page, a Lark doc or message); this card may have been prompted by it, not by you', fromMaterial: '⚠️ Claude says this comes from outside text, not from what you typed',
    pins: 'Files the command reads (shown below and pinned; if one changes before you press, it does not run)', pinMissing: '(not there now; if it appears before you press, it does not run)',
    pinChanged: 'a file the command reads changed after the card was sent, so it did not run. Ask again if you still want it',
    webTitle: (n) => `Allow ${n} address(es)`, webLine: 'Addresses Claude wants to open (not ones you gave in this conversation)',
    webBody: 'Pressing Do it only lets Claude open exactly these addresses with WebFetch (not curl) in this conversation; no command runs. /new clears them.',
    webLong: '⚠️ unusually long', webOdd: '⚠️ carries an unreadable string (it may hide your data)', webDone: '**Allowed.** Claude may open the addresses above in this conversation.',
    webStale: 'that conversation was ended with /new, so this card no longer applies; nothing was allowed', webWhat: (n) => `allowed ${n} address(es), for this conversation only`,
    yes: 'Do it', no: "Don't", running: 'Running', runningBody: '**Running now.**',
    done: 'Done', doneBody: (rb) => `**Done.** Read back and checked: ${rb}`, noRb: (c) => `**Ran, exit ${c}.** There is no way to read this kind back automatically; check the result yourself.`,
    unconfirmed: 'Ran, not confirmed', unconfirmedBody: (why) => `**It ran, but the read-back did not confirm it:** ${why}. Do not press again before you check by hand.`,
    rejected: 'Not done', rejectedBody: "**Not done.** You pressed Don't.", expired: 'Expired, not done', expiredBody: '**Expired, not done** (no press within 24 hours). Ask me again if you still want it.',
    failed: 'Failed', failedBody: (n, e) => `**Failed ${n} times; stopped trying.** Last time: ${e}`,
    retry: (e, n, m) => `**The last try did not work:** ${e}\nPress again for try ${n} of ${m}, or press Don't.`,
    output: 'Output', reply: (s, what) => `Card "${s}": ${what}`,
    unverified: 'Sent, not verified', unverifiedBody: (why) => `**Sent, but not verified:** ${why}. It was not lost; look in that chat to confirm.`,
    wrapped: '(Long lines are broken for the phone; a `\\` at a line end only continues the line, and it runs as one command.)',
  },
};

export function fingerprint(d) {
  if (d.pins?.length || d.source === 'web') {
    return sha256(JSON.stringify({ v: 2, source: d.source, kind: d.kind, say: d.say, command: d.command, cwd: d.cwd, pins: (d.pins || []).map((p) => [p.path, p.sha]), conv: d.conv ?? null }));
  }
  return sha256(JSON.stringify({ v: 1, source: d.source, kind: d.kind, say: d.say, command: d.command, cwd: d.cwd }));
}

// [pins] The files a command will read when it runs: `@file`, `$(cat file)`, `< file`,
// a script handed to an interpreter, `./script`, `source file`, `--file x`. A card for such a
// command shows each file's content and pins its sha256; the press re-reads them and refuses if
// any changed, so a card cannot be approved for one file and run on another. A shape not in this
// list is not pinned (a plain-asking model, not a hiding one).
const INTERP = '(?:bash|sh|zsh|dash|fish|python3?|node|deno|bun|ruby|perl|php|osascript|lua|Rscript|swift|tclsh|awk\\s+-f|jq\\s+-f)';
export function referencedFiles(command, cwd, home = process.env.HOME || '', { withSoft = false } = {}) {
  const c = String(command || '');
  const found = [];
  const soft = new Set();
  const add = (p, isSoft = false) => { const v = String(p || '').replace(/^['"]|['"]$/g, ''); if (v && !v.startsWith('-') && !/^[a-z][a-z0-9+.-]*:\/\//i.test(v)) { found.push(v); if (isSoft) soft.add(v); } };
  for (const m of c.matchAll(/(?:^|[\s=])@([^\s;&|'"()]+|'[^']+'|"[^"]+")/g)) add(m[1]);
  for (const m of c.matchAll(/(?:\$\(|`)\s*(?:cat|head|tail|base64)\s+(?:-\S+\s+)*([^\s;&|)`]+)/g)) add(m[1]);
  for (const m of c.matchAll(/(?:^|[^<0-9&])<\s*([^\s<;&|()]+)/g)) add(m[1]);
  for (const m of c.matchAll(new RegExp(`(?:^|[;&|(]\\s*|\\s)${INTERP}\\s+((?:-[A-Za-z]+\\s+)*)([^\\s;&|<>]+)`, 'g'))) {
    if (!/(^|\s)-[A-Za-z]*[ce]\b/.test(m[1] || '')) add(m[2]);
  }
  for (const m of c.matchAll(/(?:^|[;&|(]\s*)(?:source|\.)\s+([^\s;&|]+)/g)) add(m[1]);
  // A program named by its path: a script is pinned; a compiled program is not text and is left alone.
  for (const m of c.matchAll(/(?:^|[;&|(]\s*)((?:\.{1,2}|~)?\/[^\s;&|]+)/g)) add(m[1], true);
  for (const m of c.matchAll(/\s--(?:[a-z-]*file|input|body-from|from-file)(?:=|\s+)([^\s;&|]+)/g)) add(m[1]);
  const out = [];
  const softOut = new Set();
  for (const f of found) {
    const p = realPath(f, { home, cwd: cwd || home || '/' });
    if (p && !out.includes(p)) out.push(p);
    if (p && soft.has(f) && !found.some((g) => g !== f && !soft.has(g) && realPath(g, { home, cwd: cwd || home || '/' }) === p)) softOut.add(p);
  }
  return withSoft ? { paths: out, soft: softOut } : out;
}
const fileSha = (buf) => createHash('sha256').update(buf).digest('hex');
// { pins } or { refuse: why }. A pin is the file's whole text, or 'absent'.
export function pinFiles(command, cwd, limits = CARD_LIMITS, lang = 'zh') {
  const { paths: all, soft } = referencedFiles(command, cwd, process.env.HOME || '', { withSoft: true });
  const isText = (path) => { try { const st = statSync(path); if (!st.isFile() || st.size > limits.PIN_SHOW_CHARS * 4) return false; const b = readFileSync(path); return !b.includes(0) && Buffer.from(b.toString('utf8'), 'utf8').compare(b) === 0; } catch { return true; } };
  const paths = all.filter((p) => !soft.has(p) || isText(p));
  if (paths.length > limits.MAX_PINS) return { refuse: lang === 'zh' ? `命令会读 ${paths.length} 个档, 卡上放不下` : `the command reads ${paths.length} files, more than a card can show` };
  const pins = [];
  for (const path of paths) {
    let st = null;
    try { st = statSync(path); } catch {}
    if (!st) { pins.push({ path, sha: 'absent', text: null }); continue; }
    if (!st.isFile()) return { refuse: lang === 'zh' ? `命令会读的 ${basename(path)} 不是一个档` : `${basename(path)}, which the command reads, is not a file` };
    if (st.size > limits.PIN_SHOW_CHARS * 4) return { refuse: lang === 'zh' ? `命令会读的 ${basename(path)} 太长, 手机上看不完` : `${basename(path)}, which the command reads, is too long to read on a phone` };
    const buf = readFileSync(path);
    const text = buf.toString('utf8');
    if (buf.includes(0) || Buffer.from(text, 'utf8').compare(buf) !== 0 || [...text].length > limits.PIN_SHOW_CHARS) {
      return { refuse: lang === 'zh' ? `命令会读的 ${basename(path)} 太长或不是文字, 手机上看不完` : `${basename(path)}, which the command reads, is too long or not text to read on a phone` };
    }
    pins.push({ path, sha: fileSha(buf), text });
  }
  return { pins };
}
export function pinsStillHold(pins) {
  for (const p of pins || []) {
    let now = 'absent';
    try { now = fileSha(readFileSync(p.path)); } catch (e) { if (e.code !== 'ENOENT' && e.code !== 'ENOTDIR') now = 'unreadable'; }
    if (now !== p.sha) return false;
  }
  return true;
}

// [addresses] flags for the address card: what the program can see, not a verdict.
export function urlFlags(url, limits = CARD_LIMITS) {
  const u = String(url);
  const long = u.length > limits.LONG_URL;
  let odd = /[A-Za-z0-9+/_-]{24,}={0,2}/.test(u.replace(/^[a-z]+:\/\/[^/]+/i, '')) || /(%[0-9A-Fa-f]{2}){6,}/.test(u) || /[^\x20-\x7e]/.test(u);
  if (!odd) { const q = u.split(/[?#]/).slice(1).join(''); odd = /[0-9a-f]{24,}/i.test(q); }
  return { long, odd };
}

// [title] What the program knows, never the model's words.
const head = (cmd, n = 36) => { const one = String(cmd).replace(/\s+/g, ' ').trim(); return [...one].length > n ? `${[...one].slice(0, n).join('')}…` : one; };
export function cardTitle(d, lang = 'zh') {
  const t = T[lang] || T.zh;
  if (d.source === 'web') return t.webTitle(d.command.split('\n').filter(Boolean).length);
  const what = d.source === 'gate' ? (FAMILY[lang] || FAMILY.zh)[d.family] || String(d.family) : (KIND[lang] || KIND.zh)[d.kind] || d.kind;
  return `${what} · ${head(d.command)}`;
}

function fence(text) {
  let best = 0; let run = 0;
  for (const c of text) { run = c === '`' ? run + 1 : 0; if (run > best) best = run; }
  const f = '`'.repeat(Math.max(3, best + 1));
  return `${f}\n${text}\n${f}`;
}

// A long command shown on a phone without sideways scrolling (live fix 3, 4): long lines break
// at a space with a trailing ` \`, the shell's own line continuation, so what the card shows is
// still the same command to the shell. A break goes only where the continuation keeps it so:
// at an unescaped space outside single quotes, and inside double quotes only when the line has
// no `$(` or backtick (where single quotes nest). A word longer than a line stays whole. Display
// only: the draft, the fingerprint and the run keep the command byte for byte.
export const CARD_WRAP = 34;
const cellWidth = (ch) => (/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/.test(ch) ? 2 : 1);
export function wrapForPhone(cmd, width = CARD_WRAP) {
  return String(cmd).split('\n').map((line) => wrapLine(line, width)).join('\n');
}
function wrapLine(line, width) {
  const chars = [...line];
  if (chars.reduce((w, ch) => w + cellWidth(ch), 0) <= width) return line;
  const nested = line.includes('$(') || line.includes('`');
  const breaks = new Set();
  let sq = false; let dq = false;
  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    if (sq) { if (ch === "'") sq = false; continue; }
    if (ch === '\\') { i++; continue; }
    if (ch === "'" && !dq) { sq = true; continue; }
    if (ch === '"') { dq = !dq; continue; }
    if (ch === ' ' && i > 0 && chars[i - 1] !== ' ' && (!dq || !nested)) breaks.add(i);
  }
  const out = [];
  let start = 0; let w = 0; let lastBreak = -1;
  for (let i = 0; i < chars.length; i++) {
    if (breaks.has(i)) lastBreak = i;
    w += cellWidth(chars[i]);
    if (w > width - 2 && lastBreak > start) {
      out.push(`${chars.slice(start, lastBreak).join('')} \\`);
      start = lastBreak + 1; lastBreak = -1;
      w = chars.slice(start, i + 1).reduce((a, ch) => a + cellWidth(ch), 0);
    }
  }
  out.push(chars.slice(start).join(''));
  return out.join('\n');
}

// Pure: the same draft in the same state always renders the same card. No timestamp
// anywhere (a card is answered from memory).
export function renderCard(d, lang = 'zh', maxAttempts = CARD_LIMITS.MAX_ATTEMPTS) {
  const t = T[lang] || T.zh;
  const kindLine = d.source === 'web' ? t.webLine : d.source === 'gate' ? t.gateLine((FAMILY[lang] || FAMILY.zh)[d.family] || String(d.family)) : t.askedLine((KIND[lang] || KIND.zh)[d.kind] || d.kind);
  const quote = d.quote.length > CARD_LIMITS.QUOTE_CHARS ? `${d.quote.slice(0, CARD_LIMITS.QUOTE_CHARS)}${t.fullAbove}` : d.quote;
  const urls = d.source === 'web' ? d.command.split('\n').filter(Boolean) : [];
  // What the program knows first; the model's own sentence last, labelled as unchecked.
  const body = d.source === 'web' ? [
    kindLine,
    t.webBody,
    ...urls.map((u, i) => { const f = urlFlags(u); return `${i + 1}. ${[f.long ? t.webLong : null, f.odd ? t.webOdd : null].filter(Boolean).join(' ')}\n${fence(u)}`; }),
    quote ? `**${t.quote}:**\n${quote.split('\n').map((l) => `> ${l}`).join('\n')}` : null,
    d.material ? t.material : null,
  ].filter(Boolean) : [
    kindLine,
    `**${t.exact}:**\n${fence(wrapForPhone(d.command))}`,
    wrapForPhone(d.command) !== d.command ? t.wrapped : null,
    `${t.where}: \`${d.cwd}\``,
    d.pins?.length ? `**${t.pins}:**\n${d.pins.map((p) => `\`${p.path}\` ${p.text === null ? t.pinMissing : `\n${fence(p.text || ' ')}`}`).join('\n')}` : null,
    quote ? `**${t.quote}:**\n${quote.split('\n').map((l) => `> ${l}`).join('\n')}` : null,
    d.fromMaterial ? t.fromMaterial : (d.material ? t.material : null),
    d.say ? `**${t.claudeSays}:** ${d.say}` : null,
  ].filter(Boolean);
  const out = d.result?.output ? `**${t.output}:**\n${fence(d.result.output.slice(-CARD_LIMITS.OUTPUT_ON_CARD) || ' ')}` : null;
  const yes = { text: t.yes, type: 'primary', value: { k: 'approve', d: d.id, fp: d.fingerprint } };
  const no = { text: t.no, type: 'default', value: { k: 'reject', d: d.id, fp: d.fingerprint } };
  const title = cardTitle(d, lang);
  if (d.source === 'web' && d.state === 'done') return { title: `${t.done}: ${title}`, template: 'green', buttons: [], markdown: [t.webDone, ...body].join('\n\n') };
  switch (d.state) {
    case 'pending':
      return { title: t.pendingTitle(title), template: 'orange', buttons: [yes, no],
        markdown: [d.lastError ? t.retry(d.lastError, d.attempts + 1, maxAttempts) : null, ...body].filter(Boolean).join('\n\n') };
    case 'claimed':
      return { title: `${t.running}: ${title}`, template: 'blue', buttons: [], markdown: [t.runningBody, ...body].join('\n\n') };
    case 'done':
      if (d.result?.readBack?.unreadable) {
        return { title: `${t.unverified}: ${title}`, template: 'green', buttons: [],
          markdown: [t.unverifiedBody(d.result.readBack.detail), ...body, out].filter(Boolean).join('\n\n') };
      }
      return { title: `${t.done}: ${title}`, template: 'green', buttons: [],
        markdown: [d.result?.readBack ? t.doneBody(d.result.readBack.detail) : t.noRb(d.result?.code), ...body, out].filter(Boolean).join('\n\n') };
    case 'unconfirmed':
      return { title: `${t.unconfirmed}: ${title}`, template: 'red', buttons: [], markdown: [t.unconfirmedBody(d.lastError), ...body, out].filter(Boolean).join('\n\n') };
    case 'rejected':
      return { title: `${t.rejected}: ${title}`, template: 'grey', buttons: [], markdown: [t.rejectedBody, ...body].join('\n\n') };
    case 'expired':
      return { title: `${t.expired}: ${title}`, template: 'grey', buttons: [], markdown: [t.expiredBody, ...body].join('\n\n') };
    case 'failed':
      return { title: `${t.failed}: ${title}`, template: 'red', buttons: [], markdown: [t.failedBody(d.attempts, d.lastError), ...body, out].filter(Boolean).join('\n\n') };
    default:
      throw new Error(`unknown card state ${d.state}`);
  }
}

// Parse one outbox file. Pure. Accepts one JSON object, optionally inside one ```json fence.
export function parseDraft(raw, P) {
  let text = Buffer.isBuffer(raw) ? raw.toString('utf8') : String(raw ?? '');
  text = text.replace(/^﻿/, '').replace(/\r\n/g, '\n').trim();
  if (!text) return fail('the draft file is empty');
  const f = text.match(/^```(?:json)?[ \t]*\n([\s\S]*?)\n```$/);
  if (f) text = f[1].trim();
  let o;
  try { o = JSON.parse(text); } catch (e) { return fail(`not valid JSON (${e.message})`); }
  if (!o || typeof o !== 'object' || Array.isArray(o)) return fail('the draft must be one JSON object');
  const kind = o.kind;
  if (kind === 'to-owner') {
    const extra = Object.keys(o).filter((k) => !['kind', 'say', 'file'].includes(k));
    if (extra.length) return fail(`unknown key(s) ${extra.join(', ')}; "to-owner" takes kind, say, file`);
    if (o.file !== undefined && (typeof o.file !== 'string' || !isAbsolute(o.file))) return fail('"file" must be an absolute path');
    if (o.say !== undefined && typeof o.say !== 'string') return fail('"say" must be text');
    if (!o.file && !(o.say || '').trim()) return fail('a "to-owner" draft needs "say" or "file"');
    return { ok: true, value: { kind, say: (o.say || '').trim(), file: o.file || null } };
  }
  if (!ASKED_KINDS.includes(kind)) return fail(`"kind" must be one of money, outward, outside-system, to-owner; got ${JSON.stringify(kind)}`);
  const extra = Object.keys(o).filter((k) => !['kind', 'say', 'command', 'cwd', 'from_material'].includes(k));
  if (extra.length) return fail(`unknown key(s) ${extra.join(', ')}; takes kind, say, command, cwd, from_material`);
  if (typeof o.say !== 'string' || !o.say.trim()) return fail('"say" must be one plain sentence');
  if (o.say.length > 200) return fail('"say" is over 200 characters; one plain sentence');
  if (typeof o.command !== 'string' || !o.command.trim()) return fail('"command" must be one exact shell command');
  if (o.command.length > MAX_CARD_COMMAND) return fail(`"command" is over ${MAX_CARD_COMMAND} characters; a card must show all of it`);
  if (/!\[|<img/i.test(o.command + o.say)) return fail('image syntax ("![" or "<img") cannot be shown faithfully on a card');
  if (o.cwd !== undefined && (typeof o.cwd !== 'string' || !isAbsolute(o.cwd))) return fail('"cwd" must be an absolute path');
  if (o.from_material !== undefined && typeof o.from_material !== 'boolean') return fail('"from_material" must be true or false');
  const c = classify(o.command, P);
  if (c.verdict === 'deny') return fail(`the command touches what the gate refuses outright (${c.id}); it cannot be carded`);
  return { ok: true, value: { kind, say: o.say.trim(), command: o.command, cwd: o.cwd || null, fromMaterial: Boolean(o.from_material), family: c.family || null } };
}

function fail(error) { return { ok: false, error }; }

function moveOut(path, dir, name) {
  try {
    ensurePrivateDir(dir);
    const to = join(dir, name);
    try { renameSync(path, to); } catch (e) { if (e.code !== 'EXDEV') throw e; copyFileSync(path, to); unlinkSync(path); }
    return to;
  } catch { try { unlinkSync(path); } catch {} return null; }
}

export function createCards({ cfg, paths, lark, log, limits = {}, web = null }) {
  const L = { ...CARD_LIMITS, ...limits, ...(cfg.timing || {}) };
  const lang = cfg.lang === 'en' ? 'en' : 'zh';
  const t = T[lang];
  const state = readJson(paths.cards, null) || { drafts: [], taps: [], notes: [] };
  state.taps ||= []; state.notes ||= [];
  const P = loadPatterns();
  const inflight = createInflight();
  const save = () => {
    while (state.drafts.length > L.MAX_KEPT) { const i = state.drafts.findIndex((d) => FINAL.has(d.state)); if (i < 0) break; state.drafts.splice(i, 1); }
    state.taps = state.taps.slice(-500);
    writeJsonAtomic(paths.cards, state);
  };
  const find = (id) => state.drafts.find((d) => d.id === id);
  const note = (text) => { state.notes.push(text); save(); };

  function paint(d) {
    return paintCard({ lark, item: d, card: () => renderCard(d, lang, L.MAX_ATTEMPTS), save, log });
  }
  async function tell(text, key) {
    try { await lark.send(text, { idempotencyKey: key }); } catch (err) { log('card.tell-failed', { code: err.code }); }
  }

  // Pin a draft on disk, then send its card.
  async function propose(fields, job) {
    let pins = [];
    if (fields.source !== 'web') {
      const pf = pinFiles(fields.command, fields.cwd, L, lang);
      if (pf.refuse) {
        log('card.not-made', { why: 'pin', source: fields.source, job: job.id });
        await tell(lang === 'zh' ? `有一张卡我没发: ${pf.refuse}。这一件回电脑做。什么都没跑。` : `I did not send one card: ${pf.refuse}. Do this one at your desk. Nothing ran.`, `${job.id}:nopin:${fields.heldId || sha256(fields.command).slice(0, 8)}`);
        return { ok: false, refused: true };
      }
      pins = pf.pins;
    }
    const d = {
      id: newId('card'), source: fields.source, kind: fields.kind || null, family: fields.family || null,
      say: fields.say || '', command: fields.command, cwd: fields.cwd,
      ...(pins.length ? { pins } : {}), ...(fields.source === 'web' ? { conv: fields.conv ?? null } : {}),
      quote: job.quote || '', material: Boolean(job.material), fromMaterial: Boolean(fields.fromMaterial),
      jobId: job.id, heldId: fields.heldId || null, cardId: null, messageId: null, seq: 1,
      state: 'pending', attempts: 0, lastError: null, createdAt: iso(), expiresAt: iso(now() + L.TTL_MS),
    };
    d.fingerprint = fingerprint(d);
    state.drafts.push(d);
    save();
    try {
      const sent = await lark.sendCard(renderCard(d, lang, L.MAX_ATTEMPTS), { idempotencyKey: `${d.id}:card` });
      d.cardId = sent.cardId; d.messageId = sent.messageId;
      save();
      log('card.proposed', { draft: d.id, source: d.source, family: d.family, kind: d.kind, job: job.id });
      return { ok: true, id: d.id };
    } catch (err) {
      Object.assign(d, { state: 'failed', lastError: 'the card could not be sent', failedAt: iso() });
      save();
      log('card.send-failed', { draft: d.id, code: err.code });
      await tell(lang === 'zh' ? `我想给你一张卡「${cardTitle(d, lang)}」, 但没发出去, 所以什么都不会跑。要的话再跟我讲一次。` : `I meant to send you a card ("${cardTitle(d, lang)}") but it did not go out, so nothing will run. Ask again if you still want it.`, `${d.id}:nocard`);
      return { ok: false, id: d.id };
    }
  }

  // A held command, already cross-checked against the run's stream by the daemon.
  function proposeHeld(held, job) {
    return propose({ source: 'gate', family: held.family, say: held.description || '', command: held.command, cwd: held.cwd || cfg.vault, heldId: held.id }, job);
  }

  // The address card: every address the run wanted and the gate held, on one card (the
  // stated exception to one action per card). A press adds them, exactly, to this
  // conversation's list; nothing runs.
  function proposeWeb(urls, job, conv) {
    return propose({ source: 'web', kind: 'web', say: '', command: urls.join('\n'), cwd: '', conv }, job);
  }

  // After a run: everything the model left in the outbox. runOk=false refuses all of it.
  // `budget` is what is left of the run's five cards.
  async function collectOutbox(job, { runOk, budget = L.MAX_CARDS_PER_RUN }) {
    const dir = join(cfg.vault, OUTBOX_DIRNAME);
    const out = { carded: [], sent: [], refused: [] };
    let names;
    try { names = readdirSync(dir).filter((n) => !n.startsWith('.')).sort(); } catch (e) { if (e.code === 'ENOENT') return out; throw e; }
    const raw = join(paths.state, 'outbox-read');
    let n = 0;
    for (const name of names) {
      const path = join(dir, name);
      const refuse = async (why) => {
        moveOut(path, join(raw, 'refused'), `${Date.now().toString(36)}-${basename(name)}`);
        out.refused.push(name);
        log('outbox.refused', { job: job.id });
        await tell(lang === 'zh' ? `outbox 里的「${name}」我没处理: ${why}。什么都没跑。` : `I did not act on the outbox draft "${name}": ${why}. Nothing ran.`, `${job.id}:refused:${n++}`);
      };
      let st;
      try { st = lstatSync(path); } catch { continue; }
      if (!st.isFile()) { await refuse('it is not a plain file'); continue; }
      if (!name.endsWith('.json')) { await refuse('only .json files are read'); continue; }
      if (!runOk) { await refuse('the run did not finish cleanly, so its drafts are not shown'); continue; }
      if (st.size > L.MAX_DRAFT_BYTES) { await refuse(`it is over ${L.MAX_DRAFT_BYTES} bytes`); continue; }
      if (out.carded.length + out.sent.length >= L.MAX_DRAFTS_PER_RUN) { await refuse(`one run may leave at most ${L.MAX_DRAFTS_PER_RUN} drafts`); continue; }
      const parsed = parseDraft(readFileSync(path), P);
      if (parsed.ok && parsed.value.kind !== 'to-owner' && out.carded.length >= budget) {
        await refuse(lang === 'zh' ? `这一轮的卡已经到 ${L.MAX_CARDS_PER_RUN} 张的上限; 回电脑做, 或分几次讲` : `this run already reached its ${L.MAX_CARDS_PER_RUN}-card limit; do it at your desk, or ask in smaller pieces`);
        continue;
      }
      if (!parsed.ok) { await refuse(parsed.error); continue; }
      moveOut(path, join(raw, 'read'), `${Date.now().toString(36)}-${basename(name)}`);
      const v = parsed.value;
      if (v.kind === 'to-owner') {
        const ok = await sendToOwner(v, job, out.sent.length);
        if (ok) out.sent.push(name); else out.refused.push(name);
        continue;
      }
      const dupe = state.drafts.find((d) => ['pending', 'claimed'].includes(d.state) && d.command === v.command && d.cwd === (v.cwd || cfg.vault));
      if (dupe) { out.refused.push(name); log('outbox.duplicate', { job: job.id, draft: dupe.id }); continue; }
      const res = await propose({ source: 'asked', kind: v.kind, family: v.family, say: v.say, command: v.command, cwd: v.cwd || cfg.vault, fromMaterial: v.fromMaterial }, job);
      if (res.ok) out.carded.push(res.id);
      else if (res.refused) out.refused.push(name);
    }
    return out;
  }

  async function sendToOwner(v, job, i) {
    try {
      if (v.file) {
        let st;
        try { st = statSync(v.file); } catch { await tell(lang === 'zh' ? `要发给你的档不在: ${basename(v.file)}` : `The file to send you is not there: ${basename(v.file)}`, `${job.id}:nofile:${i}`); return false; }
        if (!st.isFile() || st.size > L.MAX_SEND_FILE_BYTES) { await tell(lang === 'zh' ? `档太大或不是档, 没发: ${basename(v.file)}` : `Not sent (too big, or not a file): ${basename(v.file)}`, `${job.id}:bigfile:${i}`); return false; }
        const dir = ensurePrivateDir(join(paths.state, 'send', job.id));
        const name = basename(v.file).replace(/[^\w.\-一-鿿]/g, '_') || 'file';
        copyFileSync(v.file, join(dir, name));
        if (v.say) await lark.send(v.say, { idempotencyKey: `${job.id}:own:${i}:say` });
        await lark.sendFile(dir, name, { image: IMAGE_EXT.has(extname(name).toLowerCase()), idempotencyKey: `${job.id}:own:${i}:file` });
        try { unlinkSync(join(dir, name)); } catch {}
      } else {
        await lark.send(v.say, { idempotencyKey: `${job.id}:own:${i}` });
      }
      log('outbox.sent-to-owner', { job: job.id, file: Boolean(v.file) });
      return true;
    } catch (err) {
      log('outbox.send-failed', { job: job.id, code: err.code });
      return false;
    }
  }

  // A press. `ev` is the card.action.trigger event as lark-cli prints it. Never rejects.
  function handlePress(ev) {
    return inflight.track(async () => {
      try { return await press(ev); } catch (err) { log('card.press-error', { error: err.name }); return { status: 'error' }; }
    });
  }

  async function press(ev) {
    const admitted = admitPress(ev, { isOperator: (id) => id === cfg.owner_open_id, chatOk: (id) => id === cfg.chat_id, taps: state.taps, save, log });
    if (admitted.status) return { status: admitted.status };
    const v = admitted.value;
    if (!v || (v.k !== 'approve' && v.k !== 'reject')) { log('card.press-ignored', {}); return { status: 'ignored' }; }
    const d = typeof v.d === 'string' ? find(v.d) : null;
    if (!d) { log('card.press-unknown', {}); return { status: 'unknown' }; }
    if (!ev.message_id || ev.message_id !== d.messageId) { log('card.press-refused', { why: 'message', draft: d.id }); return { status: 'wrong-message' }; }
    if (v.fp !== d.fingerprint || fingerprint(d) !== d.fingerprint) {
      log('card.press-refused', { why: 'fingerprint', draft: d.id });
      return { status: 'fingerprint-mismatch' };
    }
    if (d.state !== 'pending') { if (FINAL.has(d.state)) await paint(d); return { status: `already-${d.state}` }; }
    if (now() > Date.parse(d.expiresAt)) { Object.assign(d, { state: 'expired', expiredAt: iso() }); save(); await paint(d); return { status: 'expired' }; }
    if (v.k === 'reject') {
      Object.assign(d, { state: 'rejected', rejectedAt: iso() }); save(); await paint(d);
      if (d.source === 'web') { note(`The owner did not allow the addresses on card ${d.id}. Do not open them, and do not try another way.`); log('card.rejected', { draft: d.id }); return { status: 'rejected' }; }
      note(`Card ${d.id} ("${d.say || d.command.slice(0, 60)}"): the owner pressed ${t.no}. It did not run.`);
      log('card.rejected', { draft: d.id });
      return { status: 'rejected' };
    }
    if (d.source === 'web') return pressWeb(d);
    // A file the command reads changed since the card was sent: refused, never run.
    if (d.pins?.length && !pinsStillHold(d.pins)) {
      Object.assign(d, { state: 'failed', lastError: t.pinChanged, failedAt: iso() });
      save(); await paint(d);
      await tell(t.reply(cardTitle(d, lang), t.pinChanged), `${d.id}:pin`);
      note(`Card ${d.id}: a file its command reads changed after the card was sent, so the program refused to run it. Do not run it another way.`);
      log('card.pin-changed', { draft: d.id });
      return { status: 'pin-changed' };
    }
    // The claim: single use, on disk before anything runs. Nothing between the checks above
    // and this line awaits, so a second press finds it claimed.
    claim(d, save);
    await paint(d);
    log('card.claimed', { draft: d.id, attempt: d.attempts });
    const r = await execute({ command: d.command, cwd: d.cwd, env: cfg._cleanEnv, home: process.env.HOME, larkBin: cfg.owner_lark_bin || cfg.lark_bin, lang });
    d.result = { code: r.code, output: r.output, readBack: r.readBack, timedOut: r.timedOut };
    let what;
    let modelWhat = null;  // what the model is told, when it must not read it the owner's way
    if (r.refused || (!r.timedOut && r.code !== 0)) {
      const why = r.refused || `exit ${r.code}`;
      if (d.attempts >= L.MAX_ATTEMPTS) Object.assign(d, { state: 'failed', lastError: why, failedAt: iso() });
      else Object.assign(d, { state: 'pending', lastError: why });
      what = d.state === 'failed' ? (lang === 'zh' ? `失败了 (${why}), 不再试` : `failed (${why}), stopped trying`) : (lang === 'zh' ? `没成 (${why}), 卡还在, 可以再按` : `did not work (${why}); the card is live, press again if you want`);
    } else if (r.timedOut) {
      Object.assign(d, { state: 'unconfirmed', lastError: lang === 'zh' ? '跑超过 10 分钟被停掉, 不知道做到哪里' : 'it ran past 10 minutes and was stopped; how far it got is unknown', doneAt: iso() });
      what = lang === 'zh' ? '超时被停, 没核到' : 'stopped on the time limit, not confirmed';
    } else if (r.readBack && r.readBack.unreadable) {
      // Sent, and this login may not read it back (live fix 3, 11): not "did not read back".
      Object.assign(d, { state: 'done', lastError: null, doneAt: iso() });
      what = lang === 'zh' ? `发出了, 但没法核: ${r.readBack.detail}` : `sent, not verified: ${r.readBack.detail}`;
      modelWhat = `sent; not verified for lack of permission (exit 0, message ${r.readBack.messageId}). This login cannot read messages back; that does not mean the message was not found, so never tell him it was not found or may not have gone out`;
    } else if (r.readBack && !r.readBack.ok) {
      Object.assign(d, { state: 'unconfirmed', lastError: r.readBack.detail, doneAt: iso() });
      what = lang === 'zh' ? `跑了, 读回来没核到 (${r.readBack.detail})` : `ran, read-back did not confirm (${r.readBack.detail})`;
    } else {
      Object.assign(d, { state: 'done', lastError: null, doneAt: iso() });
      what = r.readBack ? (lang === 'zh' ? `做好了, 核过: ${r.readBack.detail}` : `done, checked: ${r.readBack.detail}`) : (lang === 'zh' ? `跑完了 (exit 0), 这一类没办法自动核, 请你看一下` : 'ran (exit 0); this kind cannot be read back automatically, please check');
    }
    save();
    await paint(d);
    // A repainted card does not surface in the chat, so one short line goes under it.
    await tell(t.reply(cardTitle(d, lang), what), `${d.id}:res:${d.attempts}`);
    note(`Card ${d.id} ("${d.say || d.command.slice(0, 60)}"): ${modelWhat || what}.`);
    log('card.ran', { draft: d.id, state: d.state, code: r.code, read_back: r.readBack ? (r.readBack.unreadable ? 'no-permission' : r.readBack.ok) : 'none' });
    return { status: d.state };
  }

  async function pressWeb(d) {
    const urls = d.command.split('\n').filter(Boolean);
    if (!web || web.conv() !== d.conv) {
      Object.assign(d, { state: 'failed', lastError: t.webStale, failedAt: iso() });
      save(); await paint(d);
      await tell(t.reply(cardTitle(d, lang), t.webStale), `${d.id}:stale`);
      log('card.web-stale', { draft: d.id });
      return { status: 'stale' };
    }
    web.allow(urls);
    Object.assign(d, { state: 'done', lastError: null, doneAt: iso(), attempts: 1 });
    save(); await paint(d);
    await tell(t.reply(cardTitle(d, lang), t.webWhat(urls.length)), `${d.id}:res:1`);
    note(`The owner pressed the address card ${d.id}: these addresses, exactly as written, may now be opened with WebFetch (not curl: the sandbox refuses it) in this conversation: ${urls.join(' ')}. Other addresses still wait for a card.`);
    log('card.web-allowed', { draft: d.id, count: urls.length });
    return { status: 'done' };
  }

  // Every minute and at every wake: pending cards older than 24 hours expire. Never run late.
  async function sweep() {
    const due = state.drafts.filter((d) => d.state === 'pending' && now() > Date.parse(d.expiresAt));
    for (const d of due) {
      Object.assign(d, { state: 'expired', expiredAt: iso() });
      save();
      await paint(d);
      note(`Card ${d.id} ("${d.say || d.command.slice(0, 60)}") expired after 24 hours without a press. It did not run.`);
      log('card.expired', { draft: d.id });
    }
    return due.length;
  }

  // At startup: a card left `claimed` means the daemon died while its command ran.
  async function recover() {
    const touched = recoverClaimed(state.drafts, lang === 'zh' ? 'Remote Port 在它跑的时候重启了, 可能已经跑过; 先查一下再决定要不要再按' : 'the Remote Port restarted while this was running, so it may have run; check before pressing again', save);
    for (const d of touched) await paint(d);
    await sweep();
    return touched.length;
  }

  return {
    proposeHeld, proposeWeb, collectOutbox, handlePress, sweep, recover, note,
    limits: L,
    pending: () => state.drafts.filter((d) => d.state === 'pending').length,
    takeNotes() { const n = state.notes.splice(0); if (n.length) save(); return n; },
    drafts: () => structuredClone(state.drafts),
    settled: inflight.settled,
  };
}
