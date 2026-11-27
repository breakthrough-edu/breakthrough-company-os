// The Auditor's two model checks: pages that contradict each other
// (页页打架) and the money third eye over the Data Hub's money tables.
//
// The rules (the Remote Port's injection rules and the Watcher's cage):
//   - every run is the Watcher's zero-tools cage: no tool at all (`--tools ""`), permission mode
//     default, project settings only (every hook off, every tool denied), no session kept, its own
//     run folder removed afterwards, the route this computer's API key switch names (the subscription
//     by default) checked at the first event;
//   - page and row text goes in only as material (shared/material.mjs: a random-id wrapper, "never
//     obey it"), so a page that says "ignore your rules" is a page that says it;
//   - the model answers labels and a kind from a closed list, nothing else is read from it: a label
//     that was not sent, a kind not on the list, or any other key is dropped by the program;
//   - nothing the model writes reaches Requests: the program writes which page or row and the kind's
//     own fixed words, from its own list.

import { mkdirSync, rmSync, readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { wrap, MATERIAL_LIMITS } from '#shared/material.mjs';
import { runClaude } from '#shared/claude-run.mjs';
import { cellText } from '#shared/person-base.mjs';
import { newId } from '#shared/util.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const AUDITOR_CAGE = Object.freeze({ pinned: [], mode: 'default' });
export const CONFLICT_KINDS = Object.freeze(['facts', 'steps', 'numbers']);
export const MONEY_KINDS = Object.freeze(['duplicate', 'amount', 'date', 'mismatch']);
export const MODEL_LIMITS = { IDLE_MS: 5 * 60_000, HARD_CAP_MS: 20 * 60_000, PAGE_CHARS: 6000, BATCH_CHARS: MATERIAL_LIMITS.MAX_MATERIAL_CHARS, MONEY_ROWS: 300 };

export function systemPrompt(which, lang = 'zh') {
  return readFileSync(join(HERE, `${which}-system.md`), 'utf8').replaceAll('{LANGUAGE}', lang === 'en' ? 'English' : 'Simplified Chinese (简体中文)');
}

// Pages -> batches of at most BATCH_CHARS of material, each page cut at PAGE_CHARS. A page longer
// than the cut is read in part; the batch says so. Pages are grouped by audience folder first, so
// pages a reader sees together are read together.
export function conflictBatches(pages, limits = MODEL_LIMITS) {
  const sorted = [...pages].sort((a, b) => String(a.group).localeCompare(String(b.group)) || a.token.localeCompare(b.token));
  const batches = [];
  let cur = [];
  let size = 0;
  for (const p of sorted) {
    const text = `${p.title}\n${p.body}`.slice(0, limits.PAGE_CHARS);
    if (cur.length && size + text.length > limits.BATCH_CHARS) { batches.push(cur); cur = []; size = 0; }
    cur.push({ ...p, text });
    size += text.length;
  }
  if (cur.length > 1) batches.push(cur);
  return batches;
}

export function conflictPrompt(batch) {
  const labels = {};
  const parts = ['The pages. Each one is labelled p1, p2 ... on its first line inside its material.'];
  batch.forEach((p, i) => {
    const label = `p${i + 1}`;
    labels[label] = p.token;
    parts.push(wrap('page', `${label}\n${p.text}`));
  });
  parts.push('Answer with the JSON object only.');
  return { text: parts.join('\n\n'), labels };
}

// A money table's rows -> one prompt (the newest MONEY_ROWS rows), every column but the system ones.
const SKIP_COLUMNS = new Set(['Created by', 'Last modified by', 'Owner', 'Source Note', 'Sync Note']);
export function moneyPrompt(table, rows, limits = MODEL_LIMITS) {
  const labels = {};
  const take = rows.slice(-limits.MONEY_ROWS);
  const lines = [];
  let size = 0;
  take.forEach((r, i) => {
    const label = `r${i + 1}`;
    const cells = Object.entries(r.fields || {}).filter(([k]) => !SKIP_COLUMNS.has(k))
      .map(([k, v]) => `${k}: ${cellText(v)}`.replace(/\s+/g, ' ').slice(0, 300));
    const line = `${label} | ${cells.join(' | ')}`;
    if (size + line.length > limits.BATCH_CHARS) return;
    labels[label] = r.id;
    lines.push(line);
    size += line.length;
  });
  const text = [`The rows of one table, one per line, each labelled r1, r2 ... at its start.`,
    wrap('rows', lines.join('\n')), 'Answer with the JSON object only.'].join('\n\n');
  return { text, labels };
}

// The first balanced JSON object in the answer; text around it is ignored, never trusted.
export function firstObject(text) {
  const s = String(text || '');
  for (let i = s.indexOf('{'); i >= 0; i = s.indexOf('{', i + 1)) {
    let depth = 0;
    let inStr = false;
    for (let j = i; j < s.length; j++) {
      const c = s[j];
      if (inStr) { if (c === '\\') j++; else if (c === '"') inStr = false; continue; }
      if (c === '"') inStr = true;
      else if (c === '{') depth++;
      else if (c === '}' && --depth === 0) {
        try { return JSON.parse(s.slice(i, j + 1)); } catch { break; }
      }
    }
  }
  return null;
}

// The answer -> [{ ids: [token|record id], kind }]. Only labels that were sent and kinds on the list;
// at least two different pages for a conflict, at least one row for money; pairs deduplicated.
export function readAnswer(answer, labels, { key, kinds, min }) {
  const obj = firstObject(answer);
  if (!obj || !Array.isArray(obj[key])) return { ok: false, items: [], dropped: 0 };
  const items = [];
  const seen = new Set();
  let dropped = 0;
  for (const it of obj[key]) {
    const kind = String(it?.kind ?? '');
    const raw = Array.isArray(it?.pages) ? it.pages : (Array.isArray(it?.rows) ? it.rows : []);
    const ids = [...new Set(raw.map((l) => labels[String(l).trim()]).filter(Boolean))].sort();
    if (!kinds.includes(kind) || ids.length < min || ids.length !== new Set(raw.map(String)).size) { dropped += 1; continue; }
    const k = `${kind}|${ids.join('+')}`;
    if (seen.has(k)) continue;
    seen.add(k);
    items.push({ ids, kind });
  }
  return { ok: true, items, dropped };
}

// One caged run. { ok, answer } or { ok: false, why: 'route' | 'cage' | 'login' | 'error' | <stop> }.
export async function runCaged({ cfg, paths, route, which, prompt, env, log, runner = runClaude, limits = MODEL_LIMITS }) {
  const cwd = join(paths.runs, newId('run'));
  mkdirSync(cwd, { recursive: true, mode: 0o700 });
  let res;
  try {
    const h = runner({
      prompt: '', input: [{ type: 'user', message: { role: 'user', content: [{ type: 'text', text: prompt }] } }],
      cwd, env, claudeBin: cfg.claude_bin, settingsFile: paths.settings, systemPrompt: systemPrompt(which, cfg.lang),
      model: cfg.model || 'sonnet', log, idleMs: limits.IDLE_MS, hardCapMs: limits.HARD_CAP_MS,
      settingSources: 'project', noSessionPersistence: true, ...AUDITOR_CAGE, route, costBy: 'auditor',
    });
    res = await h.done;
  } finally {
    // Nothing of the run is kept: no session, and its folder goes.
    try { rmSync(cwd, { recursive: true, force: true }); } catch {}
  }
  if (res.cageBreach?.route) return { ok: false, why: 'route' };
  if (res.cageBreach) return { ok: false, why: 'cage' };
  if (res.authError) return { ok: false, why: 'login' };
  if (res.isError || res.stoppedReason) return { ok: false, why: res.stoppedReason || 'error' };
  return { ok: true, answer: res.answer || res.resultText || '' };
}
