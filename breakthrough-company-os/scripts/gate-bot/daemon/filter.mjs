// The closed filter grammar for `reads` and `changes`. The model proposes;
// this file keeps only what the program can check: a column the table has (as the speaker's own login
// sees it), an operator from a fixed list, a value that is plain text. Anything else is dropped, and a
// lookup with nothing left falls back to "your latest" rows.

import { FILTER_OPS } from '#shared/person-base.mjs';
import { checkValue } from '#shared/drafting.mjs';

export const FILTER_LIMITS = { MAX_LIMIT: 20, FALLBACK: 10, MAX_SHOW: 6, MAX_WHERE: 5 };
const NO_VALUE = ['isEmpty', 'isNotEmpty'];
// Columns a model never filters on or sees: the machine's receipt columns and Owner.
export const HIDDEN = ['Owner', 'Source Ref', 'Source Note', 'Void'];
const SYSTEM = /created_by|updated_by|created_time|modified_time|updated_time|formula|lookup|auto_number|attachment|button/i;

// The columns a draft may fill: no system, user, link or attachment column, never Owner or a stamp.
export const fillable = (cols) => cols.filter((c) => !SYSTEM.test(String(c.type)) && !/user|link|group|attachment/i.test(String(c.type)) && !HIDDEN.includes(c.name));
// The columns a lookup may name.
export const readable = (cols) => cols.filter((c) => !HIDDEN.includes(c.name) && !/attachment|button/i.test(String(c.type)));

// A person, group or link cell is matched by id ([{ id: ou_... }]), which no drafted
// value can be (the model sees names only), and a formula or lookup cell is not a stored value. A condition
// on one of them is dropped: Lark already limits the rows to what the speaker may see, so "my orders" needs none.
const BY_ID = /user|created_by|updated_by|modified_by|group|link|lookup|formula/i;

export function checkWhere(where, cols, { ops = FILTER_OPS } = {}) {
  const names = new Set(readable(cols).filter((c) => !BY_ID.test(String(c.type))).map((c) => c.name));
  const kept = [];
  let dropped = 0;
  for (const w of Array.isArray(where) ? where.slice(0, FILTER_LIMITS.MAX_WHERE) : []) {
    if (!Array.isArray(w) || w.length < 2) { dropped++; continue; }
    const [col, op] = w;
    const value = w[2];
    if (!names.has(col) || !ops.includes(op)) { dropped++; continue; }
    if (NO_VALUE.includes(op)) { kept.push([col, op]); continue; }
    if (value === undefined || value === null || typeof value === 'object') { dropped++; continue; }
    kept.push([col, op, String(value).slice(0, 200)]);
  }
  return { where: kept, dropped };
}

// { show, where, limit, fallback } for a `reads` question.
export function checkFilter(obj, cols) {
  const names = readable(cols).map((c) => c.name);
  const show = (Array.isArray(obj?.show) ? obj.show : []).filter((c) => names.includes(c)).slice(0, FILTER_LIMITS.MAX_SHOW);
  const { where, dropped } = checkWhere(obj?.where, cols);
  const n = Number(obj?.limit);
  const limit = Number.isFinite(n) && n >= 1 ? Math.min(Math.trunc(n), FILTER_LIMITS.MAX_LIMIT) : FILTER_LIMITS.FALLBACK;
  const fallback = !obj || (Array.isArray(obj.where) && obj.where.length > 0 && !where.length) || dropped > 0 && !where.length;
  return { show: show.length ? show : names.slice(0, FILTER_LIMITS.MAX_SHOW), where: fallback ? [] : where, limit: fallback ? FILTER_LIMITS.FALLBACK : limit, fallback };
}

// { find, set, marks } for a `changes` message. allowed: the one field the menu line names, or null
// for any fillable column (a field the Approval covers still goes to the Approver; that is decided
// at the press, fresh).
export function checkChange(obj, cols, allowed) {
  const { where } = checkWhere(obj?.find, cols, { ops: ['==', '!=', '>', '>=', '<', '<=', 'contains'] });
  const can = fillable(cols).filter((c) => !allowed || c.name === allowed);
  const set = {};
  const marks = {};
  for (const [k, v] of Object.entries(obj?.set && typeof obj.set === 'object' ? obj.set : {})) {
    const col = can.find((c) => c.name === k);
    if (!col || v === null || v === undefined || typeof v === 'object') continue;
    set[k] = String(v).slice(0, 1000);
    const bad = checkValue(set[k], col);
    if (bad) marks[k] = [bad];
  }
  return { find: where, set, marks };
}
