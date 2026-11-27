#!/usr/bin/env node
// One leaver's wiki subtree, read as the Auditor's own app. Started by
// handover.py export, never by itself: it reads, it writes only the two files it is given.
//
//   node export.mjs --auditor-home <home> --root <node token> --pages <folder> --out <file.json>
//
// The walk is the Auditor's own (auditor/daemon/wiki.mjs): root first, breadth first, a refused read
// kept on its node. Every page's DocxXML goes to <pages>/<token>.xml as Lark returned it; <out> gets
// one JSON object: { ok, why?, space, complete, nodes: [{ token, parent, depth, title, owner, objType,
// sharing, fingerprint, published, author, reviewed, hash, file, readError }] }. handover.py turns
// that into the two copies and the manifest. Nothing here writes to Lark.
//
// Exit: 0 read (complete or not: the JSON says) · 2 configuration · 3 Lark refused or did not answer.

import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { execFile } from 'node:child_process';
import { readJson, writeJsonAtomic, makeLog, homePaths, ensurePrivateDir } from '#shared/util.mjs';
import { createLark } from '#shared/lark.mjs';
import { createWiki, walk, plainLines, HEADER_RE } from '../auditor/daemon/wiki.mjs';

const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : null; };
const readSecret = (cfg) => new Promise((resolve) => {
  execFile(cfg.security_bin || '/usr/bin/security', ['find-generic-password', '-s', cfg.keychain_service, '-a', cfg.keychain_account, '-w'],
    { timeout: 30_000 }, (err, stdout) => resolve(err ? null : String(stdout).replace(/\n$/, '')));
});

function say(out, obj, code) {
  writeJsonAtomic(out, obj);
  return code;
}

async function main() {
  const home = arg('--auditor-home');
  const root = arg('--root');
  const pages = arg('--pages');
  const out = arg('--out');
  if (!home || !root || !pages || !out) {
    process.stderr.write('usage: node export.mjs --auditor-home <home> --root <token> --pages <folder> --out <file.json>\n');
    return 2;
  }
  const cfg = readJson(join(home, 'config.json'), null);
  if (!cfg) return say(out, { ok: false, why: `no Auditor is configured in ${home}` }, 2);
  const paths = { ...homePaths(home), larkConfig: cfg.lark_config_dir, token: join(home, 'state', 'handover-token.json') };
  ensurePrivateDir(paths.state);
  if (cfg.lark_config_dir) ensurePrivateDir(cfg.lark_config_dir);
  const log = makeLog(join(cfg.log_dir || join(home, 'logs'), 'handover.log'));
  const secret = await readSecret(cfg);
  if (!secret) return say(out, { ok: false, why: `the Keychain item ${cfg.keychain_service} / ${cfg.keychain_account} could not be read` }, 2);
  const lark = createLark({ cfg, paths, secret, log });
  const raw = new Map();
  const base = createWiki({ call: (args) => lark.call(args), baseUrl: cfg.base_url });
  const wiki = { ...base, async content(token) { const c = await base.content(token); raw.set(token, c); return c; } };
  let w;
  try {
    w = await walk(wiki, root, { log });
  } catch (err) {
    return say(out, { ok: false, why: `Lark refused or did not answer (${err.larkCode ?? err.code ?? err.name})` }, 3);
  }
  if (!w.ok) return say(out, { ok: false, why: w.why }, w.why === 'error' ? 3 : 0);
  if (!existsSync(pages)) mkdirSync(pages, { recursive: true, mode: 0o700 });
  const nodes = w.nodes.map((n) => {
    const e = {
      token: n.token, parent: n.parent || '', depth: n.depth, title: n.title || '', owner: n.owner || '', objType: n.objType || '',
      sharing: n.sharing?.value ?? (n.sharing?.denied ? 'denied' : 'unread'),
    };
    if (n.page) {
      const head = HEADER_RE.exec(plainLines(raw.get(n.token))[0] || '');
      Object.assign(e, { fingerprint: n.page.fingerprint, published: n.page.published, author: head ? head[1].trim() : '',
        reviewed: n.page.reviewed, hash: n.page.hash, file: `pages/${n.token}.xml` });
      writeFileSync(join(pages, `${n.token}.xml`), raw.get(n.token) ?? '', { mode: 0o600 });
    }
    if (n.pageError) e.readError = n.pageError;
    return e;
  });
  return say(out, { ok: true, space: w.space, complete: w.complete, nodes }, 0);
}

main().then((code) => process.exit(code), (err) => { process.stderr.write(`export: ${err?.stack || err}\n`); process.exit(3); });
