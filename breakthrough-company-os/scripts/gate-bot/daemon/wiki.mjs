// The wiki, as the Gate bot's own app: read under the bot's own identity, one audience folder at a time.
//
// Lark keeps the bot inside what its group may hear, not this file: the app is never a wiki space
// member, link sharing is closed on every page, and the app is shared, as `container`, only the
// audience folders its group may hear (written on its Machine Registry row, `Wiki folders`). A page
// outside those folders is refused by Lark even when its token is pasted into the group.
//
// This file keeps an index of the titles under those folders (refreshed every 10 minutes; a title
// starting `Archived · ` is skipped, my-second-brain's step 13 contract) and fetches a page only by an index entry,
// never by a token a person or a model wrote. A page's author and review date come from the header
// my-second-brain's step 13 mirror prints on every page ("Page author: X · Reviewed: D · ...").

import { now } from '#shared/util.mjs';
import { apiArgs, replyData, listOf } from '#shared/lark.mjs';

export const WIKI_LIMITS = { REFRESH_MS: 10 * 60_000, MAX_PAGES: 500, MAX_DEPTH: 6, PAGE_CHARS: 12_000 };
const ARCHIVED = /^Archived · /;
const PAGE_TYPES = ['docx', 'doc'];

// The step 13 mirror header, first lines of the page: author and review date in words.
export function headerOf(text) {
  const head = String(text || '').split('\n').slice(0, 6).join('\n');
  const m = /Page author:\s*([^·\n]+?)\s*·\s*Reviewed:\s*([^·\n]+?)\s*(?:·|$)/m.exec(head) || /页面作者[:：]\s*([^·\n]+?)\s*·\s*复查[:：]\s*([^·\n]+?)\s*(?:·|$)/m.exec(head);
  if (!m) return { author: null, reviewed: null };
  const reviewed = /not yet reviewed|未复查|inherited/i.test(m[2]) ? null : m[2].trim();
  return { author: m[1].trim(), reviewed };
}

export function createWiki({ call, log = () => {}, limits = {} }) {
  const L = { ...WIKI_LIMITS, ...limits };
  let pages = [];
  let at = 0;
  let key = '';

  async function nodeInfo(token) {
    const d = await call(apiArgs('GET', '/open-apis/wiki/v2/spaces/get_node', { params: { token } }));
    return replyData(d)?.node || null;
  }
  async function children(spaceId, parent) {
    const out = [];
    let pageToken = '';
    for (let i = 0; i < 50; i++) {
      const answer = await call(apiArgs('GET', `/open-apis/wiki/v2/spaces/${encodeURIComponent(spaceId)}/nodes`,
        { params: { parent_node_token: parent, page_size: 50, ...(pageToken ? { page_token: pageToken } : {}) } }));
      const d = replyData(answer);
      out.push(...listOf(answer, 'items'));
      if (!d?.has_more || !d?.page_token) break;
      pageToken = d.page_token;
    }
    return out;
  }

  // Every page under the folders, as { label?, title, node, obj_token, brain, audience, path, parent, holds }.
  // `path` is the titles of the folders above the page, the shared folder's own
  // first ("Whole company", "SOP"); `holds` is true for a page that holds pages (wiki-sync's folder nodes:
  // "SOP" holds the SOP pages). Why: a pick that saw titles only missed an SOP whose title was its goal line
  // alone. my-second-brain's wiki-sync now titles an SOP page `<file name> · <goal line>`, so the title
  // carries the name too; the folder path stays as a second guard (an older push, or a page titled by hand).
  async function index(folders, { force = false } = {}) {
    const k = JSON.stringify(folders);
    if (!force && k === key && now() - at < L.REFRESH_MS) return pages;
    const out = [];
    for (const f of folders) {
      let root;
      try { root = await nodeInfo(f.token); } catch (err) { log('wiki.folder-refused', { code: err.code ?? null }); continue; }
      if (!root?.space_id) continue;
      const walk = async (parent, depth, path) => {
        if (depth > L.MAX_DEPTH || out.length >= L.MAX_PAGES) return;
        let kids = [];
        try { kids = await children(root.space_id, parent); } catch (err) { log('wiki.children-failed', { code: err.code ?? null }); return; }
        for (const n of kids) {
          if (out.length >= L.MAX_PAGES) break;
          const title = String(n.title || '').trim();
          if (ARCHIVED.test(title)) continue;
          if (PAGE_TYPES.includes(n.obj_type) && n.obj_token) {
            out.push({ title: title || '(untitled)', node: n.node_token, obj_token: n.obj_token, brain: f.brain, audience: f.audience,
              path, parent, holds: Boolean(n.has_child) });
          }
          if (n.has_child) await walk(n.node_token, depth + 1, [...path, title || '(untitled)']);
        }
      };
      const rootTitle = String(root.title || '').trim();
      await walk(f.token, 1, rootTitle ? [rootTitle] : []);
    }
    pages = out; at = now(); key = k;
    log('wiki.indexed', { pages: out.length, folders: folders.length });
    return pages;
  }

  // One page's text, by its index entry only.
  async function fetch(page) {
    const d = replyData(await call(apiArgs('GET', `/open-apis/docx/v1/documents/${encodeURIComponent(page.obj_token)}/raw_content`)));
    return String(d?.content ?? '').slice(0, L.PAGE_CHARS);
  }

  return { index, fetch, cached: () => pages };
}
