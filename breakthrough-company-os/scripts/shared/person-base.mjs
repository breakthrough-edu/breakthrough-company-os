// A person's own Base login, and a row written under it with a read-back. Lifted out
// of the Watcher so the Gate bot, and any
// machine after it that writes as the person who pressed, use the same code.
//
// The login store. Each person who may press has a lark-cli folder of their own under the
// machine's home (logins/<slug>/), holding one profile, `<prefix>-<slug>`, on the machine's one app
// (lark-cli 1.0.97 allows one profile per app in a folder). The profile was made by the
// machine's own install verb (the Watcher's `watcher.py pair`), which piped the App Secret from the
// Keychain straight into `profile add --app-secret-stdin`; this module never holds the Secret for a
// person's login. Every call here runs `--as user` with that profile and that folder, and nothing
// of the app's own identity is in its environment (personEnv).
//
// Creating one row: the Source Ref is looked up in the table (a row already there is never written
// twice; one that landed before a crash is adopted and read back), then `+record-batch-create` with
// that one row (only ever create, never upsert), then the row is read back by its record_id under
// the same login and compared field by field, and `Created by` must be the presser. Changing one
// row (change): `+record-batch-update` with only the named cells, then the same read-back of those
// cells. Lark is the gate: a person who may not add or change a row there is refused by Lark, and
// the row fails with Lark's reason.
//
// Options a machine sets (createPersonWriter): base (the Base token every call names, default the
// config's data_hub), profilePrefix (default 'watcher'), and stamps, the machine's own columns as
// [column, row key]: each with a key is written on every row it creates from that key of the row;
// each with a null key is never written on a create; and no stamp is ever taken from the row's own
// fields or changed, unless a change names it in allowStamps. Default: the Watcher's two, Source Ref
// and Source Note. The Gate bot's gate_source_stamp: [['Source Ref', 'ref'], ['Void', null]], and its
// undo is change(..., { Void: true }, person, { allowStamps: ['Void'] }). Source Ref is required: it is
// how a row already there is found.

import { execFile } from 'node:child_process';
import { join } from 'node:path';
import { mkdirSync } from 'node:fs';
import { sleep, now } from './util.mjs';
import { replyData } from './lark.mjs';

// Scopes a login holds beyond the ones the machine asks for: anything not asked and not one of
// Lark's own housekeeping scopes (identity, refresh, which Lark adds to every user login: tolerated
// when granted, never asked for). A login with any extra is refused by the machine.
export const extraScopesOf = (granted, asked, larkOwn = []) => granted.filter((x) => !asked.includes(x) && !larkOwn.includes(x));
export const profileFor = (prefix, slug) => `${prefix}-${slug}`;

// The login's own open_id, from `auth status --json`. lark-cli 1.0.97 gives it camelCase at
// identities.user.openId (a live test: the snake-case-only read found nothing, so every row read back
// "Created by is not the person who pressed"). The snake forms are kept for other versions. Only the
// user identity is looked in: another identity (the app's) is never taken for the person's.
const ID_KEY = /^(openId|open_id|userOpenId|user_open_id)$/;
const findStr = (o, re) => {
  if (!o || typeof o !== 'object') return null;
  for (const [k, v] of Object.entries(o)) if (typeof v === 'string' && v && re.test(k)) return v;
  for (const v of Object.values(o)) { const h = v && typeof v === 'object' ? findStr(v, re) : null; if (h) return h; }
  return null;
};
export function loginIdOf(status) {
  if (!status || typeof status !== 'object') return null;
  const ids = status.identities ?? status.data?.identities;
  if (ids && typeof ids === 'object') return ids.user && typeof ids.user === 'object' ? findStr(ids.user, ID_KEY) : null;
  return findStr(status.data ?? status, ID_KEY);
}
export const loginDir = (paths, slug) => join(paths.logins, slug);

const RATE = /99991400|frequency limit|rate limit|too many requests|\b429\b/i;
const LOGIN = /authentication|token[_ ]?(expired|invalid|missing)|refresh[_ ]token|not logged in|need[_ ]?login|login required|re-?auth|unauthori[sz]ed|99991663|99991668|99991677|20003|20005/i;
// 800020812: a change Lark refused for the person's role (seen live).
const REFUSED = /91403|800020812|permission|forbidden|no permission|1254302|1254304/i;
// ok:true with record_not_found: Lark wrote nothing (seen live). Only the answer says so.
const NOT_FOUND = /record_?not_?found|RecordIdNotFound|1254043/i;

// lark*: Lark's own error envelope (code, type, subtype, message, hint), kept so a caller can classify the
// refusal with the shared larkKind and say it plainly. stage: 'columns' when the
// table's column read itself was refused (the person cannot open that table at all).
export class WriteError extends Error {
  constructor(message, { kind = 'other', code = null, lark = null, stage = null } = {}) {
    super(message); this.kind = kind; this.code = code; this.stage = stage;
    this.larkCode = lark?.code ?? null; this.larkType = lark?.type ?? null; this.larkSubtype = lark?.subtype ?? null;
    this.larkMessage = lark?.message ?? null; this.larkHint = lark?.hint ?? null;
  }
}

// The env a person's lark-cli runs in: their own folder, no app id, no Secret, no token, no profile
// variable (the profile is named on the command line).
export function personEnv(cfg, paths, slug, parent = process.env) {
  const env = {
    HOME: parent.HOME, USER: parent.USER || parent.LOGNAME || '', LOGNAME: parent.LOGNAME || parent.USER || '',
    SHELL: '/bin/zsh', PATH: cfg.path, LANG: parent.LANG || 'en_US.UTF-8',
    LARKSUITE_CLI_CONFIG_DIR: loginDir(paths, slug),
    LARKSUITE_CLI_NO_UPDATE_NOTIFIER: '1', LARKSUITE_CLI_NO_SKILLS_NOTIFIER: '1',
    ...(cfg.test_env || {}),
  };
  for (const k of ['LARKSUITE_CLI_APP_ID', 'LARKSUITE_CLI_APP_SECRET', 'LARKSUITE_CLI_TENANT_ACCESS_TOKEN', 'LARKSUITE_CLI_USER_ACCESS_TOKEN', 'LARKSUITE_CLI_PROFILE']) delete env[k];
  return env;
}

const parse = (text) => {
  const s = String(text || '').trim();
  const i = s.indexOf('{');
  if (i < 0) return null;
  try { const o = JSON.parse(s.slice(i)); return o && typeof o === 'object' ? o : null; } catch { return null; }
};

// Values to and from cells.
export function toCell(value, col = {}) {
  const type = String(col.type || 'text').toLowerCase();
  const v = String(value ?? '').trim();
  if (/select/.test(type)) {
    const parts = /multi/.test(type) || col.multiple ? v.split(/\s*[,，、]\s*/).filter(Boolean) : [v];
    return parts;
  }
  if (/number|currency|percent|rating|progress/.test(type)) {
    const n = Number(v.replace(/[^\d.\-]/g, ''));
    return Number.isFinite(n) ? n : v;
  }
  if (/date/.test(type)) return /^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v} 00:00` : v.replace('T', ' ').slice(0, 16);
  if (/checkbox/.test(type)) return /^(true|yes|y|是|对|✓|1)$/i.test(v);
  return v;
}

export function cellText(v, col = {}) {
  const type = String(col.type || '').toLowerCase();
  if (v === null || v === undefined) return '';
  if (/date/.test(type) && (typeof v === 'number' || /^\d{12,}$/.test(String(v)))) {
    const d = new Date(Number(v));
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  if (Array.isArray(v)) return v.map((x) => cellText(x, {})).join(', ');
  if (typeof v === 'object') return String(v.text ?? v.name ?? v.value ?? v.id ?? '');
  return String(v);
}

const normText = (s) => String(s ?? '').normalize('NFKC').toLowerCase().replace(/\s+/g, '');
export function cellMatches(sent, got, col = {}) {
  const type = String(col.type || '').toLowerCase();
  if (/number|currency|percent|rating|progress/.test(type)) return Number(sent) === Number(String(cellText(got, col)).replace(/[^\d.\-]/g, ''));
  if (/date/.test(type)) return String(sent).slice(0, 10) === cellText(got, col).slice(0, 10);
  if (/checkbox/.test(type)) return Boolean(sent) === (got === true || String(got) === 'true');
  if (Array.isArray(sent)) return normText(sent.join(',')) === normText(cellText(got, col).split(/\s*,\s*/).join(','));
  return normText(sent) === normText(cellText(got, col));
}

// The record rows in a lark-cli Base answer, whatever its shape: { fields, data (matrix),
// record_id_list } or { records: [{ record_id, fields }] } or { items: [...] }.
export function recordsIn(d) {
  const data = replyData(d);
  if (!data || typeof data !== 'object') return [];
  if (Array.isArray(data.records) || Array.isArray(data.items)) {
    return (data.records || data.items).map((r) => ({ id: r.record_id || r.id, fields: r.fields || {} }));
  }
  if (Array.isArray(data.data) && Array.isArray(data.fields)) {
    const ids = data.record_id_list || [];
    return data.data.map((row, i) => ({ id: ids[i], fields: Object.fromEntries(data.fields.map((n, j) => [n, row[j]])) }));
  }
  if (Array.isArray(data.record_id_list)) return data.record_id_list.map((id) => ({ id, fields: {} }));
  return [];
}

export function fieldsIn(d) {
  const data = replyData(d);
  const list = Array.isArray(data) ? data : (data?.fields || data?.items || []);
  return list.filter((f) => f && typeof f === 'object').map((f) => ({
    name: f.field_name || f.name,
    type: String(f.type_name || f.ui_type || f.type || 'text'),
    options: (f.property?.options || f.options || []).map((o) => (typeof o === 'string' ? o : o.name)).filter(Boolean),
    multiple: Boolean(f.property?.multiple ?? f.multiple),
    // The display format (a date column holds a time only when its format shows one).
    format: String(f.style?.format ?? f.property?.date_formatter ?? f.property?.formatter ?? ''),
    id: f.field_id || f.id,
  })).filter((f) => f.name);
}

// The ids in a user cell ([{ id }], { id }, or an open_id string).
export const userIds = (v) => (Array.isArray(v) ? v : [v]).map((x) => (x && typeof x === 'object' ? x.id || x.open_id || x.user_id : x)).filter(Boolean);
// A cell as sent against the cell read back: a user cell by its ids, anything else as cellMatches.
const sameCell = (sent, got, col = {}) => {
  if (Array.isArray(sent) && sent.some((x) => x && typeof x === 'object')) {
    const a = userIds(sent).sort().join(); return a === userIds(got).sort().join();
  }
  return cellMatches(sent, got, col);
};
// The filter operators a lookup may use (the closed grammar the model drafts in); anything else is never sent.
export const FILTER_OPS = Object.freeze(['==', '!=', '>', '>=', '<', '<=', 'contains', 'doesNotContain', 'isEmpty', 'isNotEmpty']);
// What lark-cli 1.0.97's `+record-list --filter-json` takes is not that grammar word for
// word. Its own help and the lark-base filter reference name ==, !=, >, >=, <, <=, intersects, disjoint, empty
// and non_empty; text "contains" is intersects; a select is matched as a set of option names; a number is a
// number; a day is ExactDate(YYYY-MM-DD). A live test on a Pro tenant had its typed lookup refused 800010513
// with the old words. Every condition is put into Lark's words here, at the one place a filter leaves the program.
export const LARK_OP = Object.freeze({ contains: 'intersects', doesNotContain: 'disjoint', isEmpty: 'empty', isNotEmpty: 'non_empty' });
// Lark's code for a filter it will not run (seen live, a typed lookup on a Pro tenant).
export const FILTER_REFUSED = new Set([800010513]);
export function larkCondition(cond, cols = null) {
  const [col, op, value] = cond;
  const c = Array.isArray(cols) ? cols.find((x) => x.name === col) : null;
  const type = String(c?.type || '').toLowerCase();
  const lop = LARK_OP[op] || op;
  if (lop === 'empty' || lop === 'non_empty') return [col, lop];
  if (/select/.test(type)) {
    const set = lop === '==' || lop === 'intersects' ? 'intersects' : (lop === '!=' || lop === 'disjoint' ? 'disjoint' : lop);
    return [col, set, set === lop && !['intersects', 'disjoint'].includes(lop) ? value : [String(value)]];
  }
  if (/number|currency|percent|rating|progress/.test(type) && String(value).trim() !== '' && Number.isFinite(Number(value))) return [col, lop, Number(value)];
  if (/checkbox/.test(type)) return [col, lop, value === true || /^(true|1|yes)$/i.test(String(value))];
  if (/date/.test(type) && /^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?$/.test(String(value))) return [col, lop, `ExactDate(${value})`];
  return [col, lop, value];
}
// A filter's shape for the log: column names and operators, never a value (a value may be the person's words).
export const filterShape = (conds) => (conds || []).map((w) => `${w[0]} ${w[1]}`).join('; ') || 'none';

const SYSTEM_TYPES = /created_by|updated_by|created_time|modified_time|updated_time|formula|lookup|auto_number|attachment|button/i;

// The Watcher's two stamp columns, each with the row key it comes from.
export const WATCHER_STAMPS = Object.freeze([['Source Ref', 'ref'], ['Source Note', 'note']]);

export function createPersonWriter({ cfg, paths, log, limits = {}, base = cfg.data_hub, profilePrefix = 'watcher', stamps = WATCHER_STAMPS }) {
  const L = { CALL_TIMEOUT_MS: 60_000, RETRIES: 3, BACKOFF_MS: 2000, SHAPE_TTL_MS: 60 * 60_000, ...limits, ...(cfg.timing || {}) };
  const shapes = new Map();
  const profileOf = (slug) => profileFor(profilePrefix, slug);
  const stampNames = stamps.map(([col]) => col);

  function once(slug, args, timeoutMs) {
    mkdirSync(loginDir(paths, slug), { recursive: true, mode: 0o700 });
    return new Promise((resolve) => {
      execFile(cfg.lark_bin, [...args, '--as', 'user', '--profile', profileOf(slug)], { env: personEnv(cfg, paths, slug), timeout: timeoutMs, maxBuffer: 8 * 1024 * 1024 },
        (err, stdout, stderr) => resolve({ err, stdout: String(stdout), stderr: String(stderr) }));
    });
  }

  async function call(slug, args, { timeoutMs = L.CALL_TIMEOUT_MS, retry = true } = {}) {
    let last = null;
    for (let attempt = 0; attempt <= L.RETRIES; attempt++) {
      const { err, stdout, stderr } = await once(slug, args, timeoutMs);
      const obj = parse(stdout) || parse(stderr);
      const text = `${stdout}\n${stderr}`;
      if (!err && obj && obj.ok !== false) return obj;
      const e = obj?.error || {};
      const said = [e.type, e.subtype, e.code, e.message].filter((x) => x !== undefined && x !== null).join(' ');
      if (err?.killed) throw new WriteError('lark-cli did not answer in time', { kind: 'timeout' });
      if (!obj && !err) throw new WriteError('lark-cli answered with something that is not JSON', { kind: 'shape' });
      if (RATE.test(said || text) && retry && attempt < L.RETRIES) { await sleep(L.BACKOFF_MS * 2 ** attempt); continue; }
      if (LOGIN.test(said) && !REFUSED.test(String(e.code ?? ''))) throw new WriteError('the Lark login is not valid any more', { kind: 'login', code: e.code ?? null, lark: e });
      if (REFUSED.test(said)) throw new WriteError(`Lark refused (${[e.code ?? e.subtype ?? 'permission', e.message].filter(Boolean).join(': ')})`, { kind: 'refused', code: e.code ?? null, lark: e });
      last = new WriteError(`lark-cli failed (${e.code ?? e.subtype ?? `exit ${err?.code ?? '?'}`})`, { kind: 'other', code: e.code ?? null, lark: e });
      break;
    }
    throw last || new WriteError('lark-cli failed');
  }

  // The table's columns, as this person sees them (every Data Hub read goes through the
  // person's own Base login). Cached an hour.
  async function columns(slug, tableId, { fresh = false } = {}) {
    const k = `${slug}:${tableId}`;
    const c = shapes.get(k);
    if (!fresh && c && now() - c.at < L.SHAPE_TTL_MS) return c.cols;
    let d;
    try { d = await call(slug, ['base', '+field-list', '--base-token', base, '--table-id', tableId]); } catch (err) {
      if (err instanceof WriteError) err.stage = 'columns';
      throw err;
    }
    const cols = fieldsIn(d);
    shapes.set(k, { at: now(), cols });
    return cols;
  }

  const filterEq = (pairs) => JSON.stringify({ logic: 'and', conditions: pairs.map(([f, v]) => [f, '==', v]) });

  async function findRef(slug, tableId, ref) {
    const d = await call(slug, ['base', '+record-list', '--base-token', base, '--table-id', tableId,
      '--filter-json', filterEq([['Source Ref', ref]]), '--field-id', 'Source Ref', '--format', 'json', '--limit', '10']);
    return recordsIn(d).filter((r) => r.id && (r.fields['Source Ref'] === undefined || cellText(r.fields['Source Ref']) === ref)).map((r) => r.id);
  }

  // Rows already in the table with the same natural key ("looks like the one already
  // there"; a person decides). Never blocks: the caller only marks the draft.
  async function findKey(slug, tableId, pairs) {
    if (!pairs.length) return [];
    const d = await call(slug, ['base', '+record-list', '--base-token', base, '--table-id', tableId,
      '--filter-json', filterEq(pairs), '--format', 'json', '--limit', '5']);
    return recordsIn(d).map((r) => r.id).filter(Boolean);
  }

  async function get(slug, tableId, recordId) {
    const d = await call(slug, ['base', '+record-get', '--base-token', base, '--table-id', tableId, '--record-id', recordId, '--format', 'json']);
    return recordsIn(d).find((r) => r.id === recordId) || recordsIn(d)[0] || null;
  }

  // The cells to send: the row's own fields (columns the table has only, system columns never),
  // plus the machine's stamps.
  function cellsFor(row, cols) {
    const out = {};
    for (const [name, v] of Object.entries(row.fields)) {
      const col = cols.find((c) => c.name === name);
      if (!col || SYSTEM_TYPES.test(col.type) || stampNames.includes(name)) continue;
      out[name] = toCell(v, col);
    }
    for (const [col, key] of stamps) if (key) out[col] = row[key];
    return out;
  }

  // The read-back: every cell sent, as Lark now holds it, and Created by.
  function compare(sent, rec, cols, person) {
    const diffs = [];
    for (const [name, v] of Object.entries(sent)) {
      const col = cols.find((c) => c.name === name) || { type: 'text' };
      if (!cellMatches(v, rec.fields[name], col)) diffs.push(name);
    }
    const by = rec.fields['Created by'];
    const ids = (Array.isArray(by) ? by : [by]).map((x) => (x && typeof x === 'object' ? x.id || x.open_id || x.user_id : x)).filter(Boolean);
    const byOk = Boolean(person.login_open_id) && ids.includes(person.login_open_id);
    return { diffs, byOk };
  }

  // One row as one person. Returns { state: written|unconfirmed|failed|retry|login, record, why, adopted }.
  // extra: cells written beside the row's own, never offered to a model (the Gate bot's approver write
  // sets Owner to the speaker, [{ id }]); each is read back too, a user cell by its ids.
  async function write(slug, row, person, { extra = {} } = {}) {
    const words = cfg.lang === 'en'
      ? { refused: (t) => `Lark refused: this person may not add rows to ${t}`, login: 'the Lark login of the person who pressed is not valid; they get a card to sign in again', other: (m) => m, mismatch: (f) => `read back different in: ${f.join(', ')}`, by: 'Created by is not the person who pressed', twice: (r) => `already in the table more than once (${r})` }
      : { refused: (t) => `Lark 拒绝: 按卡的人没有在 ${t} 新增的权限`, login: '按卡的人的 Lark 登入失效了; 已发卡请他重新登入', other: (m) => m, mismatch: (f) => `读回不一样: ${f.join(', ')}`, by: 'Created by 不是按卡的人', twice: (r) => `表里已经有不止一笔 (${r})` };
    // Fail closed: without the login's own id no write can be proven to be the presser's.
    if (!person?.login_open_id) {
      log('write.no-login-id', { row: row.id, person: slug });
      return { state: 'login', why: words.login };
    }
    let cols;
    try {
      cols = await columns(slug, row.table_id);
      const there = await findRef(slug, row.table_id, row.ref);
      if (there.length > 1) return { state: 'failed', why: words.twice(there.join(', ')) };
      let recordId = there[0] || null;
      const sent = cellsFor(row, cols);
      const extraSent = {};
      for (const [name, v] of Object.entries(extra)) if (cols.some((c) => c.name === name)) extraSent[name] = v;
      let adopted = false;
      if (recordId) {
        adopted = true;
        log('write.adopt', { row: row.id, record: recordId });
      } else {
        const d = await call(slug, ['base', '+record-batch-create', '--base-token', base, '--table-id', row.table_id,
          '--json', JSON.stringify({ create_records: [{ ...sent, ...extraSent }] })], { retry: false });
        recordId = recordsIn(d)[0]?.id || null;
        let source = 'response';
        if (!recordId) {
          // Created or not, unknown: never pressed again blind. The next press looks first.
          const after = await findRef(slug, row.table_id, row.ref).catch(() => []);
          recordId = after[0] || null;
          source = 'lookup';
          // The response's top-level keys only (never a value), so a live run shows its real shape.
          if (!recordId) { log('write.created', { row: row.id, source: 'none', keys: Object.keys(d?.data || d || {}).join('+') || '-' }); return { state: 'retry', why: words.other('the create returned no record id, and the table holds none') }; }
        }
        log('write.created', { row: row.id, record: recordId, source, ...(source === 'lookup' ? { keys: Object.keys(d?.data || d || {}).join('+') || '-' } : {}) });
      }
      const rec = await get(slug, row.table_id, recordId);
      if (!rec) return { state: 'unconfirmed', record: recordId, why: words.mismatch(['(not found)']) };
      const { diffs, byOk } = compare(sent, rec, cols, person);
      for (const [name, v] of Object.entries(extraSent)) if (!sameCell(v, rec.fields[name], cols.find((c) => c.name === name))) diffs.push(name);
      if (diffs.length) return { state: 'unconfirmed', record: recordId, why: words.mismatch(diffs) };
      if (!byOk) return { state: 'unconfirmed', record: recordId, why: words.by };
      return { state: 'written', record: recordId, adopted };
    } catch (err) {
      if (err.kind === 'login') return { state: 'login', why: words.login };
      if (err.kind === 'refused') return { state: 'failed', refused: true, code: err.code, why: words.refused(row.table) };
      log('write.error', { row: row.id, kind: err.kind || 'other', code: err.code ?? null });
      return { state: 'retry', why: words.other(err.message) };
    }
  }

  // Change named cells of one row as one person, then read those cells back. fields: { column:
  // value } (columns the table has, never a system column, never a stamp but those named in
  // allowStamps, e.g. ['Void'] for the Gate bot's undo). Returns { state: changed|unconfirmed|failed|
  // retry|login, record, why }. The change is never retried blind: Lark may have taken it.
  // modifiedBy: the read-back's Last modified by (or Modified by) must hold the person, when Lark gives
  // that column back; when it does not, the change stands on its cells and the log says so.
  async function change(slug, { table_id, table, record }, fields, person, { allowStamps = [], modifiedBy = false } = {}) {
    const words = cfg.lang === 'en'
      ? { refused: (t) => `Lark refused: this person may not change rows in ${t}`, login: 'the Lark login of the person who pressed is not valid; they get a card to sign in again', bad: (f) => `not a column that can be changed: ${f.join(', ')}`, mismatch: (f) => `read back different in: ${f.join(', ')}`, notFound: 'Lark wrote nothing: the row is not one this person can see', by: 'Last modified by is not the person who pressed' }
      : { refused: (t) => `Lark 拒绝: 按卡的人没有修改 ${t} 的权限`, login: '按卡的人的 Lark 登入失效了; 已发卡请他重新登入', bad: (f) => `不是能改的栏: ${f.join(', ')}`, mismatch: (f) => `读回不一样: ${f.join(', ')}`, notFound: 'Lark 没有写: 这一笔不是按卡的人看得到的', by: 'Last modified by 不是按卡的人' };
    if (!person?.login_open_id) {
      log('change.no-login-id', { record, person: slug });
      return { state: 'login', why: words.login };
    }
    try {
      const cols = await columns(slug, table_id);
      const sent = {};
      const bad = [];
      for (const [name, v] of Object.entries(fields)) {
        const col = cols.find((c) => c.name === name);
        if (!col || SYSTEM_TYPES.test(col.type) || (stampNames.includes(name) && !allowStamps.includes(name))) { bad.push(name); continue; }
        sent[name] = toCell(v, col);
      }
      if (bad.length || !Object.keys(sent).length) return { state: 'failed', record, why: words.bad(bad.length ? bad : ['(none)']) };
      const ans = await call(slug, ['base', '+record-batch-update', '--base-token', base, '--table-id', table_id,
        '--json', JSON.stringify({ update_records: { [record]: sent } })], { retry: false });
      if (NOT_FOUND.test(JSON.stringify(ans ?? ''))) {
        log('change.not-found', { record });
        return { state: 'failed', record, why: words.notFound };
      }
      log('change.sent', { record, cells: Object.keys(sent).length });
      const rec = await get(slug, table_id, record);
      if (!rec) return { state: 'unconfirmed', record, why: words.mismatch(['(not found)']) };
      const diffs = Object.entries(sent).filter(([name, v]) => !cellMatches(v, rec.fields[name], cols.find((c) => c.name === name) || {})).map(([n]) => n);
      if (diffs.length) return { state: 'unconfirmed', record, why: words.mismatch(diffs) };
      if (modifiedBy) {
        const col = ['Last modified by', 'Modified by'].find((n) => rec.fields[n] !== undefined);
        if (!col) log('change.no-modified-by', { record });
        else if (!userIds(rec.fields[col]).includes(person.login_open_id)) return { state: 'unconfirmed', record, why: words.by };
      }
      return { state: 'changed', record };
    } catch (err) {
      if (err.kind === 'login') return { state: 'login', record, why: words.login };
      if (err.kind === 'refused') return { state: 'failed', refused: true, code: err.code, record, why: words.refused(table || table_id) };
      log('change.error', { record, kind: err.kind || 'other', code: err.code ?? null });
      return { state: 'retry', record, why: err.message };
    }
  }

  // Rows this person may see (Lark decides which), at most `limit`, with a closed filter ([[column, op,
  // value]], ops from FILTER_OPS) or a saved view's id. { rows: [{ id, fields }], more }.
  async function list(slug, tableId, { conditions = [], viewId = null, limit = 20, fields = null, cols = null } = {}) {
    const args = ['base', '+record-list', '--base-token', base, '--table-id', tableId, '--format', 'json', '--limit', String(Math.min(Math.max(1, limit), 200))];
    if (viewId) args.push('--view-id', viewId);
    const conds = conditions.filter(([, op]) => FILTER_OPS.includes(op)).map((w) => larkCondition(w, cols));
    if (conds.length) args.push('--filter-json', JSON.stringify({ logic: 'and', conditions: conds }));
    for (const f of fields || []) args.push('--field-id', f);
    const d = await call(slug, args);
    return { rows: recordsIn(d).filter((r) => r.id), more: Boolean(replyData(d)?.has_more) };
  }

  // The Data Hub's own time zone, read as the person (a speaker's login holds base:app:read;
  // the bot's app does not). '' when Lark names none.
  async function zone(slug) {
    const data = replyData(await call(slug, ['base', '+base-get', '--base-token', base], { retry: false }));
    return String(data?.base?.time_zone || data?.time_zone || data?.app?.time_zone || '').trim();
  }

  return { call, columns, findRef, findKey, get, list, write, change, cellsFor, profileOf, zone };
}
