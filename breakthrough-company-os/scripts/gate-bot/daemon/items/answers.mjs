// `answers`: answer from the wiki with its source.
//
// 1. The app's own index of titles under the folders shared to it (wiki.mjs), each handed to the model
//    as a label p1..pn with the question; the model names up to five labels. Labels never handed out
//    are dropped.
// 2. The program fetches those pages only, wraps each as material, and a second run answers from them
//    only, naming the labels it used. With no label left: "I found no page".
// 3. The reply goes in the group, as a reply to the message: the answer (any address in it shown as
//    code, never a link), then each source in words (title, author, review date; no link, since staff
//    may not open it), "this page has a change request not yet handled" when Requests holds an Open
//    Knowledge CR on it, and the "suggest a change" / "report a problem" buttons that are on.
// 4. The log says which labels the pick chose (of how many pages), which pages were
//    read, and whether the answer named a source, so an owner can tell a wrong pick from an answer that named
//    nothing. Labels and counts only: never a title, a question or a word of the answer.
// 5. A miss a live test showed: the one readable SOP answered the question word for word, but the pick
//    saw titles only. wiki-sync titles an SOP page by its goal line (a sentence, not a topic) and puts it
//    under a folder node titled "SOP", beside "SOP Menu"; the pick chose the folder (p1) and the menu (p3), so the page that holds the answer was never
//    read and the answer run said, rightly, that the pages read do not say. So:
//    - the pick sees each page's folder path, and which pages are folders;
//    - a folder the pick chose brings the pages under it (the folder's pages are what a folder means), within
//      the same five;
//    - the answer run says whether the pages answer (`found`), and the log names the kind: `cited`,
//      `said-not-found` or `answered-without-source`. An answer with no source is never sent as an answer:
//      it gets the plain not-found reply, as said-not-found does (no redraft: a run told to name a source
//      for text it already wrote can name one the page does not bear out, and the label check cannot tell).

import { wrap } from '#shared/material.mjs';
import { cellText } from '#shared/person-base.mjs';
import { headerOf } from '../wiki.mjs';
import { plainModelText } from '../model.mjs';
import { answerCard } from '../cards.mjs';

export const pageLink = (G, page) => `${G.web}/wiki/${page.node}`;

export async function labelled(G) {
  const pages = await G.wiki.index(G.V().folders);
  return pages.map((p, i) => ({ ...p, label: `p${i + 1}` }));
}

// What the pick is shown of a page: its label, title, the folders above it, and whether it is a folder.
export const pickEntry = (p) => ({
  label: p.label, title: p.title,
  ...(p.path && p.path.length ? { in: p.path.join(' › ') } : {}),
  ...(p.holds ? { folder: true } : {}),
});

// The pages under a page that holds pages, in index order (any depth).
export function pagesUnder(pages, folder) {
  const below = new Set([folder.node]);
  const out = [];
  for (const p of pages) if (p.parent && below.has(p.parent)) { out.push(p); below.add(p.node); }
  return out;
}

export async function pickPages(G, question, pages, max = 5) {
  const prompt = [
    `Pages: ${JSON.stringify(pages.map(pickEntry))}`,
    wrap('the question the person asked', question),
  ].join('\n\n');
  const r = await G.model('pick-pages', prompt);
  if (!r.ok) return r;
  const want = Array.isArray(r.obj.pages) ? r.obj.pages.map(String) : [];
  const chosen = [...new Set(want)].map((l) => pages.find((p) => p.label === l)).filter(Boolean).slice(0, max);
  // A folder chosen brings the pages under it, within the same cap: the pages chosen keep their places first,
  // then the folders' pages fill what is left, each read right after its folder.
  let room = max - chosen.length;
  const taken = new Set(chosen);
  const extra = new Map(chosen.map((p) => [p, []]));
  for (const p of chosen) {
    if (!p.holds) continue;
    for (const q of pagesUnder(pages, p)) {
      if (room <= 0) break;
      if (taken.has(q)) continue;
      taken.add(q); extra.get(p).push(q); room -= 1;
    }
  }
  const picked = chosen.flatMap((p) => [p, ...extra.get(p)]);
  return { ok: true, picked, chosen, added: picked.length - chosen.length, dropped: want.length - chosen.length };
}

// What the answer run's reply is: cited, said-not-found, or answered-without-source.
export function answerKind(obj, used) {
  const text = typeof obj?.answer === 'string' ? obj.answer.trim() : '';
  if (!text || obj?.found === false) return 'said-not-found';
  return used.length ? 'cited' : 'answered-without-source';
}

export async function start(G, job) {
  const T = G.T;
  if (!G.V().folders.length) { await G.replyGroup(job, T.noFolders); return {}; }
  const pages = await labelled(G);
  if (!pages.length) { await G.replyGroup(job, T.answerNone); return {}; }
  const pick = await pickPages(G, job.text, pages);
  if (!pick.ok) return { model: pick };
  if (pick.dropped) G.log('answer.labels-dropped', { n: pick.dropped });
  G.log('answer.picked', { labels: pick.chosen.map((p) => p.label).join(',') || 'none', of: pages.length, added: pick.added });
  if (!pick.picked.length) { G.log('answer.none', { stage: 'pick', of: pages.length }); await G.replyGroup(job, T.answerNone); return {}; }
  const texts = {};
  for (const p of pick.picked) {
    try { texts[p.label] = await G.wiki.fetch(p); } catch (err) { G.log('answer.fetch-failed', { code: err.code ?? null }); }
  }
  const got = pick.picked.filter((p) => texts[p.label] !== undefined);
  if (!got.length) { G.log('answer.none', { stage: 'fetch', picked: pick.picked.length }); await G.replyGroup(job, T.answerNone); return {}; }
  const prompt = [
    ...got.map((p) => wrap(`wiki page ${p.label}: ${p.title.replace(/[\r\n]+/g, ' ')}`, texts[p.label])),
    wrap('the question the person asked', job.text),
  ].join('\n\n');
  const r = await G.model('answer', prompt);
  if (!r.ok) return { model: r };
  const named = Array.isArray(r.obj.used) ? r.obj.used.map(String) : [];
  const used = named.map((l) => got.find((p) => p.label === l)).filter(Boolean);
  const kind = answerKind(r.obj, used);
  // Which of the pages read the answer cited, by label only (never a title or text); `named` counts what the
  // model said, so a label it made up shows as named=2 used=p2.
  G.log('answer.ran', { read: got.map((p) => p.label).join(','), named: named.length, sources: used.length, kind,
    used: [...new Set(used.map((p) => p.label))].join(',') || 'none' });
  if (kind !== 'cited') { G.log('answer.none', { stage: 'answer', named: named.length, sources: used.length, kind }); await G.replyGroup(job, T.answerNone); return {}; }
  // Open Knowledge CRs on the pages used.
  let open = [];
  try { open = await G.requests.open({ kind: 'Knowledge CR' }); } catch (err) { G.log('answer.requests-failed', { kind: err.kind || 'other' }); }
  const openLinks = new Set(open.map((row) => cellText(row.fields.Link).trim()));
  const sources = [...new Set(used)].map((p) => {
    const h = headerOf(texts[p.label]);
    return { title: p.title, author: h.author, reviewed: h.reviewed, node: p.node, brain: p.brain, link: pageLink(G, p), openCr: openLinks.has(pageLink(G, p)) };
  });
  const c = G.store.add({ item: 'answers', kind: 'answer', to: [], payload: { answer: plainModelText(r.obj.answer), sources, msg: job.id, chat: job.chat } });
  const menu = G.V().menu;
  const on = (v) => menu[v] && G.V().grants.some((g) => g.verb === v && G.V().lineOn(g));
  await G.replyCard(job, c, answerCard(T, c, { suggests: on('suggests'), reports: on('reports') }));
  G.log('answer.sent', { pages: sources.length });
  return {};
}
