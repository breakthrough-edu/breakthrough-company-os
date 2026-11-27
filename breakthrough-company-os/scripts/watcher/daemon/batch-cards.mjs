// The Watcher's batch card.
//
// One live card per Watcher per person. Rows a person must look at first are open on top; the
// rest fold into a panel. Per row: 「改」 opens a small form card for that row, 「退回」 returns it
// (it is never written). At the bottom: 「写入 N 笔」 writes every row that does not touch money.
// A row that touches money has its own 「写入这笔」; when the person who pressed is not the one who
// approves money, that press only proposes, and a second card goes to the approver, whose own
// login writes it.
//
// Every row and every card has a fingerprint; a button carries the card's. A fix or a return
// changes it and repaints; a press carrying an old one is refused ("this card changed"). The
// checks at the top of a press, the single-use claim, the repaint that never throws and the
// startup recovery are the shared card core (#shared/card-core.mjs), the Remote Port's own.
//
// What a card shows from a message (the sender's words, the values read from them) is shown as
// plain text, never as markdown: nothing a sender wrote can become a link, a button or a format.

import { join } from 'node:path';
import { readJson, writeJsonAtomic, sha256, newId, now, iso } from '#shared/util.mjs';
import { renderCard } from '#shared/lark.mjs';
import { admitPress, claim, paintCard, createInflight, recoverClaimed } from '#shared/card-core.mjs';

export const BATCH_LIMITS = {
  ROW_CAP: 12,                    // rows on one card (12 to start; tune it from real cards)
  MAX_ATTEMPTS: 3,                // tries per row
  CARD_BYTES: 28_000,             // a card's JSON stays under this (Lark's limit is near 30 KB; unproven)
  EXPIRE_MS: 7 * 24 * 3600_000,   // unpressed rows expire, never written
  QUOTE_CHARS: 300,
  TAPS_KEEP: 2000,
};

// A row's states. `open` waits for a press; `claimed` is being written; the rest are final except
// `proposed` (a money row waiting for its approver).
const FINAL = new Set(['written', 'unconfirmed', 'failed', 'returned', 'declined', 'expired', 'stale']);
const LIVE_CARD = 'live';

const T = {
  zh: {
    title: (ch, n, k) => `${ch}: ${n} 笔等你看${k ? `, ${k} 笔要先核` : ''}`,
    // Every row pressed, each outcome named and nothing named at zero (a card with only a money row
    // never says 「写好 0 笔」); a money row still waiting for its approver is one of them (a live
    // test: 「写好 1 笔」 in green while the body said 「等 Alex Tan 批」).
    titleDone: (ch, { w, u, f, d, wait }) => `${ch}: ${[w && `写好 ${w} 笔`, u && `${u} 笔写了, 读回对不上`, f && `${f} 笔没写成`, d && `${d} 笔没批, 不写`,
      ...wait.map(([who, k]) => `${k} 笔等 ${who} 批`)].filter(Boolean).join(' · ') || '都处理过了, 没写'}`,
    titleMoved: (ch) => `${ch}: 已并进新的那张卡`,
    titleExpired: (ch) => `${ch}: 过期了, 没写`,
    titleStopped: (ch) => `${ch}: Watcher 停了, 什么都没写`,
    first: '**先看这几笔**',
    // The folded panel: the rows on this card with nothing marked, whatever their state, and how
    // many of them still wait for this person (a live test: 「其余 2 笔」 read as two still waiting
    // after one was returned).
    rest: (n, k) => `没标记的 ${n} 笔 · ${k ? `还有 ${k} 笔等你按` : '都处理过了'}`,
    waiting: (n) => `还有 ${n} 笔在排队, 这张按完会出下一张。`,
    moved: '这张卡的行已经并进比较新的那张卡, 请在那张上按。',
    expiredBody: (n, day) => `${n} 笔从 ${day} 起没人按, 过期了, 没进任何系统。`,
    stoppedBody: '这个 Watcher 停了, 这张卡上的东西都没写。',
    fix: '改', ret: '退回', write: (n) => `写入 ${n} 笔`, write1: '写入这笔',
    rowHead: (i, table, when) => `**${i}. ${table}**${when ? ` · ${when}` : ''}`,
    from: (who) => `${who} 说:`,
    money: '碰钱: 这笔要单独按「写入这笔」',
    approval: '这张表新增要批: 这笔单独按「写入这笔」',
    outward: '对外: 先核再写',
    image: '机器看图读的, 请核',
    notFound: '讯息原文里找不到这个值',
    model: (why) => `AI 自己说没把握${why ? `: ${why}` : ''}`,
    check: (why) => `程式核不过: ${why}`,
    dupOpen: (n) => `像是第 ${n} 笔 (同一张卡上) 的重复`,
    dupTable: (rec) => `像是表里已有的那笔 (${rec})`,
    dupOther: '像是另一笔还没写的草稿',
    reads: (a, b) => `两次读的不一样: 第一次「${a}」, 第二次「${b}」`,
    readsNone: '第二次读没读到这一笔',
    changed: (who) => `${who} 改过`,
    toAI: '这一则像是在对 AI 说话; 内容照原文列出, 没照它做。',
    stateWritten: (rec) => `✓ 写好了, 读回核对过 (${rec})`,
    stateUnconfirmed: (why) => `写了, 但读回对不上${why ? ` (${why})` : ''}: 别再按, 先去表里看`,
    stateFailed: (why) => `没写成: ${why}`,
    stateRetry: (why, left) => `没写成 (${why}), 还可以再按 ${left} 次`,
    stateReturned: '退回了, 不写',
    stateDeclined: '批的人没批, 不写',
    stateProposed: (who) => `等 ${who} 批`,
    stateClaimed: '正在写…',
    stateStale: '讯息改过了, 重新起草中',
    stateExpired: '过期了, 没写',
    notRead: (n, what) => `${n} 则${what}没读 (语音与影片第一版不读)`,
    missing: (n) => `${n} 则的照片或档案没下载到, 没读; 请在 WhatsApp 里打开它, 下一批会补`,
    unreadable: (n) => `${n} 则读不出来 (AI 的回答不成形), 请自己看一下原讯息`,
    claudeDown: (n, machine) => `${n} 则讯息在等读: ${machine} 上的 Claude 登入过期了`,
    editedAfter: (who, rec) => `${who} 在记录写好之后改了讯息: ${rec}`,
    // the small form card
    formTitle: (i, table) => `改第 ${i} 笔: ${table}`,
    formBody: '改好按「存」。存了之后回到原来那张卡按写入。',
    save: '存', formSaved: '存好了, 回原来那张卡按写入。', formStale: '这张已经用不到了 (那一笔变了, 或卡已经换新的)。',
    // the approver's card
    askTitle: (ch) => `${ch}: 1 笔碰钱的等你批`,
    askBody: (who) => `${who} 按了写入, 碰钱的要你批了才写, 用你的身份写进去。`,
    approve: '批准写入', decline: '不批',
    askDone: (s) => `已处理: ${s}`,
    askOutcome: (ch, st) => `${ch}: 碰钱的 1 笔${({ written: '批了, 写好了', unconfirmed: '写了, 读回对不上', failed: '没写成', declined: '没批, 不写', claimed: '正在写', expired: '7 天没人批, 过期了, 没写' })[st] || '不用批了'}`,
    secondRead: '第二次读:',
  },
  en: {
    title: (ch, n, k) => `${ch}: ${n} to look at${k ? `, ${k} to check first` : ''}`,
    titleDone: (ch, { w, u, f, d, wait }) => `${ch}: ${[w && `${w} written`, u && `${u} written, read-back does not match`, f && `${f} not written`, d && `${d} declined, not written`,
      ...wait.map(([who, k]) => `${k} waiting for ${who}`)].filter(Boolean).join(' · ') || 'all handled, nothing written'}`,
    titleMoved: (ch) => `${ch}: moved to the newer card`,
    titleExpired: (ch) => `${ch}: expired, nothing written`,
    titleStopped: (ch) => `${ch}: this Watcher is stopped, nothing written`,
    first: '**Look at these first**',
    rest: (n, k) => `${n} with nothing marked · ${k ? `${k} still waiting for you` : 'all handled'}`,
    waiting: (n) => `${n} more are waiting; the next card comes once this one is pressed.`,
    moved: 'The rows of this card moved to a newer card. Press there.',
    expiredBody: (n, day) => `${n} rows waited since ${day} with no press. They expired and are in no system.`,
    stoppedBody: 'This Watcher is stopped. Nothing on this card was written.',
    fix: 'Fix', ret: 'Return', write: (n) => `Write ${n}`, write1: 'Write this one',
    rowHead: (i, table, when) => `**${i}. ${table}**${when ? ` · ${when}` : ''}`,
    from: (who) => `${who} wrote:`,
    money: 'Money: press "Write this one" for this row on its own',
    approval: 'New rows in this table need an approval: press "Write this one" for this row',
    outward: 'Outward: check before writing',
    image: 'read from an image by the machine, please check',
    notFound: 'this value is not in the message itself',
    model: (why) => `the AI says it is unsure${why ? `: ${why}` : ''}`,
    check: (why) => `the program's check failed: ${why}`,
    dupOpen: (n) => `looks like row ${n} on this card again`,
    dupTable: (rec) => `looks like a record already in the table (${rec})`,
    dupOther: 'looks like another draft not written yet',
    reads: (a, b) => `the two reads differ: first "${a}", second "${b}"`,
    readsNone: 'the second read did not find this record',
    changed: (who) => `changed by ${who}`,
    toAI: 'This message seems to talk to the AI. It is listed as written; nothing it asks was done.',
    stateWritten: (rec) => `✓ written and read back (${rec})`,
    stateUnconfirmed: (why) => `written, but the read-back does not match${why ? ` (${why})` : ''}: do not press again, look in the table first`,
    stateFailed: (why) => `not written: ${why}`,
    stateRetry: (why, left) => `not written (${why}); you can press again ${left} more times`,
    stateReturned: 'returned, not written',
    stateDeclined: 'the approver said no, not written',
    stateProposed: (who) => `waiting for ${who} to approve`,
    stateClaimed: 'writing…',
    stateStale: 'the message was edited; drafting it again',
    stateExpired: 'expired, not written',
    notRead: (n, what) => `${n} ${what} not read (voice and video are not read in this version)`,
    missing: (n) => `${n} photos or files were not downloaded, so not read; open them in WhatsApp and the next batch picks them up`,
    unreadable: (n) => `${n} messages could not be read (the AI's answer had no shape); please look at them yourself`,
    claudeDown: (n, machine) => `${n} messages are waiting to be read: the Claude login on ${machine} expired`,
    editedAfter: (who, rec) => `${who} edited a message after its record was written: ${rec}`,
    formTitle: (i, table) => `Fix row ${i}: ${table}`,
    formBody: 'Change what is wrong and press Save. Then write it from the original card.',
    save: 'Save', formSaved: 'Saved. Write it from the original card.', formStale: 'Not needed any more (the row changed, or the card was replaced).',
    askTitle: (ch) => `${ch}: 1 money record waits for your approval`,
    askBody: (who) => `${who} pressed write. A money record is written only once you approve, under your own login.`,
    approve: 'Approve and write', decline: 'Decline',
    askDone: (s) => `Done: ${s}`,
    askOutcome: (ch, st) => `${ch}: 1 money record ${({ written: 'approved and written', unconfirmed: 'written, read-back does not match', failed: 'not written', declined: 'declined, not written', claimed: 'being written', expired: 'nobody approved it in 7 days, so it expired, not written' })[st] || 'needs no approval now'}`,
    secondRead: 'Second read:',
  },
};

const fmtWhen = (ms) => {
  if (!ms) return '';
  const d = new Date(ms);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};
const fmtDay = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const plain = (content, extra = {}) => ({ tag: 'div', text: { tag: 'plain_text', content: String(content || ' '), ...extra } });
const md = (content) => ({ tag: 'markdown', content });

// [fingerprints]
export function rowFingerprint(r) {
  const fields = Object.keys(r.fields).sort().map((k) => [k, String(r.fields[k])]);
  return sha256(JSON.stringify([r.table_id, r.table, fields, [...r.from].sort(), r.state, r.changed?.at || null])).slice(0, 16);
}
export function cardFingerprint(card, rows) {
  return sha256(JSON.stringify([card.id, card.rowIds.map((id) => [id, rows[id] ? rowFingerprint(rows[id]) : null])])).slice(0, 16);
}

// A row with its own button: money, or a table whose new rows need an approval.
export const ownPress = (r) => Boolean(r.money || r.approval);
export const lookFirst = (r) => ownPress(r) || r.outward || r.unsure.length > 0 || r.toAI || Boolean(r.dup);

// [rendering] pure: the same state renders the same card, byte for byte.
function markLines(r, t, rowNo) {
  const out = [];
  if (r.money) out.push(t.money);
  else if (r.approval) out.push(t.approval);
  if (r.outward) out.push(t.outward);
  for (const u of r.unsure) {
    const f = u.field ? `${u.field}: ` : '';
    if (u.rule === 'image') out.push(`${f}${t.image}`);
    else if (u.rule === 'not-found') out.push(`${f}${t.notFound}`);
    else if (u.rule === 'model') out.push(`${f}${t.model(u.why)}`);
    else if (u.rule === 'check') out.push(`${f}${t.check(u.why)}`);
    else if (u.rule === 'reads-differ') out.push(u.field ? `${f}${t.reads(u.first, u.second)}` : t.readsNone);
    else if (u.rule === 'duplicate' && r.dup) {
      if (r.dup.kind === 'table') out.push(t.dupTable(r.dup.record));
      else if (rowNo.has(r.dup.row)) out.push(t.dupOpen(rowNo.get(r.dup.row)));
      else out.push(t.dupOther);
    } else if (u.rule === 'edited') out.push(t.stateStale);
  }
  if (r.changed) out.push(t.changed(r.changed.name));
  return [...new Set(out)];
}

function stateLine(r, t, people, maxAttempts) {
  switch (r.state) {
    case 'written': return t.stateWritten(r.record);
    case 'unconfirmed': return t.stateUnconfirmed(r.lastError || '');
    case 'failed': return t.stateFailed(r.lastError || '');
    case 'returned': return t.stateReturned;
    case 'declined': return t.stateDeclined;
    case 'proposed': return t.stateProposed(people[r.approver]?.name || r.approver);
    case 'claimed': return t.stateClaimed;
    case 'stale': return t.stateStale;
    case 'expired': return t.stateExpired;
    default: return r.lastError ? t.stateRetry(r.lastError, Math.max(0, maxAttempts - (r.attempts || 0))) : null;
  }
}

function rowElements(r, i, { t, card, people, rowNo, quoteChars, maxAttempts, buttons }) {
  const els = [md(t.rowHead(i, r.table, fmtWhen(r.sentAt)))];
  // The values the model read, and the sender's words: plain text only.
  els.push(plain(Object.entries(r.fields).map(([k, v]) => `${k}: ${v}`).join('\n')));
  if (r.secondRead && r.unsure.some((u) => u.rule === 'reads-differ')) {
    els.push(plain(`${t.secondRead}\n${Object.entries(r.secondRead).map(([k, v]) => `${k}: ${v}`).join('\n')}`));
  }
  const marks = markLines(r, t, rowNo);
  if (marks.length) els.push(plain(marks.map((m) => `⚠ ${m}`).join('\n')));
  if (r.toAI) els.push(plain(`⚠ ${t.toAI}`));
  if (quoteChars > 0 && r.quote) els.push(plain(`${t.from(r.sender || '')}\n${r.quote.slice(0, quoteChars)}`, { text_color: 'grey' }));
  const s = stateLine(r, t, people, maxAttempts);
  if (s) els.push(plain(s));
  if (buttons && r.state === 'open') {
    const b = (text, k, type = 'default') => ({ tag: 'column', width: 'auto', elements: [{ tag: 'button', text: { tag: 'plain_text', content: text }, type, behaviors: [{ type: 'callback', value: { k, c: card.id, r: r.id, fp: card.fp } }] }] });
    const cols = [b(t.fix, 'fix'), b(t.ret, 'return')];
    if (ownPress(r)) cols.push(b(t.write1, 'write1', 'primary'));
    els.push({ tag: 'column_set', columns: cols });
  }
  return els;
}

export function renderBatch(card, rows, { lang = 'zh', people = {}, notes = [], quoteChars = BATCH_LIMITS.QUOTE_CHARS, maxAttempts = BATCH_LIMITS.MAX_ATTEMPTS } = {}) {
  const t = T[lang] || T.zh;
  const list = card.rowIds.map((id) => rows[id]).filter(Boolean);
  const rowNo = new Map(list.map((r, i) => [r.id, i + 1]));
  const live = card.state === LIVE_CARD;
  const open = list.filter((r) => r.state === 'open');
  const first = list.filter(lookFirst);
  const rest = list.filter((r) => !lookFirst(r));
  const written = list.filter((r) => r.state === 'written').length;
  const notDone = list.filter((r) => ['failed', 'unconfirmed'].includes(r.state)).length;
  const settled = list.every((r) => FINAL.has(r.state) || r.state === 'proposed');

  let title; let template; const body = [];
  if (card.state === 'moved') { title = t.titleMoved(card.channel); template = 'grey'; body.push(t.moved); }
  else if (card.state === 'expired') { title = t.titleExpired(card.channel); template = 'grey'; body.push(t.expiredBody(card.expiredCount || 0, fmtDay(Date.parse(card.sentAt)))); }
  else if (card.state === 'stopped') { title = t.titleStopped(card.channel); template = 'grey'; body.push(t.stoppedBody); }
  else if (settled && list.length) {
    // Waiting for an approver: orange (a person still has to act), never green. Then red if any row
    // did not get written as it should, green if any was written, grey when nothing was.
    const waitBy = new Map();
    for (const r of list.filter((x) => x.state === 'proposed')) { const who = people[r.approver]?.name || r.approver; waitBy.set(who, (waitBy.get(who) || 0) + 1); }
    const declined = list.filter((r) => r.state === 'declined').length;
    const unconfirmed = list.filter((r) => r.state === 'unconfirmed').length;
    title = t.titleDone(card.channel, { w: written, u: unconfirmed, f: notDone - unconfirmed, d: declined, wait: [...waitBy] });
    template = waitBy.size ? 'orange' : notDone ? 'red' : written ? 'green' : 'grey';
  }
  else { title = t.title(card.channel, open.length, open.filter(lookFirst).length); template = list.some((r) => r.state === 'claimed') ? 'blue' : 'orange'; }
  for (const n of notes) body.push(n);
  if (live && card.waiting) body.push(t.waiting(card.waiting));

  const buttons = live && !settled;
  const extra = [];
  const opts = { t, card, people, rowNo, quoteChars, maxAttempts, buttons };
  if (first.length) {
    extra.push(md(t.first));
    for (const r of first) extra.push(...rowElements(r, rowNo.get(r.id), opts));
  }
  if (rest.length) {
    const inner = [];
    for (const r of rest) inner.push(...rowElements(r, rowNo.get(r.id), opts));
    extra.push({ tag: 'collapsible_panel', expanded: !first.length, header: { title: { tag: 'plain_text', content: t.rest(rest.length, rest.filter((r) => r.state === 'open').length) } }, elements: inner });
  }
  const n = open.filter((r) => !ownPress(r)).length;
  const bottom = buttons && n ? [{ text: t.write(n), type: 'primary', value: { k: 'write', c: card.id, fp: card.fp } }] : [];
  return { title, template, markdown: body.join('\n') || ' ', extra, buttons: bottom };
}

// The card under the size budget: quotes shorten, then go, before anything else does.
export function fitBatch(card, rows, opts = {}) {
  for (const q of [BATCH_LIMITS.QUOTE_CHARS, 120, 0]) {
    const c = renderBatch(card, rows, { ...opts, quoteChars: q });
    if (Buffer.byteLength(JSON.stringify(renderCard(c))) <= (opts.cardBytes || BATCH_LIMITS.CARD_BYTES)) return c;
  }
  return renderBatch(card, rows, { ...opts, quoteChars: 0 });
}

const DATE_TYPE = /date/;
export function renderForm(form, row, { lang = 'zh', columns = [], rowNo = 1 } = {}) {
  const t = T[lang] || T.zh;
  if (form.state !== 'open') {
    return { title: t.formTitle(rowNo, row.table), template: form.state === 'saved' ? 'green' : 'grey', markdown: form.state === 'saved' ? t.formSaved : t.formStale };
  }
  const inputs = [];
  form.cols.forEach((name, i) => {
    const col = columns.find((c) => c.name === name) || { name, type: 'text' };
    const v = row.fields[name] ?? '';
    inputs.push(plain(name, { text_size: 'notation' }));
    const nm = `c${i}`;
    if (col.options?.length && /select/.test(String(col.type))) {
      inputs.push({ tag: 'select_static', name: nm, options: col.options.map((o) => ({ text: { tag: 'plain_text', content: o }, value: o })), ...(col.options.includes(v) ? { initial_option: v } : {}) });
    } else if (DATE_TYPE.test(String(col.type)) && /^\d{4}-\d{2}-\d{2}/.test(String(v))) {
      inputs.push({ tag: 'date_picker', name: nm, initial_date: String(v).slice(0, 10) });
    } else {
      inputs.push({ tag: 'input', name: nm, default_value: String(v), max_length: 1000 });
    }
  });
  inputs.push({ tag: 'button', name: 'save', text: { tag: 'plain_text', content: t.save }, type: 'primary', form_action_type: 'submit' });
  return { title: t.formTitle(rowNo, row.table), template: 'orange', markdown: t.formBody, extra: [{ tag: 'form', name: 'fix', elements: inputs }] };
}

export function renderAsk(ask, row, { lang = 'zh', people = {} } = {}) {
  const t = T[lang] || T.zh;
  const els = [plain(Object.entries(row.fields).map(([k, v]) => `${k}: ${v}`).join('\n'))];
  if (row.secondRead) els.push(plain(`${t.secondRead}\n${Object.entries(row.secondRead).map(([k, v]) => `${k}: ${v}`).join('\n')}`));
  if (row.quote) els.push(plain(`${t.from(row.sender || '')}\n${row.quote.slice(0, BATCH_LIMITS.QUOTE_CHARS)}`, { text_color: 'grey' }));
  if (row.toAI) els.push(plain(`⚠ ${t.toAI}`));
  const s = stateLine(row, t, people, BATCH_LIMITS.MAX_ATTEMPTS);
  const live = ask.state === 'open';
  // Handled, the title says how it ended, as the person's own card does (a live test: it kept
  // 「1 笔碰钱的等你批」 after the write).
  const ended = ({ written: 'green', unconfirmed: 'red', failed: 'red', claimed: 'blue' })[row.state] || 'grey';
  return {
    title: live ? t.askTitle(ask.channel) : t.askOutcome(ask.channel, row.state),
    template: live ? 'orange' : ended,
    markdown: live ? t.askBody(people[ask.proposer]?.name || ask.proposer) : t.askDone(s || row.state),
    extra: els,
    buttons: live ? [{ text: t.approve, type: 'primary', value: { k: 'approve', a: ask.id, fp: ask.fp } }, { text: t.decline, value: { k: 'decline', a: ask.id, fp: ask.fp } }] : [],
  };
}

// [the cards]
// cfg.people: slug -> { name, open_id, chat_id } (the bot's open_id space). hooks:
//   write(slug, row) -> { state: written|unconfirmed|failed|retry|login, record, why }
//   preflight() -> { ok, why }            the registry checks, fresh, before any write
//   recheck(row) -> 'same'|'edited'|'deleted'   the cited messages, read again
//   approverFor(row) -> slug|null         who must approve this money row (null: the presser may)
//   backupFor(row) -> slug|null           who also gets the approval card at twice the overdue hours
//   overdueFor(row) -> hours              when the approver is reminded (the table's Overdue hours)
//   columns(row) -> [columns]             for the form card
//   recheckFields(row) -> unsure[]        the program's checks on changed values
//   returned(row, slug), written(row, slug), expired(rows), stale(row), authorise(slug)
//   remind(card, slug, kind)              a private line (overdue, backup; ask-overdue, ask-backup)
//   askExpired(row, ask)                  a money row nobody approved in 7 days: the proposer is told
export function createBatchCards({ cfg, paths, lark, log, hooks, limits = {} }) {
  const L = { ...BATCH_LIMITS, ...limits, ...(cfg.timing || {}) };
  const lang = cfg.lang === 'en' ? 'en' : 'zh';
  const t = T[lang];
  const file = join(paths.state, 'cards.json');
  const S = readJson(file, null) || {};
  S.taps ||= []; S.rows ||= {}; S.cards ||= {}; S.forms ||= {}; S.asks ||= {}; S.notes ||= {};
  const save = () => { S.taps = S.taps.slice(-L.TAPS_KEEP); writeJsonAtomic(file, S); };
  const people = () => cfg.people || {};
  const byOpen = (openId) => Object.entries(people()).find(([, p]) => p.open_id === openId)?.[0] || null;
  const inflight = createInflight();

  const liveCardOf = (watcher, slug) => Object.values(S.cards).find((c) => c.watcher === watcher && c.person === slug && c.state === LIVE_CARD) || null;
  const notesFor = (watcher) => S.notes[watcher] || [];
  const render = (c) => fitBatch(c, S.rows, { lang, people: people(), notes: c.notes || [], maxAttempts: L.MAX_ATTEMPTS, cardBytes: L.CARD_BYTES });
  const refresh = (c) => { c.fp = cardFingerprint(c, S.rows); };

  async function paint(c) {
    refresh(c);
    let ok = true;
    for (const d of c.deliveries) {
      const item = { id: c.id, cardId: d.cardId, seq: d.seq };
      ok = (await paintCard({ lark, item, card: () => render(c), save: () => { d.seq = item.seq; save(); }, log, idField: 'card' })) && ok;
    }
    return ok;
  }

  async function deliver(c, slug) {
    const p = people()[slug];
    if (!p?.chat_id) { log('card.no-chat', { card: c.id, person: slug }); return false; }
    try {
      const { cardId, messageId } = await lark.sendCard(render(c), { to: { chat_id: p.chat_id }, idempotencyKey: `${c.id}:${slug}` });
      c.deliveries.push({ person: slug, cardId, messageId, seq: 1 });
      save();
      log('card.sent', { card: c.id, person: slug, rows: c.rowIds.length });
      return true;
    } catch (err) { log('card.send-failed', { card: c.id, person: slug, code: err.code }); return false; }
  }

  // [rows in] rows drafted from a burst, or mapped from an Intake row.
  function addRows(rows) {
    for (const r of rows) {
      S.rows[r.id] = { ...r, state: 'open', attempts: 0, card: null, createdAt: iso() };
    }
    save();
  }
  const rowsOf = (watcher) => Object.values(S.rows).filter((r) => r.watcher === watcher);
  // Rows waiting for a press, not yet on any card or on a live one, oldest first, look-first first.
  function pending(watcher) {
    return rowsOf(watcher).filter((r) => r.state === 'open')
      .sort((a, b) => (Number(lookFirst(b)) - Number(lookFirst(a))) || ((a.sentAt || 0) - (b.sentAt || 0)));
  }
  const addNote = (watcher, line) => { (S.notes[watcher] ||= []).push(line); save(); };

  // [a batch] One live card per person, always: an unpressed card's open rows move into the new
  // one, and the old card turns grey. Returns 'sent' | 'same' | 'empty' | 'failed'.
  async function batch(w, { extraNotes = [] } = {}) {
    const slug = w.confirmer;
    const old = liveCardOf(w.name, slug);
    const open = pending(w.name);
    const notes = [...notesFor(w.name), ...extraNotes];
    if (!open.length && !notes.length) return 'empty';
    const take = open.slice(0, L.ROW_CAP);
    const onOld = old ? new Set(old.rowIds.filter((id) => S.rows[id]?.state === 'open')) : new Set();
    if (old && take.every((r) => onOld.has(r.id)) && take.length === onOld.size && !notes.length) return 'same';
    const c = {
      id: newId('wcard'), watcher: w.name, channel: w.channel || w.name, person: slug, rowIds: take.map((r) => r.id),
      waiting: open.length - take.length, deliveries: [], state: LIVE_CARD, sentAt: iso(), notes, backupAt: null, remindedAt: null,
    };
    for (const r of take) r.card = c.id;
    refresh(c);
    S.cards[c.id] = c;
    S.notes[w.name] = [];
    save();
    if (old) {
      old.state = 'moved';
      // An open row that did not fit under the cap waits for the next card.
      for (const id of old.rowIds) if (S.rows[id]?.card === old.id && S.rows[id].state === 'open') S.rows[id].card = null;
      for (const f of Object.values(S.forms)) if (f.card === old.id && f.state === 'open') { f.state = 'stale'; await paintForm(f); }
      save();
      await paint(old);
    }
    const ok = await deliver(c, slug);
    return ok ? 'sent' : 'failed';
  }

  // [presses]
  function handlePress(ev) {
    return inflight.track(async () => {
      try { return await press(ev); } catch (err) { log('card.press-error', { error: err.name }); return { status: 'error' }; }
    });
  }

  async function press(ev) {
    const admitted = admitPress(ev, { isOperator: (id) => Boolean(byOpen(id)), chatOk: null, taps: S.taps, save, log });
    if (admitted.status) return { status: admitted.status };
    const slug = byOpen(ev.operator_id);
    const v = admitted.value || {};
    const formValue = parseForm(ev.form_value);
    // A form card's submit button carries no value: the form is found by its own message.
    const form = Object.values(S.forms).find((f) => f.messageId && f.messageId === ev.message_id) || null;
    if (form || formValue) return pressForm(ev, slug, form, formValue);
    if (v.k === 'approve' || v.k === 'decline') return pressAsk(ev, slug, v);
    const c = typeof v.c === 'string' ? S.cards[v.c] : null;
    if (!c) { log('card.press-unknown', {}); return { status: 'unknown' }; }
    const d = c.deliveries.find((x) => x.person === slug);
    if (!d) { log('card.press-refused', { why: 'person', card: c.id }); return { status: 'wrong-operator' }; }
    if (ev.chat_id && ev.chat_id !== people()[slug].chat_id) { log('card.press-refused', { why: 'chat', card: c.id }); return { status: 'wrong-chat' }; }
    if (!ev.message_id || ev.message_id !== d.messageId) { log('card.press-refused', { why: 'message', card: c.id }); return { status: 'wrong-message' }; }
    if (c.state !== LIVE_CARD) { await paint(c); return { status: `card-${c.state}` }; }
    if (v.fp !== c.fp || cardFingerprint(c, S.rows) !== c.fp) {
      log('card.press-refused', { why: 'fingerprint', card: c.id });
      await paint(c);
      return { status: 'fingerprint-mismatch' };
    }
    if (v.k === 'write') return writeRest(c, slug);
    const r = typeof v.r === 'string' && c.rowIds.includes(v.r) ? S.rows[v.r] : null;
    if (!r) { log('card.press-unknown', { card: c.id }); return { status: 'unknown-row' }; }
    if (r.state !== 'open') { await paint(c); return { status: `row-${r.state}` }; }
    if (v.k === 'fix') return openForm(c, r, slug);
    if (v.k === 'return') {
      r.state = 'returned'; r.returnedBy = slug; r.returnedAt = iso();
      save();
      try { await hooks.returned(r, slug); } catch (err) { log('card.hook-failed', { hook: 'returned', error: err.name }); }
      log('row.returned', { card: c.id, row: r.id });
      await paint(c);
      return { status: 'returned' };
    }
    if (v.k === 'write1') {
      if (!ownPress(r)) return { status: 'not-money' };
      const approver = hooks.approverFor(r);
      if (approver && approver !== slug) return propose(c, r, slug, approver);
      return writeRows(c, [r], slug);
    }
    log('card.press-ignored', {});
    return { status: 'ignored' };
  }

  function parseForm(v) {
    if (!v) return null;
    if (typeof v === 'object') return v;
    try { const o = JSON.parse(v); return o && typeof o === 'object' ? o : null; } catch { return null; }
  }

  // [the write] Every row its own unit: claimed on disk before its write, read back after.
  async function writeRest(c, slug) {
    const rows = c.rowIds.map((id) => S.rows[id]).filter((r) => r && r.state === 'open' && !ownPress(r));
    if (!rows.length) return { status: 'nothing' };
    return writeRows(c, rows, slug);
  }

  async function writeRows(c, rows, slug, { asApprover = false } = {}) {
    // The claim, for every row, before anything awaits: a second press finds them claimed.
    for (const r of rows) claim(r, () => {}, { claimedBy: slug });
    save();
    if (c) await paint(c);
    log('card.claimed', { card: c?.id || null, rows: rows.length, person: slug });
    const back = (r, why) => { Object.assign(r, { state: 'open', lastError: why, attempts: Math.max(0, (r.attempts || 1) - 1) }); };
    const pre = await hooks.preflight(rows[0]?.watcher);
    if (!pre.ok) {
      for (const r of rows) back(r, pre.why);
      save(); if (c) await paint(c);
      log('card.preflight-failed', { card: c?.id || null });
      return { status: 'preflight', why: pre.why };
    }
    const done = { written: 0, failed: 0, login: false };
    for (const r of rows) {
      if (done.login) { back(r, r.lastError); continue; }
      const seen = await hooks.recheck(r);
      if (seen !== 'same') {
        r.state = 'stale'; r.lastError = seen;
        save();
        try { await hooks.stale(r); } catch {}
        continue;
      }
      let res;
      try { res = await hooks.write(slug, r); } catch (err) { res = { state: 'retry', why: err.message || err.name }; }
      if (res.state === 'login') {
        done.login = true;
        back(r, res.why);
        save();
        // The sign-in runs on its own (it waits for the person, up to minutes); the card is repainted now.
        Promise.resolve().then(() => hooks.authorise(slug)).catch((err) => log('card.hook-failed', { hook: 'authorise', error: err.name }));
        continue;
      }
      if (res.state === 'written') {
        Object.assign(r, { state: 'written', record: res.record, writtenBy: slug, writtenAt: iso(), lastError: null, ...(asApprover ? { approvedBy: slug } : {}) });
        done.written++;
        save();
        try { await hooks.written(r, slug); } catch (err) { log('card.hook-failed', { hook: 'written', error: err.name }); }
      } else if (res.state === 'unconfirmed') {
        Object.assign(r, { state: 'unconfirmed', record: res.record || null, writtenBy: slug, lastError: res.why });
        done.failed++;
      } else if (res.state === 'failed' || (r.attempts || 0) >= L.MAX_ATTEMPTS) {
        Object.assign(r, { state: 'failed', lastError: res.why });
        done.failed++;
      } else {
        Object.assign(r, { state: 'open', lastError: res.why });
        done.failed++;
      }
      save();
      log('row.write', { row: r.id, state: r.state, attempt: r.attempts });
      if (c) await paint(c);
    }
    save();
    if (c) await paint(c);
    return { status: done.login ? 'login' : 'done', ...done };
  }

  // [「改」] the small form card, to the person who pressed.
  async function openForm(c, r, slug) {
    for (const f of Object.values(S.forms)) if (f.row === r.id && f.state === 'open') { f.state = 'stale'; await paintForm(f); }
    const cols = (hooks.columns(r) || []).map((x) => x.name).filter((n) => !/^(Source Ref|Source Note)$/.test(n));
    const f = { id: newId('wform'), card: c.id, row: r.id, person: slug, cols, rowFp: rowFingerprint(r), state: 'open', seq: 1, cardId: null, messageId: null };
    S.forms[f.id] = f;
    save();
    try {
      const sent = await lark.sendCard(renderForm(f, r, { lang, columns: hooks.columns(r) || [], rowNo: c.rowIds.indexOf(r.id) + 1 }), { to: { chat_id: people()[slug].chat_id }, idempotencyKey: f.id });
      Object.assign(f, { cardId: sent.cardId, messageId: sent.messageId });
      save();
      log('form.sent', { form: f.id, row: r.id });
      return { status: 'form-sent' };
    } catch (err) {
      f.state = 'stale'; save();
      log('form.send-failed', { form: f.id, code: err.code });
      return { status: 'form-failed' };
    }
  }

  async function paintForm(f) {
    const r = S.rows[f.row];
    if (!r) return false;
    const c = S.cards[f.card];
    return paintCard({ lark, item: f, card: () => renderForm(f, r, { lang, columns: hooks.columns(r) || [], rowNo: c ? c.rowIds.indexOf(r.id) + 1 : 1 }), save, log, idField: 'form' });
  }

  async function pressForm(ev, slug, f, formValue) {
    if (!f) { log('card.press-unknown', { why: 'form' }); return { status: 'unknown-form' }; }
    if (f.person !== slug) { log('card.press-refused', { why: 'person', form: f.id }); return { status: 'wrong-operator' }; }
    if (ev.chat_id && ev.chat_id !== people()[slug].chat_id) { log('card.press-refused', { why: 'chat', form: f.id }); return { status: 'wrong-chat' }; }
    if (f.state !== 'open') { await paintForm(f); return { status: `form-${f.state}` }; }
    const r = S.rows[f.row];
    const c = S.cards[f.card];
    const card = c && c.state === LIVE_CARD ? c : Object.values(S.cards).find((x) => x.state === LIVE_CARD && x.rowIds.includes(f.row));
    if (!r || r.state !== 'open' || rowFingerprint(r) !== f.rowFp || !card) {
      f.state = 'stale'; save(); await paintForm(f);
      log('card.press-refused', { why: 'form-stale', form: f.id });
      return { status: 'form-stale' };
    }
    if (!formValue) return { status: 'no-values' };
    const fields = { ...r.fields };
    const changedCols = [];
    f.cols.forEach((name, i) => {
      let v = formValue[`c${i}`];
      if (v === undefined) return;
      if (Array.isArray(v)) v = v.join(', ');
      v = String(v).replace(/\s+[+-]\d{4}$/, '').trim();   // a date picker answers "2026-11-18 +0800"
      if (String(fields[name] ?? '') === v) return;
      changedCols.push(name);
      if (v === '') delete fields[name]; else fields[name] = v;
    });
    // The claim on the form: single use.
    f.state = 'saved'; save();
    if (changedCols.length) {
      r.fields = fields;
      const p = people()[slug];
      r.changed = { by: slug, name: p?.name || slug, fields: changedCols, at: iso() };
      // The person's own values are not "read from an image" or "not in the message"; the program's
      // own checks run again on the row as it now stands.
      // What was said about a field he changed no longer holds; the program's own checks (and the
      // duplicate check) run again on the whole row.
      r.unsure = [...r.unsure.filter((u) => u.rule !== 'check' && u.rule !== 'duplicate' && !(u.field && changedCols.includes(u.field))), ...hooks.recheckFields(r)];
      save();
    }
    log('form.saved', { form: f.id, row: r.id, changed: changedCols.length });
    await paintForm(f);
    await paint(card);
    return { status: 'saved', changed: changedCols.length };
  }

  // [money] a money row whose presser is not its approver: the press proposes.
  async function propose(c, r, slug, approver) {
    claim(r, () => {}, { claimedBy: slug });
    Object.assign(r, { state: 'proposed', proposedBy: slug, approver, attempts: Math.max(0, r.attempts - 1) });
    // The Backup approver gets the same card at twice the overdue hours; never the proposer, who
    // could then approve their own press.
    const backup = hooks.backupFor?.(r) || null;
    const a = { id: newId('wask'), row: r.id, card: c.id, watcher: r.watcher, channel: c.channel, proposer: slug, approver, state: 'open', sentAt: iso(), seq: 1, cardId: null, messageId: null,
      backup: backup && backup !== slug && backup !== approver ? backup : null, overdueHours: hooks.overdueFor?.(r) || 24, remindedAt: null, backupAt: null, copy: null };
    a.fp = rowFingerprint(r);
    S.asks[a.id] = a;
    save();
    await paint(c);
    try {
      const sent = await lark.sendCard(renderAsk(a, r, { lang, people: people() }), { to: { chat_id: people()[approver].chat_id }, idempotencyKey: a.id });
      Object.assign(a, { cardId: sent.cardId, messageId: sent.messageId });
      save();
      log('ask.sent', { ask: a.id, row: r.id });
      return { status: 'proposed' };
    } catch (err) {
      Object.assign(r, { state: 'open', lastError: 'the approval card could not be sent' });
      a.state = 'failed'; save(); await paint(c);
      log('ask.send-failed', { ask: a.id, code: err.code });
      return { status: 'ask-failed' };
    }
  }

  // Both copies of an approval card: the approver's, and the Backup approver's once sent.
  async function paintAsk(a) {
    const card = () => renderAsk(a, S.rows[a.row], { lang, people: people() });
    let ok = await paintCard({ lark, item: a, card, save, log, idField: 'ask' });
    if (a.copy) ok = (await paintCard({ lark, item: a.copy, card, save, log, idField: 'ask' })) && ok;
    return ok;
  }

  async function pressAsk(ev, slug, v) {
    const a = typeof v.a === 'string' ? S.asks[v.a] : null;
    if (!a) { log('card.press-unknown', { why: 'ask' }); return { status: 'unknown' }; }
    // The approver's card, or the Backup approver's copy once it was sent: the first press wins.
    const mine = slug === a.approver ? a : (a.copy && slug === a.backup ? a.copy : null);
    if (!mine) { log('card.press-refused', { why: 'person', ask: a.id }); return { status: 'wrong-operator' }; }
    if (ev.chat_id && ev.chat_id !== people()[slug].chat_id) { log('card.press-refused', { why: 'chat', ask: a.id }); return { status: 'wrong-chat' }; }
    if (!ev.message_id || ev.message_id !== mine.messageId) { log('card.press-refused', { why: 'message', ask: a.id }); return { status: 'wrong-message' }; }
    const r = S.rows[a.row];
    if (a.state !== 'open' || !r || r.state !== 'proposed') { await paintAsk(a); return { status: `ask-${a.state}` }; }
    if (v.fp !== a.fp) { log('card.press-refused', { why: 'fingerprint', ask: a.id }); return { status: 'fingerprint-mismatch' }; }
    const c = S.cards[a.card];
    if (v.k === 'decline') {
      a.state = 'declined'; r.state = 'declined'; r.declinedBy = slug; save();
      try { await hooks.returned(r, slug); } catch {}
      await paintAsk(a); if (c) await paint(c);
      log('ask.declined', { ask: a.id });
      return { status: 'declined' };
    }
    a.state = 'approved'; r.state = 'open'; save();
    const res = await writeRows(c && c.state === LIVE_CARD ? c : null, [r], slug, { asApprover: true });
    if (r.state === 'open') { r.state = 'proposed'; a.state = 'open'; a.fp = rowFingerprint(r); save(); }
    await paintAsk(a);
    if (c) await paint(c);
    return { status: res.status === 'done' && r.state === 'written' ? 'written' : res.status };
  }

  // [unpressed] remind at Overdue hours, the Backup confirmer at twice, expire at 7 days.
  // Never a write.
  async function sweep(watchers) {
    const t0 = now();
    for (const c of Object.values(S.cards)) {
      if (c.state !== LIVE_CARD) continue;
      const w = watchers.find((x) => x.name === c.watcher);
      if (!w) continue;
      const open = c.rowIds.map((id) => S.rows[id]).filter((r) => r && r.state === 'open');
      if (!open.length) continue;
      const age = t0 - Date.parse(c.sentAt);
      const due = (w.overdue_hours || 24) * 3600_000;
      if (age >= L.EXPIRE_MS) {
        for (const r of open) { r.state = 'expired'; r.expiredAt = iso(); }
        c.state = 'expired'; c.expiredCount = open.length;
        save();
        await paint(c);
        try { await hooks.expired(open, c); } catch (err) { log('card.hook-failed', { hook: 'expired', error: err.name }); }
        log('card.expired', { card: c.id, rows: open.length });
        continue;
      }
      if (age >= 2 * due && !c.backupAt && w.backup && w.backup !== c.person) {
        c.backupAt = iso(); save();
        await deliver(c, w.backup);
        try { await hooks.remind(c, w.backup, 'backup'); } catch {}
        log('card.backup', { card: c.id });
      }
      if (age >= due && !c.remindedAt) {
        c.remindedAt = iso(); save();
        try { await hooks.remind(c, c.person, 'overdue'); } catch {}
        log('card.reminded', { card: c.id });
      }
    }
    await sweepAsks();
  }

  // [unapproved] a proposed money row: its approver reminded at the overdue hours, the same card to
  // the Backup approver at twice that, expired at 7 days with the proposer told. Never approved by itself.
  async function sweepAsks() {
    const t0 = now();
    for (const a of Object.values(S.asks)) {
      const r = S.rows[a.row];
      if (a.state !== 'open' || !a.messageId || !r || r.state !== 'proposed') continue;
      const age = t0 - Date.parse(a.sentAt);
      const due = (a.overdueHours || 24) * 3600_000;
      const tag = { id: a.id, watcher: a.watcher || r.watcher, channel: a.channel, person: a.approver, hours: a.overdueHours || 24 };
      if (age >= L.EXPIRE_MS) {
        a.state = 'expired'; Object.assign(r, { state: 'expired', expiredAt: iso() });
        save();
        await paintAsk(a);
        const c = S.cards[a.card];
        if (c) await paint(c);
        try { await hooks.askExpired?.(r, a); } catch (err) { log('card.hook-failed', { hook: 'askExpired', error: err.name }); }
        log('ask.expired', { ask: a.id });
        continue;
      }
      if (age >= due && !a.remindedAt) {
        a.remindedAt = iso(); save();
        try { await hooks.remind(tag, a.approver, 'ask-overdue'); } catch {}
        log('ask.reminded', { ask: a.id });
      }
      if (age >= 2 * due && !a.backupAt && a.backup && people()[a.backup]?.chat_id) {
        a.backupAt = iso(); a.copy = { id: `${a.id}:b`, cardId: null, messageId: null, seq: 1 }; save();
        try {
          const sent = await lark.sendCard(renderAsk(a, r, { lang, people: people() }), { to: { chat_id: people()[a.backup].chat_id }, idempotencyKey: `${a.id}:b` });
          Object.assign(a.copy, { cardId: sent.cardId, messageId: sent.messageId }); save();
          try { await hooks.remind(tag, a.backup, 'ask-backup'); } catch {}
          log('ask.backup', { ask: a.id });
        } catch (err) { a.copy = null; a.backupAt = null; save(); log('ask.backup-failed', { ask: a.id, code: err.code }); }
      }
    }
  }

  // A row whose message changed before it was pressed: off the card, to be drafted again.
  async function markStale(rowId) {
    const r = S.rows[rowId];
    if (!r || r.state !== 'open') return false;
    r.state = 'stale'; save();
    const c = r.card ? S.cards[r.card] : null;
    if (c && c.state === LIVE_CARD) await paint(c);
    return true;
  }

  // Stop: every live card turns grey, nothing on it is written.
  async function stopAll() {
    for (const c of Object.values(S.cards)) if (c.state === LIVE_CARD) { c.state = 'stopped'; save(); await paint(c); }
  }

  return {
    state: S, save, addRows, pending, batch, handlePress, sweep, addNote, markStale, stopAll,
    liveCardOf, rowsOf, paint,
    // A row left claimed: the daemon died while writing it. Back to open, and the Source Ref check
    // before the next write finds it if it landed, so a press never writes it twice.
    recover() {
      const touched = recoverClaimed(Object.values(S.rows), lang === 'en' ? 'the Watcher stopped while writing this row; the next press looks in the table first' : 'Watcher 写到一半停过; 再按会先查表里有没有', save);
      for (const r of touched) r.state = 'open';
      if (touched.length) save();
      return touched;
    },
    settled: inflight.settled,
  };
}
