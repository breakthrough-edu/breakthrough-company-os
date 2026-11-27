// `shows <Table> (<view>)`: show a saved view. Read-only, an existing
// view only, through the speaker's own login: no model run after routing. The view's own filter is
// convenience on top; Lark still limits the rows to what they may see. The card goes to their private chat.

import { mirrorGate, sendRows } from './reads.mjs';
import { readable } from '../filter.mjs';
import { replyData } from '#shared/lark.mjs';

const viewsIn = (d) => {
  const data = replyData(d);
  const list = data?.items || data?.views || (Array.isArray(data) ? data : []);
  return list.map((v) => ({ id: v.view_id || v.id, name: String(v.view_name || v.name || '').trim() })).filter((v) => v.id);
};

export async function start(G, job, grant) {
  const V = G.V();
  const entry = V.table(grant.table);
  if (!(await mirrorGate(G, job, entry))) return {};
  const slug = await G.ensureLogin(job.person, job);
  if (!slug) return { waiting: true };
  let cols;
  let view;
  try {
    cols = await G.pw.columns(slug, entry.table_id);
    const views = viewsIn(await G.pw.call(slug, ['base', '+view-list', '--base-token', G.cfg.data_hub, '--table-id', entry.table_id]));
    view = views.find((v) => v.name === grant.view);
  } catch (err) { return G.personFailed(job, slug, err, { item: 'shows', table: entry.table }); }
  if (!view) { await G.replyGroup(job, G.T.lineOff(grant.line, `${entry.table} has no view named ${grant.view}`)); return {}; }
  let got;
  try { got = await G.pw.list(slug, entry.table_id, { viewId: view.id, limit: 20 }); } catch (err) { return G.personFailed(job, slug, err, { item: 'shows', table: entry.table }); }
  await sendRows(G, job, {
    title: G.T.showsTitle(entry.table, grant.view), entry, cols, rows: got.rows, more: got.more,
    show: readable(cols).map((c) => c.name).slice(0, 6), url: G.link(entry.table_id, null, view.id), slug,
  });
  return {};
}
