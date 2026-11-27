// The common front of all seven items: one routing run with zero tools gets the menu lines
// that are on, each as a label, and the message as material, and returns one label or none. Skipped
// when the menu has one line. A label never handed out is "none".

import { wrap } from '#shared/material.mjs';

// The lines that are on, labelled. Each entry carries its grant.
export function entries(V) {
  return V.grants.filter((g) => V.lineOn(g)).map((g, i) => ({ label: `i${i + 1}`, verb: g.verb, grant: g }));
}

const describe = (e) => {
  const g = e.grant;
  const what = { answers: 'answer a question from the wiki', creates: `add a record to ${g.table}`, reads: `look up the person's own records in ${g.table}`, changes: `change a record in ${g.table}${g.field ? ` (only ${g.field})` : ''}`, suggests: 'suggest a change to a wiki page', reports: 'report a problem with this bot', shows: `show the saved view "${g.view}" of ${g.table}` }[e.verb];
  return { label: e.label, does: what };
};

// { entry } | { none: true } | { model } (a failed run, for the caller).
export async function route(G, job) {
  const list = entries(G.V());
  if (!list.length) return { none: true };
  if (list.length === 1) return { entry: list[0] };
  const prompt = [
    `What this bot can do: ${JSON.stringify(list.map(describe))}`,
    wrap('the message the person sent', job.text),
  ].join('\n\n');
  const r = await G.model('route', prompt);
  if (!r.ok) return { model: r };
  const hit = list.find((e) => e.label === String(r.obj.pick ?? ''));
  return hit ? { entry: hit } : { none: true };
}
