// `reads <Table>`: look up my own records.
//
// The model turns the question into a closed filter (filter.mjs keeps what the program can check; a
// bad one falls back to the latest ten). The speaker's own login lists the rows, so Lark returns only
// rows they may see; Void rows are skipped. No model sees a row: the program renders them, and the card
// goes to their private chat, never the group. A Mirror table read by a Staff speaker follows the
// switch in mirror-rule.json (on by default): refused in plain words unless the
// Chief ticked the table's opt-in column.
//
// Every drafted filter's shape (column names and operators, never a value) is logged.
// A filter Lark will not run (800010513) is drafted once more, told what Lark refused; refused again, the
// person hears it plainly, with Lark's words and the menu button that lists their latest rows.
// The read time is in the Data Hub's own time zone, named, and a date cell reads as a plain day.

import { wrap } from '#shared/material.mjs';
import { cellText, filterShape, FILTER_REFUSED } from '#shared/person-base.mjs';
import { larkSaid } from '#shared/lark.mjs';
import { readable, checkFilter, FILTER_LIMITS } from '../filter.mjs';
import { rowsCard, stamp, plainDate } from '../cards.mjs';

export const isVoid = (f) => f.Void === true || String(f.Void) === 'true';

export async function mirrorGate(G, job, entry) {
  if (G.V().mirrorRead(entry, job.person)) return true;
  G.log('read.mirror-refused', { table: entry.table_id });
  await G.replyGroup(job, G.T.mirrorRefused);
  return false;
}

const isDate = (col) => /date|created_time|modified_time|updated_time/i.test(String(col?.type || ''));

export async function sendRows(G, job, { title, entry, cols, rows, more, show, url = null, slug = null }) {
  const shown = (show && show.length ? show : readable(cols).map((c) => c.name)).slice(0, 6);
  const visible = rows.filter((r) => !isVoid(r.fields));
  const colOf = (n) => cols.find((c) => c.name === n) || {};
  const card = rowsCard(G.T, {
    title, cols: shown, more,
    rows: visible.map((r) => ({ text: Object.fromEntries(shown.map((n) => { const t = cellText(r.fields[n], colOf(n)); return [n, isDate(colOf(n)) ? plainDate(t) : t]; })), link: G.link(entry.table_id, r.id) })),
    url, readAt: stamp(G.zone ? await G.zone(slug) : null),
  });
  await G.sendPlain(job.person.open_id, card);
  await G.replyGroup(job, G.T.sentPrivately);
  G.log('read.sent', { table: entry.table_id, rows: visible.length });
}

export async function start(G, job, grant) {
  const V = G.V();
  const entry = V.table(grant.table);
  if (!(await mirrorGate(G, job, entry))) return {};
  const slug = await G.ensureLogin(job.person, job);
  if (!slug) return { waiting: true };
  let cols;
  try { cols = await G.pw.columns(slug, entry.table_id); } catch (err) { return G.personFailed(job, slug, err, { item: 'reads', table: entry.table }); }
  let f = { show: [], where: [], limit: FILTER_LIMITS.FALLBACK, fallback: true };
  const draft = async (refused = null) => {
    const prompt = [
      `Table: ${entry.table}`,
      `Columns: ${JSON.stringify(readable(cols).map((c) => ({ name: c.name, type: c.type })))}`,
      ...(refused ? [`Lark refused the earlier filter (${refused.shape}): ${refused.said}`] : []),
      wrap('the question the person asked', job.text),
    ].join('\n\n');
    const r = await G.model('draft-filter', prompt);
    if (!r.ok) return { model: r };
    const got = checkFilter(r.obj, cols);
    G.log('read.drafted', { table: entry.table_id, shape: filterShape(got.where), fallback: got.fallback, again: Boolean(refused) });
    return { f: got };
  };
  if (job.text) {
    const d = await draft();
    if (d.model) return { model: d.model };
    f = d.f;
  }
  let got;
  for (let tries = 0; ; tries++) {
    try { got = await G.pw.list(slug, entry.table_id, { conditions: f.where, limit: f.limit, cols }); break; } catch (err) {
      const code = Number(err?.larkCode ?? err?.code);
      if (!FILTER_REFUSED.has(code) || !f.where.length) return G.personFailed(job, slug, err, { item: 'reads', table: entry.table });
      G.log('read.filter-refused', { table: entry.table_id, shape: filterShape(f.where), lark_code: code, redraft: tries === 0 && Boolean(job.text) });
      if (tries === 0 && job.text) {
        const d = await draft({ shape: filterShape(f.where), said: larkSaid(err) });
        if (d.model) return { model: d.model };
        f = d.f;
        continue;
      }
      await G.replyGroup(job, G.T.filterRefused(G.T.act.reads, larkSaid(err)));
      return {};
    }
  }
  const mirror = entry.role === 'Mirror';
  await sendRows(G, job, { title: mirror ? G.T.readsAllTitle(entry.table) : G.T.readsTitle(entry.table), entry, cols, rows: got.rows, more: got.more, show: f.show, slug });
  return {};
}
