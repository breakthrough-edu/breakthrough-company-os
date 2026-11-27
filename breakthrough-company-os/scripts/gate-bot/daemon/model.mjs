// One model run for the Gate bot: the Watcher's cage, no tool at all.
//
// `--tools ''`, `--strict-mcp-config`, `--setting-sources project`, permission mode `default`, no
// session persistence, the machine's own settings file (hooks off, every tool denied), and this
// computer's Claude route. Anything more at system/init, or the other route, throws the
// run away before the model reads a word (the shared runner's checkCage and checkInit). Each run is
// one stand-alone prompt: the model keeps nothing between messages.
//
// The model answers with one JSON object over closed fields; the caller checks every value against
// lists the program built. An answer that holds no object is kept under the bot user only (state/
// unparsed, 0600) and never logged.

import { readFileSync, mkdirSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { runClaude } from '#shared/claude-run.mjs';
import { firstObject } from '#shared/drafting.mjs';
import { newId, writeJsonAtomic } from '#shared/util.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));

export const GATE_CAGE = Object.freeze({ pinned: [], mode: 'default' });
export const MODEL_LIMITS = { IDLE_MS: 5 * 60_000, HARD_CAP_MS: 10 * 60_000 };
export const KINDS = ['route', 'pick-pages', 'answer', 'draft-create', 'draft-filter', 'draft-change'];

export function systemPrompt(kind, lang = 'zh') {
  if (!KINDS.includes(kind)) throw new TypeError(`no prompt for ${kind}`);
  const common = readFileSync(join(HERE, 'prompts', 'common.md'), 'utf8');
  const own = readFileSync(join(HERE, 'prompts', `${kind}.md`), 'utf8');
  return `${common}\n\n${own}`.replaceAll('{LANGUAGE}', lang === 'en' ? 'English' : 'Simplified Chinese (简体中文)');
}

// Returns { ok: true, obj } or { ok: false, why: 'route'|'cage'|'login'|'unparsed'|<stop>, ... }.
export async function runModel({ cfg, paths, kind, text, model, env, log, route, runner = runClaude, limits = MODEL_LIMITS }) {
  const cwd = join(paths.runs, newId('run'));
  mkdirSync(cwd, { recursive: true, mode: 0o700 });
  const h = runner({
    prompt: '', input: [{ type: 'user', message: { role: 'user', content: [{ type: 'text', text }] } }],
    cwd, env, claudeBin: cfg.claude_bin, settingsFile: paths.settings, systemPrompt: systemPrompt(kind, cfg.lang), model, log,
    idleMs: limits.IDLE_MS, hardCapMs: limits.HARD_CAP_MS, settingSources: 'project', noSessionPersistence: true,
    ...GATE_CAGE, route, costBy: 'gate-bot',
  });
  const res = await h.done;
  try { rmSync(cwd, { recursive: true, force: true }); } catch {}
  if (res.cageBreach?.route) return { ok: false, why: 'route', route: res.cageBreach.route };
  if (res.cageBreach) return { ok: false, why: 'cage', cage: res.cageBreach };
  if (res.authError) return { ok: false, why: 'login' };
  if (res.isError || res.stoppedReason) return { ok: false, why: res.stoppedReason || 'error' };
  const answer = res.answer || res.resultText || '';
  const obj = firstObject(answer);
  if (!obj) {
    const id = newId('unparsed');
    try { writeJsonAtomic(join(paths.state, 'unparsed', `${id}.json`), { kind, answer: answer.slice(0, 20000) }); } catch {}
    log('model.unparsed', { kind, id, chars: answer.length });
    return { ok: false, why: 'unparsed' };
  }
  log('model.ok', { kind });
  return { ok: true, obj };
}

// A model's own text shown to people: any web address it wrote is shown as code (never a link Lark
// would open), and its markdown cannot pose as the program's headings.
export function plainModelText(s, max = 3000) {
  return String(s ?? '').slice(0, max)
    .replace(/`/g, "'")
    .replace(/\b((?:https?|lark|applink):\/\/[^\s)>\]]+)/gi, '`$1`')
    .replace(/^#+\s*/gm, '');
}
