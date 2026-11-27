// Drafting: the model drafts, the program reads and writes.
//
// The model gets ZERO tools (probed on Claude Code 2.1.310: `--tools ''` starts with
// `tools: []`, and an image handed in as a stream-json image block is read). Every message is
// wrapped as material it cannot close. It answers with one JSON object over closed columns; the
// program throws away anything else, then marks what a person must look at first, by rules the
// program applies, not the model:
//   1 image      a field read off a photo or a scan
//   2 not-found  a value that is not in the cited messages' own text
//   3 check      a choice not among the column's options, a number or date that does not parse,
//                an empty key column
//   4 model      the model says it is unsure, with its reason
//   5 duplicate  the record's natural key matches an open draft or a row already in the table
//   6 class      a money or outward record (always looked at first)
// Money records are read twice: a second run, on another model, sees only the
// original messages and never the first answer; the program compares them field by field.

import { readFileSync, statSync, mkdirSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { wrap } from '#shared/material.mjs';
import { runClaude } from '#shared/claude-run.mjs';
import { newId } from '#shared/util.mjs';
import { firstObject, norm, numberIn, ymdOf, dateFoundIn, foundIn, checkValue, keyOf, showsTime, dateKey, sameValue, addressesAI } from '#shared/drafting.mjs';

// Lifted to shared/drafting.mjs (the Gate bot checks drafts the same way); given out
// here under the same names, so every caller of this file is unchanged.
export { firstObject, ymdOf, dateFoundIn, checkValue, keyOf, showsTime, dateKey, sameValue, addressesAI };

const HERE = dirname(fileURLToPath(import.meta.url));

// The Watcher's cage: no tool at all, the plainest permission mode. Anything more loaded at
// system/init is a breach and the run is thrown away (the shared runner's check).
export const WATCHER_CAGE = Object.freeze({ pinned: [], mode: 'default' });

export const DRAFT_LIMITS = {
  SETTLE_MS: 45_000,          // a burst settles after this much quiet...
  BURST_MAX_MS: 180_000,      // ...or this long after its first message
  IDLE_MS: 5 * 60_000,
  HARD_CAP_MS: 15 * 60_000,
  MAX_IMAGES: 8,
  MAX_IMAGE_BYTES: 4 * 1024 * 1024,
  PDF_FLOOR_CHARS_PER_PAGE: 40,
  QUOTE_CHARS: 300,
};

const MIME = { '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.gif': 'image/gif' };

// [the ladder] a PDF by its own text layer (macOS PDFKit, stock; under launchd still to be proven
// live). Under the floor it is a scan, and goes to the model as a document to look at.
export function pdfText(path, { timeoutMs = 30_000 } = {}) {
  const js = `ObjC.import('PDFKit'); const d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(${JSON.stringify(path)}));
    d ? JSON.stringify({ pages: d.pageCount, text: ObjC.unwrap(d.string) || '' }) : JSON.stringify({ pages: 0, text: '' })`;
  return new Promise((resolve) => {
    execFile('/usr/bin/osascript', ['-l', 'JavaScript', '-e', js], { timeout: timeoutMs, maxBuffer: 16 * 1024 * 1024 }, (err, out) => {
      if (err) return resolve({ pages: 0, text: '' });
      try { resolve(JSON.parse(out)); } catch { resolve({ pages: 0, text: '' }); }
    });
  });
}

// Settle each item's reading before the prompt is built: text stays text, a PDF with a text layer
// becomes text, a photo or a scan becomes something to look at, voice and video are not read.
export async function readLadder(items, { pdf = pdfText, limits = DRAFT_LIMITS } = {}) {
  for (const m of items) {
    m.look = null; m.notRead = null;
    if (m.missingMedia) { m.notRead = 'missing'; continue; }
    if (m.kind === 'voice' || m.kind === 'video') { m.notRead = m.kind; continue; }
    if (m.kind === 'image' || m.kind === 'sticker') {
      const mime = MIME[m.media?.ext];
      if (!mime) { m.notRead = 'format'; continue; }
      if (statSync(m.media.path).size > limits.MAX_IMAGE_BYTES) { m.notRead = 'too-big'; continue; }
      m.look = { type: 'image', mime };
      continue;
    }
    if (m.kind === 'pdf') {
      const got = await pdf(m.media.path);
      const per = got.pages ? got.text.trim().length / got.pages : 0;
      if (per >= limits.PDF_FLOOR_CHARS_PER_PAGE) { m.pdfText = got.text; m.kind = 'pdf'; }
      else if (statSync(m.media.path).size <= limits.MAX_IMAGE_BYTES) { m.kind = 'scan'; m.look = { type: 'document', mime: 'application/pdf' }; }
      else m.notRead = 'too-big';
      continue;
    }
    if (m.kind === 'document' || m.kind === 'other') m.notRead = 'format';
  }
  return items;
}

const fmtTime = (ms) => (ms ? new Date(ms).toISOString().replace('T', ' ').slice(0, 16) : '');
export const ownText = (m) => (m.kind === 'pdf' && m.pdfText ? `${m.text}\n${m.pdfText}` : m.text);

// The prompt. What the program knows comes as plain lines; every word a person sent comes wrapped.
// `withContext: false` is the second, independent read of a money record: the original only.
export function buildPrompt({ channel, tables, burst, context = [], withContext = true, limits = DRAFT_LIMITS }) {
  const lines = [];
  lines.push(`Channel: ${channel}`);
  lines.push('Tables you may draft into, with every column you may fill (no other column exists):');
  for (const t of tables) {
    lines.push(JSON.stringify({ table: t.table, columns: t.columns.map((c) => ({ name: c.name, type: c.type, ...(c.options?.length ? { options: c.options } : {}) })), key: t.natural_key || [] }));
  }
  for (const t of tables) {
    for (const ex of t.examples || []) lines.push(wrap(`an example of a message that becomes one ${t.table}`, ex));
  }
  if (withContext && context.length) {
    lines.push('Earlier messages in this channel, for context only. Do not draft from these:');
    lines.push(wrap('context, do not draft from this', context.map((m) => `[${fmtTime(m.sentAt)}] ${m.sender}: ${m.text}`).join('\n')));
  }
  lines.push('The new messages. Draft only from these. Cite each by its label (m1, m2 ...), the first word of its head line:');
  // One id per message, given by the program (live: Sonnet cited the wrapper's own id in 2 of 3
  // runs). The label is what the model is told to cite; the wrapper id of this run and the message's
  // own id map back too, so `cite` turns any of the three into the message id. wrap() is untouched
  // (the Remote Port's prompt stays byte for byte); only its id argument is chosen here.
  const images = [];
  const cite = {};
  let n = 0;
  for (const m of burst) {
    if (m.notRead) continue;
    if (m.look && images.length >= limits.MAX_IMAGES) continue;
    n += 1;
    const label = `m${n}`;
    const wid = randomBytes(4).toString('hex');
    Object.assign(cite, { [label]: m.id, [wid]: m.id, [m.id]: m.id });
    const head = `${label} · ${m.sender} · ${fmtTime(m.sentAt)} · ${m.kind}`;
    if (m.look) {
      images.push({ id: m.id, path: m.media.path, ...m.look });
      lines.push(wrap('message', `${head}\n${m.text ? m.text + '\n' : ''}(the ${m.look.type === 'image' ? 'image' : 'scanned document'} for this message follows as attachment ${images.length})`, wid));
    } else {
      lines.push(wrap('message', `${head}\n${ownText(m)}`, wid));
    }
  }
  return { text: lines.join('\n\n'), images, cite };
}

// The stream-json user message: the text, then each image or scanned PDF as its own block.
export function toInput({ text, images }) {
  const content = [{ type: 'text', text }];
  for (const im of images) {
    const data = readFileSync(im.path).toString('base64');
    content.push(im.type === 'image'
      ? { type: 'image', source: { type: 'base64', media_type: im.mime, data } }
      : { type: 'document', source: { type: 'base64', media_type: im.mime, data } });
  }
  return [{ type: 'user', message: { role: 'user', content } }];
}

// Closed columns only. A draft for an unknown table, citing no new message, or with no field left
// is dropped, counted in `dropped` with its reason (the caller logs it and never lets its message
// pass as "not a record"); a column the table does not have is dropped and the draft says so.
// `cite` (from buildPrompt) maps a label, this run's wrapper id or a message id to the message id.
export function parseAnswer(text, { tables, burstIds, cite = null }) {
  const o = firstObject(text);
  if (!o || !Array.isArray(o.drafts)) return { ok: false, error: 'the answer held no drafts object' };
  const ids = new Set(burstIds);
  const resolve = (x) => { const id = cite ? cite[String(x).trim()] : String(x); return id && ids.has(id) ? id : null; };
  const drafts = [];
  const lost = { table: 0, citation: 0, fields: 0 };
  for (const d of o.drafts) {
    if (!d || typeof d !== 'object') { lost.fields += 1; continue; }
    const t = tables.find((x) => x.table === d.table);
    const from = Array.isArray(d.from) ? [...new Set(d.from.map(resolve).filter(Boolean))] : [];
    if (!t) { lost.table += 1; continue; }
    if (!from.length) { lost.citation += 1; continue; }
    if (!d.fields || typeof d.fields !== 'object') { lost.fields += 1; continue; }
    const cols = new Set(t.columns.map((c) => c.name));
    const fields = {}; const dropped = [];
    for (const [k, v] of Object.entries(d.fields)) {
      if (!cols.has(k)) { dropped.push(k); continue; }
      if (v === null || v === undefined || v === '') continue;
      // Live answers give a number as a JSON number or as a string, run to run: one shape here.
      fields[k] = typeof v === 'object' ? JSON.stringify(v) : String(v);
    }
    if (!Object.keys(fields).length) { lost.fields += 1; continue; }
    const unsure = Array.isArray(d.unsure) ? d.unsure.filter((u) => u && cols.has(u.field)).map((u) => ({ field: u.field, why: String(u.why || '').slice(0, 160) })) : [];
    drafts.push({ table: t.table, fields, from, dropped, modelUnsure: unsure });
  }
  const notRecords = Array.isArray(o.not_records) ? [...new Set(o.not_records.map(resolve).filter(Boolean))] : [];
  const nDropped = lost.table + lost.citation + lost.fields;
  return { ok: true, drafts, notRecords, dropped: lost, nDropped };
}

// The program's marks. `open` are rows already drafted and not written; `existing` the natural keys
// already in each table (table -> Map(key -> record id)).
export function markRows(drafts, { burst, tables, open = [], existing = new Map() }) {
  const byId = new Map(burst.map((m) => [m.id, m]));
  return drafts.map((d) => {
    const t = tables.find((x) => x.table === d.table);
    const cited = d.from.map((id) => byId.get(id)).filter(Boolean);
    const text = cited.filter((m) => !m.look).map(ownText).join('\n');
    const looked = cited.some((m) => m.look);
    const unsure = [];
    const sentAts = cited.filter((m) => !m.look).map((m) => Number(m.sentAt));
    for (const [f, v] of Object.entries(d.fields)) {
      const col = t.columns.find((c) => c.name === f);
      if (!foundIn(v, text, { col, sentAts })) unsure.push({ field: f, rule: looked ? 'image' : 'not-found' });
      const bad = col && checkValue(v, col);
      if (bad) unsure.push({ field: f, rule: 'check', why: bad });
    }
    for (const k of t.natural_key || []) if (!(k in d.fields)) unsure.push({ field: k, rule: 'check', why: 'empty, and it is how this record is told apart' });
    for (const u of d.modelUnsure) unsure.push({ field: u.field, rule: 'model', why: u.why });
    if (d.dropped.length) unsure.push({ field: null, rule: 'check', why: `the model gave column(s) this table does not have, left out: ${d.dropped.join(', ')}` });
    const key = keyOf(d.fields, t.natural_key);
    let dup = null;
    if (key) {
      const o = open.find((r) => r.table === d.table && r.key === key);
      const e = existing.get(d.table)?.get(key);
      if (o) dup = { kind: 'open', row: o.id };
      else if (e) dup = { kind: 'table', record: e };
      if (dup) unsure.push({ field: null, rule: 'duplicate' });
    }
    const classes = t.classes || [];
    return {
      id: newId('row'), table: d.table, table_id: t.table_id, fields: d.fields, from: d.from, key, dup,
      unsure, money: classes.includes('money'), outward: classes.includes('outward'),
      fromImage: looked, sender: cited[0]?.sender || '', sentAt: cited[0]?.sentAt || null,
      toAI: cited.some((m) => addressesAI(ownText(m))), source: cited[0]?.source || null,
      keys: cited.map((m) => ({ id: m.id, hash: m.hash || null, key: m.key || null })),
      quote: cited.map((m) => m.text).join('\n').slice(0, DRAFT_LIMITS.QUOTE_CHARS),
    };
  });
}

// The second read of a money record against the first, field by field. A row the second read did not
// find at all is marked as a whole. Both answers go on the card.
export function compareReads(rows, second, tables) {
  for (const r of rows.filter((x) => x.money)) {
    const t = tables.find((x) => x.table === r.table);
    const key = (ids) => ids.slice().sort().join();
    const twin = second.find((d) => d.table === r.table && key(d.from) === key(r.from))
      || second.find((d) => d.table === r.table && d.from.some((f) => r.from.includes(f)));
    r.secondRead = twin ? twin.fields : null;
    if (!twin) { r.unsure.push({ field: null, rule: 'reads-differ', why: 'the second read found no such record' }); continue; }
    for (const f of new Set([...Object.keys(r.fields), ...Object.keys(twin.fields)])) {
      const col = t?.columns.find((c) => c.name === f);
      if (!sameValue(r.fields[f] ?? '', twin.fields[f] ?? '', col)) {
        r.unsure.push({ field: f, rule: 'reads-differ', first: String(r.fields[f] ?? ''), second: String(twin.fields[f] ?? '') });
      }
    }
  }
  return rows;
}

export function systemPrompt(lang = 'zh') {
  return readFileSync(join(HERE, 'draft-system.md'), 'utf8').replaceAll('{LANGUAGE}', lang === 'en' ? 'English' : 'Simplified Chinese (简体中文)');
}

// One drafting run. Returns { ok, answer } or { ok: false, why, authError, cage, route }.
// route: this computer's Claude route (claude-route.mjs); a run that comes up on the
// other one is stopped at its first event and comes back as why 'route'.
export async function runModel({ cfg, paths, prompt, model, env, log, route, runner = runClaude, limits = DRAFT_LIMITS }) {
  const cwd = join(paths.runs, newId('run'));
  mkdirSync(cwd, { recursive: true, mode: 0o700 });
  const h = runner({
    prompt: '', input: toInput(prompt), cwd, env, claudeBin: cfg.claude_bin, settingsFile: paths.settings,
    systemPrompt: systemPrompt(cfg.lang), model, log, idleMs: limits.IDLE_MS, hardCapMs: limits.HARD_CAP_MS,
    settingSources: 'project', noSessionPersistence: true, ...WATCHER_CAGE, route, costBy: 'watcher',
  });
  const res = await h.done;
  // The run's folder held nothing but the run (no session is kept): it goes, so no message
  // outlives the run on disk outside the ledger's context file.
  try { rmSync(cwd, { recursive: true, force: true }); } catch {}
  if (res.cageBreach?.route) return { ok: false, why: 'route', route: res.cageBreach.route };
  if (res.cageBreach) return { ok: false, why: 'cage', cage: res.cageBreach };
  if (res.authError) return { ok: false, why: 'login', authError: true };
  if (res.isError || res.stoppedReason) return { ok: false, why: res.stoppedReason || 'error' };
  return { ok: true, answer: res.answer || res.resultText || '' };
}
