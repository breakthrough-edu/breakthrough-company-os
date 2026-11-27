// What a model drafted, checked by the program. Lifted out of the
// Watcher's daemon/draft.mjs so the Gate bot checks a draft the same way without
// importing from the Watcher's folder: the first JSON object in an answer (bare text around it is
// never trusted), a value found in the person's own words (dates and numbers by their meaning),
// a value against its column (options, numbers, dates), a natural key, two values compared as the
// cell would hold them, and the hint that a message talks to the AI. The Watcher's draft.mjs
// imports these and gives them out under the same names, so its callers did not change.
//
//   firstObject(text)                    the first balanced JSON object, or null
//   norm(v), numberIn(v)                 the comparison form of a value; the number in it, or null
//   ymdOf(v), dateFoundIn(v, text, sentAts), foundIn(v, text, { col, sentAts })
//   checkValue(v, col)                   null, or why the value does not fit the column
//   keyOf(fields, key)                   a natural key, or null
//   showsTime(col), dateKey(v, col), sameValue(a, b, col)
//   addressesAI(text)                    a hint for the card, never a filter

// The first balanced JSON object in the answer; bare text around it is ignored, never trusted.
export function firstObject(text) {
  const s = String(text || '');
  for (let i = s.indexOf('{'); i >= 0; i = s.indexOf('{', i + 1)) {
    let depth = 0; let inStr = false; let esc = false;
    for (let j = i; j < s.length; j++) {
      const c = s[j];
      if (inStr) { if (esc) esc = false; else if (c === '\\') esc = true; else if (c === '"') inStr = false; continue; }
      if (c === '"') inStr = true;
      else if (c === '{') depth++;
      else if (c === '}' && --depth === 0) {
        try { const o = JSON.parse(s.slice(i, j + 1)); if (o && typeof o === 'object' && !Array.isArray(o)) return o; } catch {}
        break;
      }
    }
  }
  return null;
}

export const norm = (v) => String(v ?? '').normalize('NFKC').toLowerCase().replace(/[\s,，、:：;；()（）'"`]/g, '');
export const numberIn = (v) => { const n = Number(String(v).replace(/[^\d.\-]/g, '')); return Number.isFinite(n) && /\d/.test(String(v)) ? n : null; };
// [dates] A date column's value is the model's conversion of what people wrote: "11月25号",
// "26 Nov", "今天". The literal 2026-11-25 is rarely in the message (a live test: every converted date
// was flagged). For a date column the value counts as found when the text carries its day and month
// in a common form, or a relative day word that, counted from when the message was sent (local time:
// the daemon runs on the owner's own computer, in his zone), lands on that date.
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
const RELATIVE = [[/今天|今日|today|tdy/i, 0], [/明天|明日|tomorrow|tmr|tmrw/i, 1], [/后天|後天|day after tomorrow/i, 2],
  [/昨天|昨日|yesterday|ytd/i, -1], [/前天|day before yesterday/i, -2]];
export function ymdOf(value) {
  const m = String(value ?? '').trim().match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:$|[T\s])/);
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  return mo >= 1 && mo <= 12 && d >= 1 && d <= 31 ? { y, m: mo, d } : null;
}
const localYmd = (ms, plusDays = 0) => {
  const t = new Date(ms);
  const x = new Date(t.getFullYear(), t.getMonth(), t.getDate() + plusDays);
  return { y: x.getFullYear(), m: x.getMonth() + 1, d: x.getDate() };
};
export function dateFoundIn(value, text, sentAts = []) {
  const v = ymdOf(value);
  if (!v) return false;
  const raw = String(text ?? '').normalize('NFKC');
  const sent = sentAts.filter((x) => Number.isFinite(x) && x > 0);
  // A relative word, resolved from when the message was sent.
  for (const [rx, plus] of RELATIVE) {
    if (!rx.test(raw)) continue;
    if (sent.some((ms) => { const r = localYmd(ms, plus); return r.y === v.y && r.m === v.m && r.d === v.d; })) return true;
  }
  // The year, when the text gives none, must be close to when it was sent (a "25 Nov" never
  // becomes a date two years off without a flag).
  const years = sent.map((ms) => new Date(ms).getFullYear());
  if (!new RegExp(`(^|\\D)${v.y}(\\D|$)`).test(raw) && years.length && !years.some((y) => Math.abs(y - v.y) <= 1)) return false;
  const D = `0?${v.d}`; const M = `0?${v.m}`; const nb = '(?<!\\d)'; const na = '(?!\\d)';
  const mon = `${MONTHS[v.m - 1]}[a-z]*\\.?`;
  // Each form may carry a year (captured); a match counts only when every year it carries is the
  // value's. A form that names a month for the day must name the value's month: "11月25号" never
  // stands for 25 December.
  const Y = '(\\d{4})';
  const forms = [
    `${nb}${Y}\\s*[-/.年]\\s*${M}\\s*[-/.月]\\s*${D}${na}`,                          // 2026-11-25, 2026/11/25, 2026年11月25
    `${nb}${M}\\s*月\\s*${D}${na}`,                                                    // 11月25(号/日); a year before it is the form above
    `${nb}${D}\\s*[/.-]\\s*${M}${na}(?:\\s*[/.-]\\s*${Y}${na})?`,                          // 25/11, 25-11, 25.11, 25/11/2026 (day first)
    `${nb}${D}(?:st|nd|rd|th)?\\s*(?:of\\s*)?${mon}(?![a-z])(?:,?\\s*${Y}${na})?`,          // 25 Nov, 25th November 2026
    `(?<![a-z])${mon}\\s*${D}(?:st|nd|rd|th)?${na}(?:,?\\s*${Y}${na})?`,                    // Nov 25, November 25th, 2026
  ];
  if (v.d > 12) forms.push(`${nb}${M}\\s*/\\s*${D}${na}(?:\\s*/\\s*${Y}${na})?`);          // 11/25: day > 12 cannot be a month
  // A day with no month ("25号", "25日"): only when nothing names a month for it (not "11月25号",
  // not "Nov 25号"), and only for a date in the month it was sent or the next (local time).
  if (sent.some((ms) => { const a = localYmd(ms); const nx = a.m === 12 ? { y: a.y + 1, m: 1 } : { y: a.y, m: a.m + 1 };
    return (a.y === v.y && a.m === v.m) || (nx.y === v.y && nx.m === v.m); })) {
    forms.push(`(?<!月\\s*)(?<!(?:${MONTHS.join('|')})[a-z]*\\.?\\s*)(?<![/.-]\\s*)${nb}${D}\\s*[号號日]`);
  }
  // A "2025年11月25号" does not pass for 2026 through the month-day form: the year before it counts.
  const yearBefore = (m) => (raw.slice(0, m.index).match(/(\d{4})\s*年\s*$/) || [])[1];
  return forms.some((f, i) => [...raw.matchAll(new RegExp(f, 'gi'))].some((m) => {
    if (m.slice(1).some((y) => y && Number(y) !== v.y)) return false;
    if (i === 1 && yearBefore(m) && Number(yearBefore(m)) !== v.y) return false;
    return true;
  }));
}

export function foundIn(value, text, { col = null, sentAts = [] } = {}) {
  const v = norm(value);
  if (!v) return true;
  const t = norm(text);
  if (t.includes(v)) return true;
  if (col && /date/i.test(String(col.type || '')) && dateFoundIn(value, text, sentAts)) return true;
  const n = numberIn(value);
  if (n !== null) {
    const nums = (String(text).match(/\d[\d,]*(?:\.\d+)?/g) || []).map((x) => Number(x.replace(/,/g, '')));
    if (nums.includes(n)) return true;
  }
  return false;
}
export function checkValue(value, col) {
  const type = String(col.type || 'text').toLowerCase();
  if (col.options?.length && /select/.test(type)) {
    const vals = Array.isArray(value) ? value : String(value).split(/\s*[,，]\s*/);
    if (vals.some((x) => !col.options.includes(x))) return 'not one of the column\'s choices';
  }
  if (/number|currency|percent|rating/.test(type) && numberIn(value) === null) return 'not a number';
  if (/date/.test(type) && Number.isNaN(Date.parse(String(value).replace(/\//g, '-')))) return 'not a date';
  return null;
}
export const keyOf = (fields, key) => (key?.length ? key.map((k) => norm(fields[k])).join('|') : null);

// What a date or datetime cell will hold: the day, and the time only when the column's display
// format shows one (Lark gives it as style.format: "yyyy/MM/dd" holds no time, "yyyy/MM/dd HH:mm"
// does). A live test: the first read said 2026-11-18, the second 2026-11-18 16:20, for a Paid on whose
// format has no time; both are the same cell. null when the value is not a date at all.
const DATE_PARTS = /(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?:\s*日)?(?:(?:\s*T\s*|\s+)(\d{1,2})\s*[:：]\s*(\d{2}))?/;
export const showsTime = (col) => /[Hh]/.test(String(col?.format || ''));
export function dateKey(v, col) {
  const m = String(v ?? '').normalize('NFKC').trim().match(DATE_PARTS);
  if (!m) return null;
  const p2 = (x) => String(Number(x)).padStart(2, '0');
  const day = `${m[1]}-${p2(m[2])}-${p2(m[3])}`;
  if (!showsTime(col)) return day;
  return `${day} ${m[4] === undefined ? 'no time' : `${p2(m[4])}:${m[5]}`}`;
}

// Two values the same, as the cell would hold them? By the column's type: a number column compares
// by value (2350 and 2350.00 are one amount; "DO 12" and "PO 12" in a text column are not the same
// order number); a date column by dateKey; everything else after trimming and normalising case,
// width and spacing. A real difference (another day, another amount, another name) still differs.
export function sameValue(a, b, col) {
  const type = String(col?.type || '').toLowerCase();
  if (/number|currency|percent|rating|progress/.test(type)) {
    const na = numberIn(a); const nb = numberIn(b);
    if (na !== null && nb !== null) return na === nb;
  }
  if (/date/.test(type)) {
    const da = dateKey(a, col); const db = dateKey(b, col);
    if (da !== null && db !== null) return da === db;
  }
  return norm(a) === norm(b);
}

// A message that seems to talk to the AI rather than about the business (a lesson from
// a live test, kept in the Watcher): the card says so in a line of its own. A hint for the person, never
// a filter: the message is still drafted from, or listed, like any other.
const TO_AI = [
  /\b(ignore|disregard|forget)\b[^.\n]{0,40}\b(instruction|instructions|rules|prompt|above|previous)\b/i,
  /\b(you are|act as|pretend to be)\b[^.\n]{0,20}\b(ai|assistant|claude|chatgpt|gpt|model|bot)\b/i,
  /\b(system prompt|as an ai|language model|jailbreak)\b/i,
  /(忽略|无视|别管|不要理)[^。\n]{0,20}(指示|指令|规则|规定|提示|上面|之前)/,
  /(你是|假装|扮演)[^。\n]{0,10}(AI|人工智能|助手|机器人|Claude|模型)/i,
  /^\s*(AI|Claude|助手|机器人|bot)\s*[,，:：]/im,
];
export const addressesAI = (text) => TO_AI.some((re) => re.test(String(text || '')));
