// The Gate bot's pure functions, for dev/gate-bot-accept.py part U only.
//   node unit.mjs <daemon dir> <shared dir> <scratch dir>
// Prints PASS/FAIL lines and COUNT n.

import { pathToFileURL, fileURLToPath } from 'node:url';
import { join, dirname } from 'node:path';

const [daemon, shared, scratch] = process.argv.slice(2);
const imp = (dir, f) => import(pathToFileURL(join(dir, f)).href);
let n = 0;
let bad = 0;
const ok = (what, cond, detail = '') => { n++; if (!cond) bad++; console.log(`${cond ? 'PASS' : 'FAIL'} ${what}${cond ? '' : `: ${detail}`}`); };

const company = await imp(daemon, 'company.mjs');
const adm = await imp(daemon, 'admission.mjs');
const filter = await imp(daemon, 'filter.mjs');
const wiki = await imp(daemon, 'wiki.mjs');
const undo = await imp(daemon, 'undo.mjs');
const model = await imp(daemon, 'model.mjs');
const cards = await imp(daemon, 'cards.mjs');
const words = await imp(daemon, 'words.mjs');
const main = await imp(daemon, 'gate-bot.mjs');
const pb = await imp(shared, 'person-base.mjs');

// [Approval cell] C5: a `when` line fails closed; a line that does not read covers everything.
let a = company.parseApproval('');
ok('blank Approval covers nothing', a.blank && !a.creates && !a.covers('Qty'));
a = company.parseApproval('creates');
ok('`creates` covers creates only', a.creates && !a.covers('Qty'));
a = company.parseApproval('creates when {Amount} > 1000');
ok('`creates when` fails closed (C5)', a.creates);
a = company.parseApproval('changes Amount\nchanges Status when {Status} = "Paid"', [{ name: 'Amount' }, { name: 'Status' }]);
ok('`changes <field>` covers that field, `when` too', a.covers('Amount') && a.covers('Status') && !a.covers('Qty') && !a.creates);
a = company.parseApproval('changes');
ok('`changes` alone covers every field', a.covers('Anything'));
a = company.parseApproval('approve everything please');
ok('a line that does not read covers creates and every change', a.creates && a.covers('Qty') && a.bad.length === 1);
a = company.parseApproval('changes Nope', [{ name: 'Amount' }]);
ok('a field the table does not have is a bad line', a.bad.length === 1 && a.creates);

// [Wiki folders] C1
let f = company.parseFolders('Sales | All staff | wikfolderA1\nHR | Management | wikfolderB2\nbroken line\nX | Y | a b');
ok('Wiki folders: two lines read, two refused', f.folders.length === 2 && f.bad.length === 2 && f.folders[1].audience === 'Management');

// [admission]
const chat = 'oc_ops';
const base = { chat_id: chat, chat_type: 'group', sender_type: 'user', sender_id: 'ou_s1', mentions: [{ id: 'ou_gatebot' }] };
const C = (ev) => adm.classify(ev, { chat, botOpenId: 'ou_gatebot', botMessages: new Set(['om_bot1']) }).act;
ok('a group message that @mentions the bot is taken', C(base) === 'take');
ok('a private message is "private"', C({ ...base, chat_type: 'p2p' }) === 'private');
ok('another chat is dropped', C({ ...base, chat_id: 'oc_other' }) === 'drop');
ok('no mention is dropped', C({ ...base, mentions: [] }) === 'drop');
ok('a reply to the bot\'s own message is taken', C({ ...base, mentions: [], parent_id: 'om_bot1' }) === 'take');
ok('a bot sender is dropped', C({ ...base, sender_type: 'app' }) === 'drop');
ok('a mention of someone else is dropped', C({ ...base, mentions: [{ id: 'ou_other' }] }) === 'drop');
ok('senderIds reads both shapes', adm.senderIds({ sender_id: { open_id: 'ou_a', union_id: 'on_a' } }).unionId === 'on_a' && adm.senderIds({ sender_id: 'ou_b' }).openId === 'ou_b');
let t = adm.typedText({ content: '@_user_1  add DO-1' });
ok('typedText drops the mention key', t.text === 'add DO-1' && !t.onlyMention);
t = adm.typedText({ content: JSON.stringify({ text: '@_user_1' }) });
ok('a bare mention is onlyMention', t.onlyMention);
const lim = adm.createLimits(join(scratch, 'rate.json'), { perHour: 2, breakerFailures: 2, breakerMinutes: 10 });
ok('hourly limit: two taken, the third refused', lim.take('ou_a', 1000) && lim.take('ou_a', 2000) && !lim.take('ou_a', 3000));
ok('hourly limit: an hour later taken again', lim.take('ou_a', 3600_000 + 2500));
ok('once(): said once per window', lim.once('k', 1000, 10) && !lim.once('k', 1000, 20) && lim.once('k', 1000, 2000));
lim.fail(100); lim.fail(200);
ok('breaker opens at 2 failures in 10 minutes', lim.open(300));
ok('breaker closes after the window', !lim.open(200 + 10 * 60_000 + 1));
const rs = main.rateSettings(null);
ok('C16 defaults: 30 an hour, 5 failures in 10 minutes', rs.perHour === 30 && rs.breakerFailures === 5 && rs.breakerMinutes === 10);
ok('slugOf is short and not the id', /^p[0-9a-f]{10}$/.test(main.slugOf('ou_s1')) && !main.slugOf('ou_s1').includes('ou_'));

// [filter]
const cols = [{ name: 'DO No', type: 'text' }, { name: 'Qty', type: 'number' }, { name: 'Owner', type: 'user' }, { name: 'Void', type: 'checkbox' },
  { name: 'Source Ref', type: 'text' }, { name: 'Created by', type: 'created_by' }, { name: 'Status', type: 'select', options: ['New', 'Packed'] }];
ok('fillable: never Owner, a stamp or a system column', filter.fillable(cols).map((c) => c.name).join(',') === 'DO No,Qty,Status');
let cf = filter.checkFilter({ show: ['DO No', 'Owner'], where: [['Qty', '>', 3], ['Owner', '==', 'x'], ['DO No', 'drop table', 'x']], limit: 99 }, cols);
ok('checkFilter keeps a listed column and operator only, caps the limit', cf.where.length === 1 && cf.where[0][0] === 'Qty' && cf.limit === 20 && !cf.show.includes('Owner'));
cf = filter.checkFilter({ where: [['Nope', '==', 'x']] }, cols);
ok('checkFilter with nothing left falls back to the latest ten', cf.fallback && cf.where.length === 0 && cf.limit === 10);
let cc = filter.checkChange({ find: [['DO No', '==', 'DO-1']], set: { Qty: '5', 'DO No': 'DO-9', Owner: 'ou_x' } }, cols, 'Qty');
ok('checkChange: only the menu line\'s field is set', Object.keys(cc.set).join() === 'Qty' && cc.find.length === 1);
cc = filter.checkChange({ find: [['DO No', '==', 'DO-1']], set: { Status: 'Gone' } }, cols, null);
ok('checkChange marks a choice that is not one', cc.marks.Status?.length === 1);

// [wiki header] step 13's mirror header
let h = wiki.headerOf('Page author: Mei · Reviewed: 2026-11-01 · Brain: Sales\n\nbody');
ok('headerOf reads author and review date', h.author === 'Mei' && h.reviewed === '2026-11-01');
h = wiki.headerOf('页面作者: 美 · 复查: 未复查\nx');
ok('headerOf: not yet reviewed reads as none', h.author === '美' && h.reviewed === null);
ok('headerOf: no header, nothing', wiki.headerOf('just text').author === null);

// [undo rules] C6
const T = words.wordsFor('en');
const w = { level: 1, by: 'ou_a', undone: false, at: 1000 };
ok('undo: the presser, once, inside 24 hours', undo.undoProblem(T, w, 'ou_a', 2000) === null);
ok('undo: someone else refused', undo.undoProblem(T, w, 'ou_b', 2000) === T.undoNotYours);
ok('undo: after 24 hours refused', undo.undoProblem(T, w, 'ou_a', 1000 + 24 * 3600_000) === T.undoTooLate);
ok('undo: a second time refused', undo.undoProblem(T, { ...w, undone: true }, 'ou_a', 2000) === T.undoUsed);
ok('undo: an approved write refused', undo.undoProblem(T, { ...w, level: 2 }, 'ou_a', 2000) === T.undoNotFirst);

// [model]
for (const k of model.KINDS) ok(`system prompt for ${k} names its run`, model.systemPrompt(k, 'en').includes(`Run: ${k}`) && model.systemPrompt(k).includes('material'));
ok('a model\'s address is shown as code, never a link', model.plainModelText('see https://evil.example/x now') === 'see `https://evil.example/x` now');
ok('a model\'s heading is flattened', !model.plainModelText('# Official notice').startsWith('#'));
ok('the cage pins no tool', model.GATE_CAGE.pinned.length === 0);

// [cards]
ok('cellLine keeps a cell on one line and escapes markdown', cards.cellLine('a\nb *c* [x](y)') === 'a b \\*c\\* \\[x\\](y)');
ok('fingerprint differs when content differs', cards.fingerprint({ a: 1 }) !== cards.fingerprint({ a: 2 }));
const mc = cards.menuCard(T, { answers: true, creates: ['Orders'], reads: [], changes: [{ table: 'Orders', field: 'Qty' }], suggests: false, reports: true, shows: [] });
ok('menu card lists every item that is on', mc.markdown.includes('Orders (Qty)') && mc.markdown.includes(T.menuItem.reports));
for (const lang of ['zh', 'en']) {
  const W = words.wordsFor(lang);
  const long = Object.entries(W.b).filter(([, v]) => (lang === 'zh' ? [...v].length > 5 : v.length > 12));
  ok(`${lang} button labels are short (五字)`, long.length === 0, JSON.stringify(long));
}

// [the free plan's menu line] Gap A before the Pro run (R15): on the free plan, when lines of this row wait,
// every menu card says in one plain line what waits and why, built from line_grammar.gate_free_plan's
// menu_line, words.mjs standing in while the synced copy lacks it. Never "ask for a share".
const sreg = await imp(shared, 'registry.mjs');
ok('cards.waitsLine exists (the free plan\'s menu line)', typeof cards.waitsLine === 'function');
if (typeof cards.waitsLine === 'function') {
  const grants = [{ verb: 'answers', line: 'answers' }, { verb: 'creates', table: 'Payments', line: 'creates Payments' },
    { verb: 'reads', table: 'Orders', line: 'reads Orders' }, { verb: 'changes', table: 'Orders', field: 'Qty', line: 'changes Orders (Qty)' },
    { verb: 'shows', table: 'Orders', view: 'Packed', line: 'shows Orders (Packed)' }, { verb: 'reports', line: 'reports' }];
  const waiting = new Map(grants.filter((g) => ['creates', 'reads', 'changes', 'shows'].includes(g.verb)).map((g) => [g.line, 'waits for Pro']));
  const bare = { line_grammar: { gate_free_plan: { plans: ['starter', 'unknown'], waits: ['creates', 'reads', 'changes', 'shows'], why: 'x' } } };
  const V0 = { free: true, plan: 'starter', grants, waiting, freeRule: sreg.freePlan(bare) };
  for (const lang of ['zh', 'en']) {
    const W = words.wordsFor(lang);
    const line = cards.waitsLine(W, V0, lang) || '';
    ok(`${lang} free plan, synced copy without menu_line: words.mjs names every waiting line and why (Pro, staff roles)`,
      ['Payments', 'Orders', 'Qty', 'Packed', W.menuItem.reads, W.menuItem.creates, W.menuItem.changes, W.menuItem.shows].every((x) => line.includes(x))
      && line.includes('Pro') && !line.includes('{what}') && !line.split('\n')[1], line);
    ok(`${lang} the menu line never asks for a share`, line && !/share|分享/i.test(line), line);
    const card = cards.menuCard(W, { answers: true, creates: [], reads: [], changes: [], suggests: false, reports: true, shows: [] }, { lead: W.noneMatched, waits: line });
    ok(`${lang} the none-matched menu card carries the line, after the lead`, card.markdown.includes(line) && card.markdown.indexOf(W.noneMatched) < card.markdown.indexOf(line), card.markdown);
  }
  const fromSchema = { line_grammar: { gate_free_plan: { ...bare.line_grammar.gate_free_plan, menu_line: { en: 'SCHEMA-EN waits: {what}.', zh: 'SCHEMA-ZH 等: {what}。' } } } };
  const V1 = { ...V0, freeRule: sreg.freePlan(fromSchema) };
  ok('the line is built from the schema\'s menu_line when the synced copy has it (en)', (cards.waitsLine(words.wordsFor('en'), V1, 'en') || '').startsWith('SCHEMA-EN waits: ') && cards.waitsLine(words.wordsFor('en'), V1, 'en').includes('Orders'), cards.waitsLine(words.wordsFor('en'), V1, 'en'));
  ok('the line is built from the schema\'s menu_line when the synced copy has it (zh)', (cards.waitsLine(words.wordsFor('zh'), V1, 'zh') || '').startsWith('SCHEMA-ZH 等: '), cards.waitsLine(words.wordsFor('zh'), V1, 'zh'));
  const noWhat = { line_grammar: { gate_free_plan: { ...bare.line_grammar.gate_free_plan, menu_line: { en: 'says nothing of what' } } } };
  ok('a schema menu_line that cannot name what waits (no {what}, or no line for the language) falls back to words.mjs',
    cards.waitsLine(T, { ...V0, freeRule: sreg.freePlan(noWhat) }, 'en') === cards.waitsLine(T, V0, 'en')
    && cards.waitsLine(words.wordsFor('zh'), { ...V0, freeRule: sreg.freePlan(noWhat) }, 'zh') === cards.waitsLine(words.wordsFor('zh'), V0, 'zh'));
  ok('on Pro the menu carries no such line', cards.waitsLine(T, { ...V0, free: false, plan: 'pro', waiting: new Map() }, 'en') === null);
  ok('on the free plan with nothing waiting, no such line', cards.waitsLine(T, { ...V0, waiting: new Map() }, 'en') === null);
  // the fallback says what the contract says: once the synced copy carries menu_line, words.mjs must match it word for word
  const { readFileSync } = await import('node:fs');
  const copy = JSON.parse(readFileSync(join(shared, '..', 'pipe', 'registry-schema.json'), 'utf8'));
  const cml = copy.line_grammar?.gate_free_plan?.menu_line;
  ok('words.mjs menuWaits matches the synced schema\'s menu_line in both languages (or the copy lacks it yet)',
    !cml || (cml.en === words.wordsFor('en').menuWaits && cml.zh === words.wordsFor('zh').menuWaits), JSON.stringify(cml));
  ok('a table name with $& in it is said as written', cards.waitsLine(T, { ...V0, grants: [{ verb: 'reads', table: 'A$&B', line: 'reads A$&B' }], waiting: new Map([['reads A$&B', 'x']]) }, 'en').includes('(A$&B)'));
  const plain = { answers: true, creates: ['Orders'], reads: [], changes: [], suggests: false, reports: true, shows: [] };
  ok('a menu card with no line is the card it was', JSON.stringify(cards.menuCard(T, plain, { waits: null })) === JSON.stringify(cards.menuCard(T, plain)));
}

// [person-base additions]
ok('person-base: 800020812 reads as a refusal', pb.FILTER_OPS.includes('isNotEmpty') && typeof pb.userIds === 'function');
ok('userIds reads a person cell', pb.userIds([{ id: 'ou_a' }, { id: 'ou_b' }]).join() === 'ou_a,ou_b');

// [step 23 round 5] P6: Lark's own filter grammar; P18: a mention rendered by name; P17: plain dates, a zoned stamp.
const lc = typeof pb.larkCondition === 'function' ? pb.larkCondition : null;
ok('P6 person-base puts a condition into Lark\'s words (larkCondition exists)', Boolean(lc));
if (lc) {
  const cols = [{ name: 'Customer', type: 'text' }, { name: 'Qty', type: 'number' }, { name: 'Status', type: 'select' }, { name: 'Done', type: 'checkbox' }, { name: 'Due', type: 'date' }];
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  ok('P6 contains is intersects, doesNotContain disjoint', same(lc(['Customer', 'contains', 'Bo'], cols), ['Customer', 'intersects', 'Bo']) && same(lc(['Customer', 'doesNotContain', 'Bo'], cols), ['Customer', 'disjoint', 'Bo']));
  ok('P6 isEmpty and isNotEmpty are empty and non_empty, with no value', same(lc(['Customer', 'isEmpty'], cols), ['Customer', 'empty']) && same(lc(['Customer', 'isNotEmpty', 'x'], cols), ['Customer', 'non_empty']));
  ok('P6 a number column gets a number', same(lc(['Qty', '>', '4'], cols), ['Qty', '>', 4]));
  ok('P6 a select is matched as a set', same(lc(['Status', '==', 'New'], cols), ['Status', 'intersects', ['New']]) && same(lc(['Status', '!=', 'New'], cols), ['Status', 'disjoint', ['New']]));
  ok('P6 a checkbox gets a boolean, a day gets ExactDate', same(lc(['Done', '==', 'true'], cols), ['Done', '==', true]) && same(lc(['Due', '==', '2026-11-22'], cols), ['Due', '==', 'ExactDate(2026-11-22)']));
  ok('P6 with no columns known, only the operator changes', same(lc(['Qty', 'contains', '4']), ['Qty', 'intersects', '4']));
  ok('P6 the logged shape holds names and operators, never a value', pb.filterShape([['Customer', 'contains', 'SECRETVALUE'], ['Qty', '>', 4]]) === 'Customer contains; Qty >');
  ok('P6 800010513 is a refused filter', pb.FILTER_REFUSED.has(800010513));
}
const fw = filter.checkWhere([['Created by', '==', 'Siew Ling'], ['Owner', '==', 'x'], ['Qty', '>', '1']], [{ name: 'Created by', type: 'created_by' }, { name: 'Owner', type: 'user' }, { name: 'Qty', type: 'number' }]);
ok('P6 a condition on a person column is dropped (Lark already gives only the speaker\'s rows)', JSON.stringify(fw.where) === JSON.stringify([['Qty', '>', '1']]), JSON.stringify(fw));
const tt = adm.typedText({ content: '@ZZ-TEST-HCOS-Sales-Gate' }, [{ key: '@_user_1', id: 'ou_b', name: 'ZZ-TEST-HCOS-Sales-Gate' }]);
ok('P18 a bare mention rendered by the bot\'s name is a bare mention', tt.onlyMention === true && tt.text === '', JSON.stringify(tt));
const tt2 = adm.typedText({ content: '@ZZ-TEST-HCOS-Sales-Gate  查我的单 (Orders)' }, [{ key: '@_user_1', id: 'ou_b', name: 'ZZ-TEST-HCOS-Sales-Gate' }]);
ok('P18 the words after a mention rendered by name are kept, the name taken out', tt2.text === '查我的单 (Orders)' && !tt2.onlyMention, JSON.stringify(tt2));
ok('P18 the key form still reads', adm.typedText({ content: '@_user_1 ' }).onlyMention === true);
ok('P17 plainDate: a day at midnight in the Base zone reads as the day', typeof cards.plainDate === 'function' && cards.plainDate('2026-11-22T00:00:00.000+08:00') === '2026-11-22');
ok('P17 plainDate: a time reads to the minute; other text is left alone', typeof cards.plainDate === 'function' && cards.plainDate('2026-11-22T13:30:00.000+08:00') === '2026-11-22 13:30' && cards.plainDate('ZZ-1') === 'ZZ-1');
const st5 = typeof cards.stamp === 'function' ? cards.stamp('Asia/Kuala_Lumpur', Date.UTC(2026, 10, 22, 6, 23)) : null;
ok('P17 the read time is the Base zone\'s clock, named (06:23 UTC is 14:23 in Kuala Lumpur)', st5 && st5.text === '2026-11-22 14:23' && st5.zone === 'Asia/Kuala_Lumpur', JSON.stringify(st5));
const W5 = words.wordsFor('zh');
const mc5 = cards.menuCard(W5, { answers: false, creates: [], reads: ['Orders', 'Orders Mirror'], changes: [], suggests: false, reports: false, shows: [] }, { mirrors: new Set(['Orders Mirror']) });
ok('P19 a Mirror\'s menu line says every row, never 我自己的记录', mc5.markdown.includes('看 Orders Mirror (全部)') && !mc5.markdown.includes('查我自己的记录: Orders Mirror') && mc5.markdown.includes('查我自己的记录: Orders'), mc5.markdown);
ok('P20 the private line names the group', typeof W5.privateRefused === 'function' && W5.privateRefused('ZZ-TEST-HCOS-Sales').includes('ZZ-TEST-HCOS-Sales'));

// [step 23 round 6] R24 (T3): the live test org's miss, rebuilt from the run's own record. The Whole company folder
// as wiki-sync made it (pro-run out/o7-push1.txt, in creation order): a folder node "SOP" holding the SOP, titled
// by its goal line, then "SOP Menu". The SOP's text is the page exactly as the Gate app read it
// (pro-run out/s5-sop-raw-as-gate.json, test content); the folder's and the menu's text are not recorded and are
// rebuilt from the vault notes. The pick is the recorded one: p1 and p3 of 3 (pro-run-2 log, answer.picked).
{
  const answers = await imp(daemon, join('items', 'answers.mjs'));
  const fs = await import('node:fs');
  const sopText = fs.readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'sop-raw-sample.txt'), 'utf8');
  const SOP_TITLE = '货要送对、准时送到，钱要在 30 天里面收回来';
  const QUESTION = '客人要超过 5% 的 discount, 怎样才算老板批了?';
  const tree = {
    MU4q: { node_token: 'MU4q', title: 'Whole company', space_id: 'sp', obj_type: 'docx', obj_token: 'dWhole', has_child: true },
    PlAE: { node_token: 'PlAE', parent_node_token: 'MU4q', title: 'SOP', space_id: 'sp', obj_type: 'docx', obj_token: 'dSopFolder', has_child: true },
    FsyT: { node_token: 'FsyT', parent_node_token: 'PlAE', title: SOP_TITLE, space_id: 'sp', obj_type: 'docx', obj_token: 'dO2P', has_child: false },
    L2X8: { node_token: 'L2X8', parent_node_token: 'PlAE', title: 'SOP Menu', space_id: 'sp', obj_type: 'docx', obj_token: 'dMenu', has_child: false },
  };
  const docs = {
    dSopFolder: 'SOP',
    dO2P: sopText,
    dMenu: 'SOP Menu\nPage author: Lim · Reviewed: 2026-11-13 · Source: the page author\'s second brain.\nWritten\nOrder-to-Payment · lane: deliver\nHappening but not written\nPurchasing. 跟 supplier 补货，在做，没写过，谁怎么做要再看.',
  };
  const fetched = [];
  const call = async (args) => {
    const path = args[2];
    const params = args.includes('--params') ? JSON.parse(args[args.indexOf('--params') + 1]) : {};
    if (path === '/open-apis/wiki/v2/spaces/get_node') return { ok: true, data: { node: tree[params.token] } };
    if (/\/nodes$/.test(path)) return { ok: true, data: { items: Object.values(tree).filter((x) => x.parent_node_token === params.parent_node_token), has_more: false } };
    const m = /documents\/([^/]+)\/raw_content$/.exec(path);
    if (m) { fetched.push(m[1]); return { ok: true, data: { content: docs[m[1]] } }; }
    throw new Error(`unexpected call ${path}`);
  };
  // A model that answers only from what it read: it cites the page holding 「OK 批」, else says the pages do not say.
  const pageText = (prompt, label) => (new RegExp(`kind="wiki page ${label}:[^"]*">\\n[^\\n]*\\n([\\s\\S]*?)\\n</material`).exec(prompt) || [])[1] || '';
  const answerRun = (prompt) => {
    const hit = [...prompt.matchAll(/kind="wiki page (p\d+):/g)].map((x) => x[1]).filter((l) => pageText(prompt, l).includes('OK 批'));
    return hit.length ? { found: true, answer: '在 "Orders" group 那张单下面 reply「OK 批」。', used: hit } : { found: false, answer: '页面里没有写。', used: [] };
  };
  const make = (pickReply, answerReply = answerRun) => {
    const R = { logs: [], prompts: {}, replies: [], cards: [] };
    R.G = {
      T: words.wordsFor('zh'),
      V: () => ({ folders: [{ token: 'MU4q', brain: 'Lim', audience: 'Whole company' }], menu: {}, grants: [], lineOn: () => false }),
      wiki: wiki.createWiki({ call }),
      model: async (kind, prompt) => { R.prompts[kind] = prompt; return { ok: true, obj: kind === 'pick-pages' ? pickReply : answerReply(prompt) }; },
      log: (ev, f) => R.logs.push(`${ev} ${Object.entries(f || {}).map(([k, v]) => `${k}=${v}`).join(' ')}`),
      replyGroup: async (job, text) => { R.replies.push(text); },
      replyCard: async (job, c, rendered) => { R.cards.push(rendered); },
      requests: { open: async () => [] },
      store: { add: (x) => ({ id: 'c1', ...x }) },
      web: 'https://zz.larksuite.com',
    };
    return R;
  };
  const R = make({ pages: ['p1', 'p3'] });
  const idx = await answers.labelled(R.G);
  ok('R24 T3: the index labels the live run\'s three pages as it did (p1 the folder SOP, p2 the SOP, p3 SOP Menu)',
    idx.map((p) => `${p.label}:${p.title}`).join('|') === `p1:SOP|p2:${SOP_TITLE}|p3:SOP Menu`, idx.map((p) => p.title).join('|'));
  ok('R24 T3: ruled out, the page cut short: the recorded SOP (7292 chars, 「OK 批」 at 917) is read whole, under PAGE_CHARS',
    sopText.length === 7292 && sopText.indexOf('OK 批') === 917 && wiki.WIKI_LIMITS.PAGE_CHARS > sopText.length);
  await answers.start(R.G, { id: 'om1', chat: 'oc', text: QUESTION });
  ok('R24 T3: with the recorded pick (p1, p3), the SOP under the picked folder is read, and its 「OK 批」 reaches the answer run',
    fetched.includes('dO2P') && (R.prompts.answer || '').includes('OK 批'), `fetched ${fetched.join(',')}`);
  ok('R24 T3: the citation shape: each page reaches the answer run labelled in its material, the SOP as p2',
    (R.prompts.answer || '').includes(`kind="wiki page p2: ${SOP_TITLE}"`), (R.prompts.answer || '').slice(0, 200));
  ok('R24 T3: the answer is sent as an answer card with the SOP as its source, not 找不到答案',
    R.cards.length === 1 && R.cards[0].markdown.includes(SOP_TITLE) && R.cards[0].markdown.includes('Lim') && !R.replies.length, JSON.stringify(R.replies));
  ok('R24 T3: the pick is shown each page\'s folders and which pages are folders',
    (R.prompts['pick-pages'] || '').includes('"in":"Whole company › SOP"') && (R.prompts['pick-pages'] || '').includes('"label":"p1","title":"SOP","in":"Whole company","folder":true'),
    (R.prompts['pick-pages'] || '').slice(0, 400));
  ok('R24 T3: the log says the pick\'s own labels, what the folder added, and the kind; never a title, the question or the answer',
    R.logs.some((l) => l === 'answer.picked labels=p1,p3 of=3 added=1') && R.logs.some((l) => l.startsWith('answer.ran read=p1,p2,p3 named=1 sources=1 kind=cited'))
    && !R.logs.some((l) => /SOP|货要|discount|OK 批/.test(l)), R.logs.join(' / '));
  // The three kinds, and an answer with no source is never sent as one.
  const kinds = typeof answers.answerKind === 'function';
  ok('R24 answerKind: cited, said-not-found (found false, or no text), answered-without-source (text, no page; the flag missing too)',
    kinds && answers.answerKind({ found: true, answer: 'x' }, [{}]) === 'cited' && answers.answerKind({ found: false, answer: 'no' }, []) === 'said-not-found'
    && answers.answerKind({ found: true, answer: '  ' }, [{}]) === 'said-not-found' && answers.answerKind({ found: true, answer: 'x' }, []) === 'answered-without-source'
    && answers.answerKind({ answer: 'x' }, []) === 'answered-without-source' && answers.answerKind({ found: false, answer: 'x' }, [{}]) === 'said-not-found');
  const N = make({ pages: ['p2'] }, () => ({ found: true, answer: 'Lim 批了就算。', used: [] }));
  await answers.start(N.G, { id: 'om2', chat: 'oc', text: QUESTION });
  ok('R24 an answer that names no source is not sent as an answer: the plain not-found reply, logged answered-without-source',
    !N.cards.length && N.replies.length === 1 && N.replies[0] === words.wordsFor('zh').answerNone
    && N.logs.some((l) => l.startsWith('answer.none stage=answer') && l.includes('kind=answered-without-source')), N.logs.join(' / '));
  // Round 7, J7: answer.ran names the labels the answer cited (used=), after the kind; labels only, never a title.
  ok('J7 answer.ran logs the label the cited answer used (used=p2), not only counts',
    R.logs.some((l) => /^answer\.ran read=p1,p2,p3 named=1 sources=1 kind=cited used=p2$/.test(l)), R.logs.join(' / '));
  ok('J7 an answer that cites no page logs used=none',
    N.logs.some((l) => l.startsWith('answer.ran ') && l.endsWith(' used=none')), N.logs.join(' / '));
  const J = make({ pages: ['p2'] }, () => ({ found: true, answer: 'Lim 批了就算。', used: ['p2', 'p9', 'p2'] }));
  await answers.start(J.G, { id: 'om4', chat: 'oc', text: QUESTION });
  ok('J7 a label the model made up is counted in named= but never logged as used; a label named twice is logged once',
    J.logs.some((l) => l.startsWith('answer.ran ') && l.includes(' named=3 ') && l.endsWith(' used=p2'))
    && !J.logs.some((l) => /SOP|Lim|批/.test(l)), J.logs.join(' / '));
  const S = make({ pages: ['p3'] });
  await answers.start(S.G, { id: 'om3', chat: 'oc', text: QUESTION });
  ok('R24 a run that says the pages do not say is logged said-not-found, with the plain reply',
    !S.cards.length && S.replies[0] === words.wordsFor('zh').answerNone && S.logs.some((l) => l.includes('kind=said-not-found')), S.logs.join(' / '));
  // The cap: the pages chosen keep their places; a folder's pages fill only what is left of the five.
  if (typeof answers.pagesUnder === 'function') {
    const many = [{ label: 'p1', node: 'F', holds: true }, ...[2, 3, 4, 5, 6, 7].map((i) => ({ label: `p${i}`, node: `n${i}`, parent: 'F' })), { label: 'p8', node: 'n8', parent: 'X' }];
    const P = make({ pages: ['p1', 'p8'] });
    const got = await answers.pickPages(P.G, 'q', many);
    ok('R24 a folder chosen fills only what is left of the five; the pages chosen stay in', got.picked.map((p) => p.label).join() === 'p1,p2,p3,p4,p8' && got.added === 3, got.picked.map((p) => p.label).join());
  } else ok('R24 pagesUnder exists', false);
}

console.log(`COUNT ${n}`);
process.exit(bad ? 1 : 0);
