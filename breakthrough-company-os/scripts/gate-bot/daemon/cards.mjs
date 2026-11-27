// The Gate bot's cards (a hard gate the kit ships with): the store on disk, and every card shape.
//
// The store (state/cards.json, 0600) holds each card the bot sent: who may press it (`to`, plus the
// Backup approver once they were sent it), where it was sent, its state, when it expires, and what the
// press acts on. A card is single use: the press is admitted by card-core (operator, chat, tap seen),
// the card is claimed on disk before anything runs, and a card found claimed at start goes back to
// pending and is never acted on without a new press (recoverClaimed).
//
// Every shape puts what the program checked on top and what the model drafted below it, marked as not
// checked. No link in a card body is one the model wrote: links come from the program (revealLinks
// shows any other address in full, as text; image links are neutralised by lark.mjs's renderCard).

import { readJson, writeJsonAtomic, newId, now, sha256, iso } from '#shared/util.mjs';
import { recoverClaimed } from '#shared/card-core.mjs';

export const CARD_LIMITS = { KEEP_MS: 30 * 24 * 3600_000, TAPS: 2000, BODY_CHARS: 2400, ROWS_ON_CARD: 20 };

export function createStore(file) {
  const S = readJson(file, null) || {};
  S.cards ||= {};
  S.taps ||= [];
  const save = () => {
    const cut = now() - CARD_LIMITS.KEEP_MS;
    for (const [id, c] of Object.entries(S.cards)) if ((c.created || 0) < cut && c.state !== 'pending') delete S.cards[id];
    if (S.taps.length > CARD_LIMITS.TAPS) S.taps.splice(0, S.taps.length - CARD_LIMITS.TAPS);
    writeJsonAtomic(file, S);
  };
  return {
    raw: S,
    save,
    taps: S.taps,
    add(card) {
      const c = { id: newId('card'), state: 'pending', created: now(), seq: 1, ...card };
      S.cards[c.id] = c;
      save();
      return c;
    },
    get: (id) => S.cards[id] || null,
    all: () => Object.values(S.cards),
    recover: (lastError) => recoverClaimed(Object.values(S.cards), lastError, save),
  };
}

// A short fingerprint of what a card shows; a press carries it back, so a card redrawn since cannot be
// pressed on its old content.
export const fingerprint = (o) => sha256(JSON.stringify(o)).slice(0, 12);

const btn = (text, value, type = 'default') => ({ text, value, type });
const cut = (s, n = CARD_LIMITS.BODY_CHARS) => (s.length > n ? `${s.slice(0, n)}\n…` : s);
// Cell text on a card: one line, no markdown that could pass for the program's own.
export const cellLine = (v) => String(v ?? '').replace(/[\r\n]+/g, ' ').replace(/[*_`#>|[\]]/g, (m) => `\\${m}`).slice(0, 300);

// [the menu] also works while Claude is down: one button per item that needs no words.
// On the free plan, when lines of this row wait for Pro, one plain line naming
// them and why, for every menu card. The words are line_grammar.gate_free_plan.menu_line[lang] (V.freeRule.menuLine),
// T.menuWaits while the synced schema lacks it or its line cannot name what waits. null on Pro or when nothing waits.
// Never "ask for a share" (go-organization check 5).
const WAIT_ORDER = ['creates', 'reads', 'changes', 'shows'];
export function waitsLine(T, V, lang) {
  if (!V?.free || !V.waiting?.size) return null;
  const groups = new Map();
  for (const g of V.grants || []) {
    if (!V.waiting.has(g.line)) continue;
    const on = g.verb === 'changes' && g.field ? `${g.table}: ${g.field}` : g.verb === 'shows' && g.view ? `${g.table}: ${g.view}` : g.table;
    if (!groups.has(g.verb)) groups.set(g.verb, []);
    if (on && !groups.get(g.verb).includes(on)) groups.get(g.verb).push(on);
  }
  const sep = T.waitsSep || { group: '; ', item: ', ' };
  const what = [...groups.keys()].sort((a, b) => WAIT_ORDER.indexOf(a) - WAIT_ORDER.indexOf(b))
    .map((v) => `${T.menuItem[v] || v}${groups.get(v).length ? ` (${groups.get(v).join(sep.item)})` : ''}`).join(sep.group);
  if (!what) return null;
  const fromSchema = V.freeRule?.menuLine?.[lang];
  const words = typeof fromSchema === 'string' && fromSchema.split('{what}').length === 2 ? fromSchema : T.menuWaits;
  // one line, markdown escaped like cellLine, but never cut: the why comes last and must be said whole
  return words.replace('{what}', () => what).replace(/[\r\n]+/g, ' ').replace(/[*_`#>|[\]]/g, (m) => `\\${m}`);
}

// A Mirror read is every row (read only, all rows), so its line says so and never "my own records".
// readsLine is the one wording, for the menu's list and for its buttons' numbered lines.
export const readsLine = (T, table, mirror) => (mirror ? T.readsAll(table) : `${T.menuItem.reads}: ${table}`);

// mirrors: the names of the tables in the menu that are Mirrors (said as every row); the caller has already
// left out any line the speaker may not use (a Mirror not ticked for a Staff speaker).
export function menuCard(T, menu, { lead = null, waits = null, mirrors = null } = {}) {
  const lines = [];
  if (lead) lines.push(lead);
  if (waits) lines.push(waits);
  if (menu.answers) lines.push(`- ${T.menuItem.answers}`);
  for (const t of menu.creates) lines.push(`- ${T.menuItem.creates}: ${t}`);
  for (const t of menu.reads) lines.push(`- ${readsLine(T, t, Boolean(mirrors?.has(t)))}`);
  for (const c of menu.changes) lines.push(`- ${T.menuItem.changes}: ${c.table}${c.field ? ` (${c.field})` : ''}`);
  if (menu.suggests) lines.push(`- ${T.menuItem.suggests}`);
  if (menu.reports) lines.push(`- ${T.menuItem.reports}`);
  for (const s of menu.shows) lines.push(`- ${T.menuItem.shows}: ${s.table} (${s.view})`);
  lines.push('', T.menuHint);
  return { title: T.menuTitle, template: 'blue', markdown: lines.join('\n') };
}

export function authCard(T, url, botName) {
  return { title: T.authTitle, template: 'orange', markdown: T.authBody(url, botName) };
}

// Fields with the program's marks. marks: { field: [why, ...] }.
function fieldLines(T, fields, marks = {}) {
  return Object.entries(fields).map(([k, v]) => {
    const m = (marks[k] || []).map((w) => `  ${w}`).join('');
    return `- **${cellLine(k)}**: ${cellLine(v)}${m}`;
  });
}

export function confirmCreateCard(T, c) {
  const p = c.payload;
  const top = [`**${T.checked}**`, `- ${T.createTitle(p.table)}`, `- ${p.level === 2 ? T.levelTwo(p.approverName || T.approverUnknown) : T.levelOne}`];
  const body = [`**${T.modelSaid}**`, ...fieldLines(T, p.fields, p.marks)];
  return {
    title: T.createTitle(p.table), template: 'orange',
    markdown: cut([...top, '', ...body].join('\n')),
    buttons: [btn(T.b.write, { c: c.id, a: 'write', fp: c.fp }, 'primary'), btn(T.b.edit, { c: c.id, a: 'edit', fp: c.fp }), btn(T.b.discard, { c: c.id, a: 'discard', fp: c.fp })],
  };
}

export function confirmChangeCard(T, c) {
  const p = c.payload;
  const top = [`**${T.checked}**`, `- ${T.changeTitle(p.table)} · ${p.link}`, `- ${p.level === 2 ? T.levelTwo(p.approverName || T.approverUnknown) : T.levelOne}`];
  const rows = Object.keys(p.set).map((k) => `- **${cellLine(k)}**: ${T.before} ${cellLine(p.before[k])} → ${T.after} ${cellLine(p.set[k])}${(p.marks?.[k] || []).map((w) => `  ${w}`).join('')}`);
  return {
    title: T.changeTitle(p.table), template: 'orange',
    markdown: cut([...top, '', `**${T.modelSaid}**`, ...rows].join('\n')),
    buttons: [btn(T.b.write, { c: c.id, a: 'write', fp: c.fp }, 'primary'), btn(T.b.discard, { c: c.id, a: 'discard', fp: c.fp })],
  };
}

export function pickCard(T, c) {
  const p = c.payload;
  const lines = [T.pickOne(p.rows.length)];
  p.rows.forEach((r, i) => lines.push(`${i + 1}. ${r.summary} · ${r.link}`));
  return {
    title: T.changeTitle(p.table), template: 'orange', markdown: cut(lines.join('\n')),
    buttons: p.rows.map((r, i) => btn(`${T.b.pick} ${i + 1}`, { c: c.id, a: 'pick', i, fp: c.fp })),
  };
}

// A small form with the closed fields (the Watcher's pattern): the press carries form_value.
export function editCard(T, c, cols) {
  const p = c.payload;
  const inputs = [];
  Object.keys(p.fields).forEach((name, i) => {
    const col = cols.find((x) => x.name === name) || { type: 'text' };
    inputs.push({ tag: 'markdown', content: cellLine(name) });
    if (col.options?.length && /select/.test(String(col.type))) {
      inputs.push({ tag: 'select_static', name: `f${i}`, options: col.options.map((o) => ({ text: { tag: 'plain_text', content: o }, value: o })), ...(col.options.includes(p.fields[name]) ? { initial_option: p.fields[name] } : {}) });
    } else {
      inputs.push({ tag: 'input', name: `f${i}`, default_value: String(p.fields[name] ?? ''), max_length: 1000 });
    }
  });
  inputs.push({ tag: 'button', name: 'save', text: { tag: 'plain_text', content: T.b.save }, type: 'primary', form_action_type: 'submit', behaviors: [{ type: 'callback', value: { c: c.id, a: 'save', fp: c.fp } }] });
  return { title: T.createTitle(p.table), template: 'orange', markdown: ' ', extra: [{ tag: 'form', name: 'fix', elements: inputs }] };
}

export function textFormCard(T, c, { title, label, action = 'submit' }) {
  return {
    title, template: 'orange', markdown: label,
    extra: [{ tag: 'form', name: 'words', elements: [
      { tag: 'input', name: 'words', max_length: 2000, required: false },
      { tag: 'button', name: 'go', text: { tag: 'plain_text', content: T.b.submit }, type: 'primary', form_action_type: 'submit', behaviors: [{ type: 'callback', value: { c: c.id, a: action, fp: c.fp } }] },
    ] }],
  };
}

export function confirmWordsCard(T, c) {
  const p = c.payload;
  const top = [`**${T.checked}**`, `- ${T.goesTo(p.toName)}`];
  if (p.kind === 'suggest') top.push(`- ${T.page}: ${p.pageTitle ? cellLine(p.pageTitle) : T.pageUnknown}`);
  return {
    title: p.kind === 'suggest' ? T.suggestTitle : T.reportTitle, template: 'orange',
    markdown: cut([...top, '', `**${T.yourWords}**`, cellLine(p.words)].join('\n')),
    buttons: [btn(T.b.submit, { c: c.id, a: 'write', fp: c.fp }, 'primary'), btn(T.b.discard, { c: c.id, a: 'discard', fp: c.fp })],
  };
}

export function approveCard(T, c) {
  const p = c.payload;
  const rows = p.record
    ? Object.keys(p.fields).map((k) => `- **${cellLine(k)}**: ${T.before} ${cellLine(p.before?.[k])} → ${T.after} ${cellLine(p.fields[k])}`)
    : fieldLines(T, p.fields);
  return {
    title: T.approveTitle(p.table), template: 'orange',
    markdown: cut([T.approveBody(p.speakerName, p.table, p.record), ...rows].join('\n')),
    extra: [{ tag: 'form', name: 'why', elements: [
      { tag: 'input', name: 'reason', max_length: 500, required: false, placeholder: { tag: 'plain_text', content: T.reasonLabel } },
      { tag: 'button', name: 'yes', text: { tag: 'plain_text', content: T.b.approve }, type: 'primary', form_action_type: 'submit', behaviors: [{ type: 'callback', value: { c: c.id, a: 'approve', fp: c.fp } }] },
      { tag: 'button', name: 'no', text: { tag: 'plain_text', content: T.b.decline }, type: 'danger', form_action_type: 'submit', behaviors: [{ type: 'callback', value: { c: c.id, a: 'decline', fp: c.fp } }] },
    ] }],
  };
}

// A finished card: green done, grey not done, red failed; an Undo button while it may be used.
export function doneCard(title, markdown, { template = 'green', undo = null, T = null } = {}) {
  return { title, template, markdown, buttons: undo && T ? [btn(T.b.undo, undo)] : [] };
}

export function rowsCard(T, { title, cols, rows, more, url, readAt }) {
  const shown = cols.slice(0, 6);
  const lines = [T.rowsCount(rows.length, more), ''];
  if (!rows.length) lines.push(T.noRows);
  for (const r of rows.slice(0, CARD_LIMITS.ROWS_ON_CARD)) {
    lines.push(`- ${shown.map((c) => `${cellLine(c)}: ${cellLine(r.text[c])}`).join(' · ')}${r.link ? ` · ${r.link}` : ''}`);
  }
  lines.push('', T.readAt(readAt?.text ?? readAt, readAt?.zone || null, Boolean(readAt?.computer)));
  if (url) lines.push(T.openInLark(url));
  return { title, template: 'blue', markdown: cut(lines.join('\n')) };
}

// The answer in the group: the AI's text (marked), then each source in words (title, author,
// review date; no link, since staff may not open it), the open-CR line, and the buttons that are on.
export function answerCard(T, c, { suggests, reports }) {
  const p = c.payload;
  const lines = [p.answer, '', `**${T.sources}**`];
  for (const s of p.sources) {
    lines.push(`- ${cellLine(s.title)} · ${T.author} ${cellLine(s.author || '?')} · ${s.reviewed ? `${T.reviewed} ${cellLine(s.reviewed)}` : T.notReviewed}${s.openCr ? ` · ${T.openCr}` : ''}`);
  }
  lines.push('', `_${T.answerNote}_`);
  const buttons = [];
  if (suggests) buttons.push(btn(T.b.suggest, { c: c.id, a: 'suggest' }));
  if (reports) buttons.push(btn(T.b.report, { c: c.id, a: 'report' }));
  return { title: T.menuItem.answers, template: 'blue', markdown: cut(lines.join('\n')), buttons };
}

// The read time in the Base's own time zone, named; the computer's own zone when the
// Base's could not be read (named too). Never UTC printed with no zone (a live test once read 06:23 for 14:23).
// `computer` is true when the zone is the computer's, not the Base's; the card says so.
export const computerZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
export function stamp(zone = null, at = now()) {
  const tz = zone || computerZone();
  try {
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(new Date(at)).map((p) => [p.type, p.value]));
    return { text: `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`, zone: tz, computer: !zone };
  } catch { return { text: iso().replace('T', ' ').slice(0, 16), zone: 'UTC', computer: !zone }; }
}

// A date cell as a person reads it: Lark's ISO text in the Base's zone ("2026-11-22T00:00:00.000+08:00")
// becomes the plain day, or the day and the minute when it holds a time. Anything else is left as it is.
export function plainDate(text) {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/.exec(String(text ?? '').trim());
  if (!m) return text;
  return m[2] === '00' && m[3] === '00' ? m[1] : `${m[1]} ${m[2]}:${m[3]}`;
}
