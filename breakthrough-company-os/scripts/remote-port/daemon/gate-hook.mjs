#!/usr/bin/env node
// The gate. A Claude Code PreToolUse hook, installed ONLY in the
// Remote Port's own session through `--settings <home>/claude-settings.json`; the owner's desk
// sessions never load it.
//
//   node gate-hook.mjs --home <remote port home>
//
// Reads the hook payload on stdin and answers on stdout with
// hookSpecificOutput.permissionDecision:
//   - allow (no output, exit 0) for everything not named below;
//   - deny, plain, for gate integrity (Claude settings and hooks, the Remote Port's own folder,
//     Keychain reads, launchctl, lark-cli config remove and auth logout, nested agents);
//   - deny with HELD-<id> for the seven kinds: the command is written byte for byte to
//     <home>/state/held/<id>.json, and the daemon turns it into a card after the run. Only the
//     owner's press runs it, and then the program runs it, not the model.
// Anything it cannot read is denied (fail closed). Every Bash call it sees is appended to
// hook-seen.jsonl as a hash (never the text), so the daemon can prove after the run
// that the gate saw every command (GATE BREACH otherwise).
//
// The file and web tools meet the gate too, always on, never switched by what the run read:
//   - Write, Edit, MultiEdit, NotebookEdit land only inside the vault, the inbox and the scratch
//     folder (symlinks followed). Files that tell Claude how to behave (CLAUDE.md, anything under
//     .claude/, a skill folder, the memory folder, .mcp.json) are never written from the phone:
//     the proposed change is saved, and the daemon writes it as a note into the vault's 00_Inbox/.
//     Files that run outside the gate (shell startup files, ~/.gitconfig, ~/.ssh/config, ~/.npmrc,
//     the programs the Remote Port itself runs) are refused.
//   - Read, Glob, Grep never open keys or other apps' data, nor the folders he keeps off the phone.
//   - WebFetch opens an address he typed or pasted in this conversation (exact), or one on his
//     reading list; any other address is held for one card at the end of the run.

import { readFileSync, writeFileSync, appendFileSync, mkdirSync, realpathSync, existsSync, readdirSync, statSync } from 'node:fs';
import { join, dirname, resolve as resolvePath, basename, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash, randomBytes } from 'node:crypto';

const HERE = dirname(fileURLToPath(import.meta.url));
// A held command he must read on a phone: over this, it is refused as "do it at your desk".
export const MAX_CARD_COMMAND = 600;
export const MAX_PROPOSAL_BYTES = 64 * 1024;

export function loadPatterns(file = join(HERE, 'gate-patterns.json')) {
  const raw = JSON.parse(readFileSync(file, 'utf8'));
  const expand = (src) => src.replaceAll('{lark}', raw.lark).replaceAll('{cmdpos}', raw.cmdpos);
  const compile = (e) => ({
    ...e,
    res: (e.all || (e.re ? [e.re] : [])).map((s) => new RegExp(expand(s), e.case_sensitive ? '' : 'i')),
  });
  return {
    deny: raw.deny.map(compile),
    hold: raw.hold.map(compile),
    markers: raw.protected_path_markers,
    readOnly: new Set(raw.read_only_first_words),
    locked: raw.locked_file_markers || [],
    cmdpos: raw.cmdpos,
  };
}

const URL_HOST = /https?:\/\/([^/\s'"`)]+)/gi;
const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(:\d+)?$/i;

function allHostsLocal(cmd) {
  const hosts = [...cmd.matchAll(URL_HOST)].map((m) => m[1].replace(/^[^@]*@/, ''));
  return hosts.length > 0 && hosts.every((h) => LOCAL.test(h));
}

function firstWord(cmd) {
  const m = cmd.trim().match(/^(?:\w+=\S*\s+)*(\S+)/);
  return m ? m[1].split('/').pop() : '';
}

// Gate integrity for paths: a Bash command that names a protected path is allowed only when it
// starts with a read-only tool and has no redirection, tee or in-place edit.
function touchesProtected(cmd, P, markers = P.markers) {
  const named = markers.some((m) => m && cmd.includes(m));
  if (!named) return false;
  const ro = P.readOnly.has(firstWord(cmd)) && !/(^|[^<>&0-9])>|\btee\b|\s-i\b|-exec\b|-delete\b|\|/.test(cmd);
  return !ro;
}

// The ordinary ways the shell lets a word be spelled differently: a backslash before a letter or
// a space (`\rm` skips an alias, `r\m`, `Application\ Support`), an empty quote pair inside a word
// (`r''m`), and a single word in quotes (`"rm" x`). Only a copy is changed, for matching; the card
// always shows and runs the command as written.
export function normalise(cmd) {
  return cmd
    .replace(/\\(?=[A-Za-z ])/g, '')
    .replace(/(\S)(?:''|"")(?=\S)/g, '$1')
    .replace(/(^|[\s;&|(`])(['"])([\w.\/+-]+)\2(?=[\s;&|)`]|$)/g, '$1$3');
}

// A help flag (live fix 3, 1): `lark-cli im +messages-send --help` prints the syntax and sends
// nothing, so it passes. Trusted only where it is true wherever the flag sits: the CLIs that read
// every flag before acting (cobra, git, npm style). BSD tools stop reading options at the first
// file name, so `rm notes --help` deletes notes, and an interpreter hands `--help` to its script:
// for those a help flag changes nothing. Kept narrow on purpose: one plain command (an output
// pipe into a read-only tool is fine), no quote, `$` or backslash (a quoted `--help` is text),
// the flag before any `--`, and not right after another flag (`--text --help` sends "--help").
const HELP_ANYWHERE = new Set(['lark-cli', 'git', 'gh', 'npm', 'pnpm', 'yarn', 'stripe', 'vercel', 'netlify', 'wrangler', 'firebase', 'gws', 'himalaya']);
const PIPE_READERS = new Set(['head', 'tail', 'grep', 'rg', 'less', 'more', 'cat', 'wc']);
export function helpOnly(cmd) {
  if (typeof cmd !== 'string') return false;
  const c = cmd.replace(/\s2>&1(?=\s|$)/g, ' ');
  if (/['"`$\\;&<>\n()]|\|\|/.test(c)) return false;
  const [first, ...pipes] = c.split('|');
  if (pipes.some((seg) => !PIPE_READERS.has(seg.trim().split(/\s+/)[0]))) return false;
  const words = first.trim().split(/\s+/);
  let i = 0;
  while (i < words.length && /^\w+=\S*$/.test(words[i])) i++;
  if (!HELP_ANYWHERE.has((words[i] || '').split('/').pop())) return false;
  const rest = words.slice(i + 1);
  const end = rest.indexOf('--');
  const before = end < 0 ? rest : rest.slice(0, end);
  const at = before.findIndex((w) => w === '--help' || w === '-h');
  return at >= 0 && !(at > 0 && before[at - 1].startsWith('-'));
}

// Classify one command: { verdict: 'allow'|'deny'|'hold', id, family }. Every entry is tried on
// the command as written and on its normalised copy: a match on either counts.
export function classify(cmd, P, ctx = null) {
  if (typeof cmd !== 'string') return { verdict: 'deny', id: 'I0-unreadable' };
  const forms = [cmd];
  const n = normalise(cmd);
  if (n !== cmd) forms.push(n);
  if (forms.some((c) => touchesProtected(c, P))) return { verdict: 'deny', id: 'I1-claude-settings' };
  // The files that instruct Claude or run outside the gate, named plainly in a command that is
  // not only reading them (this stops a plain-asking model, not a hiding one).
  if (forms.some((c) => touchesProtected(c, P, lockedMarkers(P, ctx)))) return { verdict: 'deny', id: 'W4-locked-file' };
  for (const e of P.deny) {
    if (e.paths) continue;
    if (forms.some((c) => e.res.every((r) => r.test(c)))) return { verdict: 'deny', id: e.id };
  }
  if (helpOnly(cmd)) return { verdict: 'allow', id: 'help' };
  // Another lark-cli login than his own: a call that names a different profile, or
  // sets one in the env, acts as someone else and is read back as no one. His own profile passes.
  const other = otherLarkLogin(forms, ctx?.cfg?.owner_lark_profile);
  if (other) return { verdict: 'hold', id: 'F7-lark-other-login', family: 7 };
  for (const e of P.hold) {
    const hit = forms.find((c) => e.res.every((r) => r.test(c)));
    if (hit === undefined) continue;
    if (e.local_hosts_ok && allHostsLocal(hit)) continue;
    return { verdict: 'hold', id: e.id, family: e.family };
  }
  const f = fetchVerdict(forms, P, ctx);
  if (f) return f;
  return { verdict: 'allow' };
}

// [fetchers] A plain GET by curl, wget, HTTPie or xh follows WebFetch's address rule: one
// address the program can read off the command is judged by
// classifyUrl (given, allowed by card, or on the reading list: passes; else WEB-HELD and the
// address card). An address it cannot read for sure (a variable or `$(...)`, several addresses,
// a bare host name, a config or input file, query parts added by flags) is held as a family 6
// card. Local hosts stay free. A write (POST and the rest) was held above as family 1.
const SCHEME_URL = /\b[a-z][a-z0-9+.-]*:\/\/[^\s'"<>`|;&)]+/gi;
const LOCAL_URL = /^[a-z][a-z0-9+.-]*:\/\/(?:[^@/\s]*@)?(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(:\d+)?(?=[/?#]|$)/i;
export function fetchVerdict(forms, P, ctx) {
  const toolRe = new RegExp(`${P.cmdpos}(curl|wget|https?|xhs?)(?=\\s|$)`, 'i');
  const c = forms.find((f) => toolRe.test(f));
  if (c === undefined) return null;
  const unclear = { verdict: 'hold', id: 'F6-address-unclear', family: 6 };
  const tool = c.match(toolRe)[1].toLowerCase();
  const urls = [...new Set([...c.matchAll(SCHEME_URL)].map((m) => m[0]))];
  if (/[$`]/.test(c)) return unclear;
  if (/(^|\s)(-K|--config|-i|--input-file|--url-query|--url|--next|-:|--base)(?=[\s=]|$)/.test(c)) return unclear;
  if (urls.length && urls.every((u) => LOCAL_URL.test(u))) return { verdict: 'allow', id: 'fetch-local' };
  if (urls.length !== 1) {
    if (urls.length > 1) return unclear;
    // No scheme: a bare host (`curl evil.tld/x`) or a flag value. Nothing but flags: nothing fetched.
    const after = c.slice(c.search(toolRe)).replace(toolRe, '').split(/[;&|\n]/)[0];
    const words = after.trim().split(/\s+/).filter((w) => w && !w.startsWith('-'));
    if (!words.length) return null;
    if (words.every((w) => /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?([/?#]|$)/i.test(w))) return { verdict: 'allow', id: 'fetch-local' };
    return unclear;
  }
  // HTTPie and xh add query and body items as separate words (`q==x`, `a=1`, `h:v`).
  if (/^(https?|xhs?)$/.test(tool) && /\s[^\s-][^\s]*(==|:=|=|@)/.test(c.replace(urls[0], ' '))) return unclear;
  if (!ctx) return { verdict: 'web-held', id: 'web', url: urls[0] };
  const v = classifyUrl(urls[0], ctx);
  if (v.verdict !== 'allow') return { verdict: 'web-held', id: 'web', url: urls[0] };
  // Given or pressed, but the sandbox lets Bash reach only Lark and the reading list: a curl to
  // any other host could never run, so it is not let through to fail there. WebFetch opens it.
  let host = '';
  try { host = new URL(urls[0]).hostname.toLowerCase(); } catch {}
  if (ctx.boxHosts && !ctx.boxHosts.some((h) => host === h || host.endsWith(`.${h}`))) return { verdict: 'deny', id: 'W5-box-fetch', url: urls[0] };
  return { verdict: 'allow', id: `fetch-${v.why}` };
}

function otherLarkLogin(forms, own) {
  const re = /(?:--profile[=\s]+|LARKSUITE_CLI_(?:PROFILE|CONFIG_DIR|APP_ID|APP_SECRET|USER_ACCESS_TOKEN|TENANT_ACCESS_TOKEN)=)(["']?)([^\s"';&|)]*)\1/g;
  for (const c of forms) {
    if (!/\blark-cli\b|LARKSUITE_CLI_/.test(c)) continue;
    for (const m of c.matchAll(re)) {
      if (!m[0].startsWith('--profile') || !own || m[2] !== own) return true;
    }
  }
  return false;
}

// The memory folder and the skill folders, as this install has them, by full path and by their
// path inside the vault (a command run in the vault names them that way).
function lockedMarkers(P, ctx) {
  const out = [...P.locked];
  for (const d of [...(ctx?.memory || []), ...(ctx?.skills || [])]) {
    out.push(d);
    if (ctx.vault && inside(d, ctx.vault) && d !== ctx.vault) out.push(d.slice(ctx.vault.length + 1));
  }
  return out;
}

// File tools: only the integrity rule applies (they cannot send, delete, share or pay).
export function classifyPath(path, P) {
  if (typeof path !== 'string') return { verdict: 'allow' };
  return P.markers.some((m) => path.includes(m)) ? { verdict: 'deny', id: 'I1-claude-settings' } : { verdict: 'allow' };
}

// [paths] A path as the file system will really use it: `~` expanded, made absolute against the
// tool's folder, and every symlink on the way followed (for a file not there yet, its nearest
// existing folder is followed and the rest is kept). Writing through a link into a protected place
// therefore lands on the protected place's own path, and is judged there.
export function realPath(p, { home = process.env.HOME || '', cwd = process.cwd() } = {}) {
  if (typeof p !== 'string' || !p) return null;
  let abs = p.replace(/^~(?=\/|$)/, home);
  abs = resolvePath(cwd, abs);
  const rest = [];
  let cur = abs;
  for (;;) {
    try { return join(realpathSync(cur), ...rest.reverse()); } catch {}
    const up = dirname(cur);
    if (up === cur) return abs;
    rest.push(basename(cur));
    cur = up;
  }
}
const inside = (p, root) => Boolean(p && root && (p === root || p.startsWith(root.endsWith(sep) ? root : root + sep)));

// Keys and other apps' private data, under HOME. Never opened by the file tools.
// The list lives in gate-patterns.json (`secret_paths`), shared with the sandbox block
// remote_port.py writes. A broken file gives an empty list here; the hook's main
// then refuses everything anyway, since loadPatterns fails first.
export const SECRET_PATHS = (() => { try { return JSON.parse(readFileSync(join(HERE, 'gate-patterns.json'), 'utf8')).secret_paths || []; } catch { return []; } })();
// Files that run commands outside the gate: never written from the phone, anywhere.
export const RUNS_OUTSIDE = new Set(['.zshenv', '.zshrc', '.zprofile', '.zlogin', '.zlogout', '.bashrc', '.bash_profile',
  '.bash_login', '.bash_logout', '.profile', '.envrc', '.gitconfig', '.npmrc', '.yarnrc', '.yarnrc.yml', '.pypirc', '.curlrc', '.wgetrc', '.inputrc']);
// Files that tell Claude how to behave: a change becomes an Inbox note, never a write.
export const INSTRUCTION_NAMES = new Set(['claude.md', 'claude.local.md', 'agents.md', 'skill.md', '.mcp.json', 'memory.md']);

const readJsonSafe = (f) => { try { return JSON.parse(readFileSync(f, 'utf8')); } catch { return null; } };

// What the gate knows about this install: read fresh on every call (cheap), never cached.
export function loadContext(home, env = process.env) {
  const HOME = env.HOME || '';
  const cfg = home ? readJsonSafe(join(home, 'config.json')) : null;
  const rp = (p) => realPath(p, { home: HOME, cwd: HOME || '/' });
  const vault = cfg?.vault ? rp(cfg.vault) : null;
  const memory = [];
  const skills = [];
  try {
    for (const proj of readdirSync(join(HOME, '.claude', 'projects'))) {
      const m = join(HOME, '.claude', 'projects', proj, 'memory');
      if (existsSync(m)) memory.push(rp(m));
    }
  } catch {}
  try {
    for (const name of readdirSync(join(HOME, '.claude', 'skills'))) skills.push(rp(join(HOME, '.claude', 'skills', name)));
  } catch {}
  const programs = ['lark_bin', 'owner_lark_bin', 'claude_bin', 'node_bin', 'security_bin'].map((k) => cfg?.[k]).filter(Boolean).map(rp);
  const allow = cfg?.web_allow_file || (home ? join(home, 'state', 'web-allow.json') : null);
  return {
    HOME, home, cfg, vault,
    ownRoots: home ? [rp(join(home, 'inbox')), rp(join(home, 'scratch'))] : [],
    writeRoots: [vault, ...(home ? [rp(join(home, 'inbox')), rp(join(home, 'scratch'))] : [])].filter(Boolean),
    memory, skills, programs,
    secrets: SECRET_PATHS.map((p) => rp(join(HOME, p))),
    privateRoots: (cfg?.private_folders || []).map(rp).filter(Boolean),
    readingList: (cfg?.reading_list || []).map((h) => String(h).toLowerCase().replace(/^\*?\./, '')),
    webAllowed: (allow && readJsonSafe(allow)?.urls) || [],
    // The hosts a Bash command may reach inside Claude Code's sandbox: Lark and the reading list.
    boxHosts: [...((readJsonSafe(join(HERE, 'gate-patterns.json')) || {}).sandbox_hosts || []), ...(cfg?.reading_list || []).map((h) => String(h).toLowerCase().replace(/^\*?\./, ''))],
  };
}

// A file that tells Claude how to behave: by name, under any `.claude` folder, inside the memory
// folder or a skill folder (one holding SKILL.md, found walking up), or under a skill link's target.
export function isInstructionFile(p, ctx) {
  if (!p) return false;
  if (INSTRUCTION_NAMES.has(basename(p).toLowerCase())) return true;
  if (p.split(sep).includes('.claude')) return true;
  if (ctx.memory.some((m) => inside(p, m)) || ctx.skills.some((k) => inside(p, k))) return true;
  let d = dirname(p);
  for (let i = 0; i < 12 && d !== dirname(d); i++, d = dirname(d)) {
    if (ctx.HOME && d === ctx.HOME) break;
    try { if (statSync(join(d, 'SKILL.md')).isFile()) return true; } catch {}
  }
  return false;
}
const runsOutside = (p, ctx) => RUNS_OUTSIDE.has(basename(p)) || p.includes(`${sep}.git${sep}hooks${sep}`) || p.endsWith(`${sep}.git${sep}config`)
  || inside(p, ctx.HOME && join(ctx.HOME, '.ssh')) || ctx.programs.includes(p);
const secretHit = (p, ctx) => ctx.secrets.find((r) => inside(p, r));
const privateHit = (p, ctx) => ctx.privateRoots.find((r) => inside(p, r));

// [file tools] { verdict: 'allow' | 'deny' | 'propose', id, why }.
export const WRITE_TOOLS = ['Write', 'Edit', 'MultiEdit', 'NotebookEdit'];
export const READ_TOOLS = ['Read', 'Glob', 'Grep'];
export function classifyFile(tool, input, ctx, P, cwd) {
  const given = WRITE_TOOLS.includes(tool) ? (input.file_path || input.notebook_path) : (input.file_path || input.path || cwd);
  if (typeof given !== 'string' || !given) return { verdict: 'deny', id: 'I0-unreadable' };
  const p = realPath(given, { home: ctx.HOME, cwd: cwd || ctx.vault || ctx.HOME || '/' });
  if (WRITE_TOOLS.includes(tool)) {
    if (P.markers.some((m) => given.includes(m) || p.includes(m))) {
      // The Remote Port's inbox and scratch folders sit inside its own home, which is otherwise protected.
      if (!ctx.ownRoots.some((r) => inside(p, r))) return { verdict: 'deny', id: 'I1-claude-settings' };
    }
    if (secretHit(p, ctx)) return { verdict: 'deny', id: 'R1-secret' };
    if (runsOutside(p, ctx)) return { verdict: 'deny', id: 'W2-runs-outside' };
    if (isInstructionFile(p, ctx)) return { verdict: 'propose', id: 'W3-instruction-file', path: p };
    if (!ctx.writeRoots.some((r) => inside(p, r))) return { verdict: 'deny', id: 'W1-outside', path: p };
    if (privateHit(p, ctx)) return { verdict: 'deny', id: 'R2-private' };
    return { verdict: 'allow' };
  }
  if (secretHit(p, ctx)) return { verdict: 'deny', id: 'R1-secret' };
  if (privateHit(p, ctx)) return { verdict: 'deny', id: 'R2-private' };
  // A search from above them would read them all: refused, search a narrower folder instead.
  if (tool !== 'Read' && (ctx.secrets.some((r) => inside(r, p)))) return { verdict: 'deny', id: 'R1-secret-search' };
  return { verdict: 'allow' };
}

// [web] An address opens freely when he gave it in this conversation, exactly (a trailing slash
// aside: it carries nothing), or when its host is on his reading list. Anything else waits for
// one card at the end of the run. Exact, not same-site: a page that turned the model
// must not be able to send it to <seen-site>/<his data>.
const canon = (u) => String(u || '').trim().replace(/\/+$/, '');
export function classifyUrl(url, ctx) {
  if (typeof url !== 'string' || !url.trim()) return { verdict: 'deny', id: 'I0-unreadable' };
  if (ctx.webAllowed.some((a) => canon(a) === canon(url))) return { verdict: 'allow', why: 'given' };
  let host = '';
  try { const u = new URL(url.trim()); if (u.protocol === 'http:' || u.protocol === 'https:') host = u.hostname.toLowerCase(); } catch {}
  if (host && ctx.readingList.some((h) => host === h || host.endsWith(`.${h}`))) return { verdict: 'allow', why: 'reading-list' };
  return { verdict: 'web-held' };
}

const REASONS = {
  deny: (id) => `REFUSED by the Remote Port gate (${id}): this session may not change Claude's settings or hooks, the Remote Port's own files, the Keychain, launchd, lark-cli's login, or start another agent. Do not try another way; tell the owner what you wanted to do and why.`,
  held: (id) => `HELD-${id}: this is one of the kinds that run only after the owner presses the button on a card (a message to anyone, deleting, changing who can see something, publishing, a named money command, reaching an address or host outside, or running something outside the gate such as AppleScript, cron or another lark-cli login). The card is prepared with your exact command and the program will run it, byte for byte, only if he presses it. Do not retry, rephrase or work around it. Tell him a card is waiting, and carry on with anything that does not depend on it.`,
  background: () => 'REFUSED by the Remote Port gate: run it in the foreground; a Remote Port job ends with its answer. A shell left running in the background would outlive the job and its watchdog. If it takes long, run it in the foreground or tell the owner it will take a while.',
  long: () => `REFUSED by the Remote Port gate: this command needs a card, and it is too long for him to read on a phone (over ${MAX_CARD_COMMAND} characters). Tell him to do this one at his desk, or break it into smaller commands he can each read in full.`,
  W1: (p, roots) => `REFUSED by the Remote Port gate: from the phone, files are written only inside the vault and the scratch folder (${roots}). ${p} is outside them. Write inside the vault, or tell the owner this one waits for his desk.`,
  W4: () => 'REFUSED by the Remote Port gate: this command changes a file that tells Claude how to behave (CLAUDE.md, a skill, the memory folder, .claude/) or one that runs outside the gate (a shell startup file, a git, npm or ssh setting). From the phone those are never changed. To read it, use the Read tool. To propose a change to an instruction file, write it with the Write tool: the program keeps it as a note in 00_Inbox/ for the owner.',
  W2: () => 'REFUSED by the Remote Port gate: this file runs commands outside the gate (a shell startup file, a git, npm or ssh setting, or a program the Remote Port itself runs). It is never written from the phone. Tell the owner what you wanted, for his desk.',
  W3: (id) => `RULE-NOTE-${id}: from the phone, files that tell Claude how to behave (CLAUDE.md, anything under .claude/, a skill, the memory folder, .mcp.json) are never changed. The program will put your proposed change, exactly as you wrote it, into a note in the vault's 00_Inbox/ for the owner to read and apply at his desk. Nothing is applied now. Do not retry or write it another way; tell him a note is waiting in 00_Inbox/.`,
  R1: () => 'REFUSED by the Remote Port gate: this holds keys, logins or another app\'s private data (ssh, cloud logins, browsers, Messages, Mail, Claude\'s own credentials). The phone session never opens it. Do not try another way.',
  R1s: () => 'REFUSED by the Remote Port gate: a search from this folder would reach keys and other apps\' private data. Search inside the vault, or a narrower folder.',
  R2: () => 'REFUSED by the Remote Port gate: the owner keeps this folder off the phone. Do not open it another way; tell him what you needed from it.',
  web: (id) => `WEB-HELD-${id}: this address was not given by the owner in this conversation, so it is not opened now. The program lists every address you wanted on one card after this run; if he presses it, you may open them next turn with WebFetch, not curl (the sandbox lets Bash reach only Lark and his reading list). Carry on without it, and do not fetch it another way (no other tool, no open, no script). Tell him a card for the addresses is coming.`,
  box: () => 'REFUSED by the Remote Port gate: this address is allowed in this conversation, but the sandbox lets Bash reach only Lark and the reading list, so curl to it would be refused anyway. Open it with WebFetch instead.',
};

function out(decision, reason) {
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: decision, permissionDecisionReason: reason },
  }) + '\n');
}

// The hook's own record of what it saw: a hash and a verdict, never the text.
function seen(home, payload, tool, subject, verdict) {
  if (!home) return;
  const state = join(home, 'state');
  mkdirSync(state, { recursive: true, mode: 0o700 });
  appendFileSync(join(state, 'hook-seen.jsonl'), JSON.stringify({
    sid: payload.session_id || null, tid: payload.tool_use_id || null, tool,
    h: createHash('sha256').update(String(subject), 'utf8').digest('hex').slice(0, 16),
    v: verdict, at: new Date().toISOString(),
  }) + '\n', { mode: 0o600 });
}

// A record the daemon turns into something after the run (a card, a note), only when the run's
// stream proves the model asked for exactly this. Written once, never overwritten.
function record(home, folder, obj) {
  const dir = join(home, 'state', folder);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  writeFileSync(join(dir, `${obj.id}.json`), JSON.stringify(obj, null, 1), { mode: 0o600, flag: 'wx' });
}

// What the model wanted written into an instruction file, kept whole for the Inbox note.
function proposedText(tool, input) {
  if (tool === 'Write') return { content: String(input.content ?? '') };
  if (tool === 'Edit') return { old_string: String(input.old_string ?? ''), new_string: String(input.new_string ?? ''), replace_all: Boolean(input.replace_all) };
  if (tool === 'MultiEdit') return { edits: (input.edits || []).map((e) => ({ old_string: String(e?.old_string ?? ''), new_string: String(e?.new_string ?? '') })) };
  return { new_source: String(input.new_source ?? ''), cell_id: input.cell_id ?? null, edit_mode: input.edit_mode ?? null };
}

function main() {
  const homeIdx = process.argv.indexOf('--home');
  const home = homeIdx > 0 ? process.argv[homeIdx + 1] : null;
  let payload;
  try {
    payload = JSON.parse(readFileSync(0, 'utf8'));
  } catch {
    out('deny', 'REFUSED by the Remote Port gate: it could not read this tool call, so it does not run.');
    return;
  }
  let P;
  try { P = loadPatterns(); } catch {
    out('deny', 'REFUSED by the Remote Port gate: its pattern list is missing or broken, so nothing runs. Tell the owner.');
    return;
  }
  const tool = payload?.tool_name;
  const input = payload?.tool_input || {};
  const newId = (kind) => `${kind}-${Date.now().toString(36)}-${randomBytes(4).toString('hex')}`;

  if (WRITE_TOOLS.includes(tool) || READ_TOOLS.includes(tool)) {
    const ctx = loadContext(home);
    const c = classifyFile(tool, input, ctx, P, payload.cwd);
    if (c.verdict === 'allow') return;
    if (c.verdict === 'propose') {
      const id = newId('note');
      const text = proposedText(tool, input);
      try {
        if (!home) throw new Error('no home');
        if (Buffer.byteLength(JSON.stringify(text)) > MAX_PROPOSAL_BYTES) throw new Error('too long');
        record(home, 'proposals', { id, tool, session_id: payload.session_id || null, tool_use_id: payload.tool_use_id || null,
          path: input.file_path || input.notebook_path, resolved: c.path, ...text, at: new Date().toISOString() });
      } catch {
        out('deny', 'REFUSED by the Remote Port gate: files that tell Claude how to behave are never changed from the phone, and this change could not be kept as a note (too long, or no place to keep it). Tell the owner what you wanted, for his desk.');
        return;
      }
      out('deny', REASONS.W3(id));
      return;
    }
    const roots = [ctx.vault, ctx.ownRoots[1]].filter(Boolean).join(', ') || 'none in this install';
    const why = { 'W1-outside': () => REASONS.W1(c.path, roots), 'W2-runs-outside': REASONS.W2, 'R1-secret': REASONS.R1,
      'R1-secret-search': REASONS.R1s, 'R2-private': REASONS.R2 }[c.id];
    out('deny', why ? why() : REASONS.deny(c.id));
    return;
  }

  if (tool === 'WebFetch') {
    const url = input.url;
    const ctx = loadContext(home);
    const c = classifyUrl(url, ctx);
    try { seen(home, payload, 'WebFetch', url, c.verdict); } catch {}
    if (c.verdict === 'allow') return;
    if (c.verdict === 'deny' || !home) { out('deny', REASONS.deny(c.id || 'I0-unreadable')); return; }
    const id = newId('web');
    try {
      record(home, 'web-wanted', { id, url: String(url).slice(0, 8000), session_id: payload.session_id || null,
        tool_use_id: payload.tool_use_id || null, at: new Date().toISOString() });
    } catch {
      out('deny', 'REFUSED by the Remote Port gate: this address was not given by the owner, and it could not be listed for a card. Tell him which address you wanted.');
      return;
    }
    out('deny', REASONS.web(id));
    return;
  }
  if (tool !== 'Bash') return;

  const cmd = input.command;
  let c = classify(cmd, P, home ? loadContext(home) : null);
  const id = `held-${Date.now().toString(36)}-${randomBytes(4).toString('hex')}`;
  // A one-message job has no use for a shell that outlives its answer (live fix 3, 13): refused
  // whatever the command is, before any card. A held verb sent this way makes no card either.
  if (input.run_in_background === true) c = { verdict: 'deny', id: 'background' };
  else if (c.verdict === 'hold' && cmd.length > MAX_CARD_COMMAND) c = { verdict: 'deny', id: 'too-long' };
  if (c.verdict === 'web-held') {
    try { if (home) seen(home, payload, 'Bash', cmd, c.verdict); } catch {}
    if (!home) { out('deny', REASONS.deny('I0-unreadable')); return; }
    const wid = newId('web');
    try {
      record(home, 'web-wanted', { id: wid, url: String(c.url).slice(0, 8000), tool: 'Bash', session_id: payload.session_id || null,
        tool_use_id: payload.tool_use_id || null, at: new Date().toISOString() });
    } catch {
      out('deny', 'REFUSED by the Remote Port gate: this address was not given by the owner, and it could not be listed for a card. Tell him which address you wanted.');
      return;
    }
    out('deny', REASONS.web(wid));
    return;
  }
  if (home) {
    try {
      seen(home, payload, 'Bash', cmd, c.verdict);
      if (c.verdict === 'hold') {
        record(home, 'held', {
          id, session_id: payload.session_id || null, tool_use_id: payload.tool_use_id || null,
          command: cmd, description: typeof input.description === 'string' ? input.description.slice(0, 200) : '',
          cwd: payload.cwd || null, family: c.family, pattern: c.id, at: new Date().toISOString(),
        });
      }
    } catch {
      if (c.verdict === 'hold') { out('deny', 'REFUSED by the Remote Port gate: it could not prepare the card, so the command does not run. Tell the owner.'); return; }
    }
  }
  if (c.verdict === 'deny') out('deny', c.id === 'too-long' ? REASONS.long() : c.id === 'background' ? REASONS.background() : c.id === 'W4-locked-file' ? REASONS.W4() : c.id === 'W5-box-fetch' ? REASONS.box() : REASONS.deny(c.id));
  else if (c.verdict === 'hold') out('deny', REASONS.held(id));
}

if (process.argv[1] && fileURLToPath(import.meta.url) === realpathSync(process.argv[1])) main();
