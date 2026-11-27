// Unit checks of the Support bot's pure rules (judge.mjs, words.mjs, tickets.wordsOf, unionOf).
//   node dev/fixtures/support-bot/unit.mjs <scripts/support-bot/daemon>
// Prints PASS/FAIL lines and COUNT <n>; exits 1 on any failure.

import { pathToFileURL } from 'node:url';
import { join } from 'node:path';

const dir = process.argv[2];
const J = await import(pathToFileURL(join(dir, 'judge.mjs')));
const Wm = await import(pathToFileURL(join(dir, 'words.mjs')));
const T = await import(pathToFileURL(join(dir, 'tickets.mjs')));
const S = await import(pathToFileURL(join(dir, 'support-bot.mjs')));

let n = 0;
let bad = 0;
const ok = (what, cond, detail = '') => {
  n += 1;
  if (!cond) bad += 1;
  console.log(`${cond ? 'PASS' : 'FAIL'} ${what}${cond ? '' : `: ${JSON.stringify(detail).slice(0, 400)}`}`);
};
const keys = (list) => (list || []).map((a) => a.key).sort();
const H = (f) => ({ id: 'recH', fields: { Computer: 'Office Mac', 'Last beat': 1_000_000, ...f } });

// [usage, Q8]
ok('weekly 79.9% is under the line', J.usageAlerts(H({ 'Weekly usage %': 79.9 })).length === 0);
ok('weekly 80% is on the line', keys(J.usageAlerts(H({ 'Weekly usage %': 80 }))).join() === 'usage:weekly');
ok('extra usage 7.99 of 10 is under', J.usageAlerts(H({ 'Extra usage spent': 7.99, 'Extra usage limit': 10 })).length === 0);
ok('extra usage 8 of 10 is on the line', keys(J.usageAlerts(H({ 'Extra usage spent': 8, 'Extra usage limit': 10 }))).join() === 'usage:extra');
ok('extra usage with no limit, or a limit of 0, judges nothing',
  J.usageAlerts(H({ 'Extra usage spent': 50 })).length === 0 && J.usageAlerts(H({ 'Extra usage spent': 50, 'Extra usage limit': 0 })).length === 0);
ok('a blank weekly cell is no number, never zero (and never an alert)', J.num('') === null && J.num(null) === null && J.usageAlerts(H({ 'Weekly usage %': '' })).length === 0);
ok('API key route: the key spend at 80% of its limit', keys(J.usageAlerts(H({ 'Login route': ['API key'], 'Key spend this month': 40, 'Key spend limit': 50 }))).join() === 'usage:key');
ok('API key route: the subscription figures are not judged', J.usageAlerts(H({ 'Login route': ['API key'], 'Weekly usage %': 99, 'Key spend this month': 1, 'Key spend limit': 50 })).length === 0);
ok('subscription route: the key figures are not judged', J.usageAlerts(H({ 'Login route': ['Subscription'], 'Key spend this month': 49, 'Key spend limit': 50 })).length === 0);
ok('the line is a parameter (another line, another answer)', J.usageAlerts(H({ 'Weekly usage %': 70 }), 70).length === 1);
const u = J.usageAlerts(H({ 'Extra usage spent': 8.5, 'Extra usage limit': 10 }))[0];
ok('an alert carries its numbers, the percent rounded to one place', u.used === 8.5 && u.limit === 10 && u.percent === 85 && u.line === 80 && u.computer === 'Office Mac', u);

// [errors]
const e1 = J.errorAlerts(H({ Stopped: 'Xero pipe: failed (exit 3)\nSales watcher: paused\n\nShop pipe: no answer' }));
ok('each stopped machine is one alert; a paused one does not ring', keys(e1).join() === 'stopped:Shop pipe,stopped:Xero pipe', e1);
ok('a stopped alert keeps the machine and its reason', e1.find((a) => a.name === 'Xero pipe')?.why === 'failed (exit 3)', e1);
const e2 = J.errorAlerts(H({ Note: 'weekly use 85% (line 80%); usage not read since 2026-11-19T01:00:00; key spend 82% of the monthly limit (line 80%)' }));
ok("the heartbeat's own usage warnings in Note are not relayed twice", e2.length === 1 && e2[0].kind === 'note' && /usage not read/.test(e2[0].text), e2);
const k3 = J.errorAlerts(H({ Note: '3 run(s) this month ended with no cost line, so the spend is at least this' }))[0].key;
const k4 = J.errorAlerts(H({ Note: '4 run(s) this month ended with no cost line, so the spend is at least this' }))[0].key;
ok("a note's key ignores its digits (a growing count stays one alert)", k3 === k4);
ok('an empty Stopped and Note raise nothing', J.errorAlerts(H({ Stopped: '', Note: '' })).length === 0);

// [the row's age]
ok('a fresh row is judged', Array.isArray(J.alertsOf(H({ 'Weekly usage %': 90 }), { now: 1_000_000 + 60_000 })));
ok('a row older than 15 minutes is not judged (null)', J.alertsOf(H({ 'Weekly usage %': 90 }), { now: 1_000_000 + 16 * 60_000 }) === null);
ok('a row with no Last beat is not judged', J.alertsOf({ id: 'x', fields: { Computer: 'A', 'Weekly usage %': 90 } }, { now: 5 }) === null);
ok('a beat written as text reads as a time', J.msOf('2026-11-19 09:00:00') === new Date(2026, 10, 19, 9, 0, 0).getTime());

// [Requests]
const R = (id, f) => ({ id, fields: f });
const rows = [
  R('r1', { Kind: ['System problem'], Status: ['Open'] }),
  R('r2', { Kind: ['System problem'], Status: ['Done'] }),
  R('r3', { Kind: ['Knowledge CR'], Status: ['Open'] }),
  R('r4', { Kind: ['System problem'], Status: ['Open'] }),
];
ok('new problems: Open System problem rows nobody was told about', J.newProblems(rows, { r4: 1 }).map((r) => r.id).join() === 'r1');
const closed = [
  R('c1', { Kind: ['System problem'], Status: ['Done'], 'Raised by': [{ id: 'ou_ali' }], 'Closed by': [{ id: 'ou_sa' }], 'Closed at': 2000 }),
  R('c2', { Kind: ['Data CR'], Status: ['Done'], 'Raised by': [{ id: 'ou_ali' }], 'Closed at': 2000 }),
  R('c3', { Kind: ['System problem'], Status: ['Done'], 'Closed at': 2000 }),
  R('c4', { Kind: ['Knowledge CR'], Status: ['Declined'], 'Raised by': [{ id: 'ou_ali' }], 'Closed at': 500 }),
  R('c5', { Kind: ['Knowledge CR'], Status: ['Declined'], 'Raised by': [{ id: 'ou_ali' }], 'Closed by': [{ id: 'ou_ali' }], 'Closed at': 2000 }),
  R('c6', { Kind: ['Knowledge CR'], Status: ['Expired'], 'Raised by': [{ id: 'ou_bo' }], 'Closed at': 3000 }),
  R('c7', { Kind: ['System problem'], Status: ['Open'], 'Raised by': [{ id: 'ou_bo' }] }),
  R('c8', { Kind: ['System problem'], Status: ['Done'], 'Raised by': [{ id: 'ou_bo' }], 'Closed at': 2500 }),
];
ok('tell: closed after the start, with an asker who did not close it, not a Data CR, not told yet',
  J.toTell(closed, { since: 1000, told: { c8: 1 } }).map((r) => r.id).join() === 'c1,c6', J.toTell(closed, { since: 1000, told: { c8: 1 } }).map((r) => r.id));
const dg = J.digestOf([
  R('k1', { Kind: ['Knowledge CR'], Status: ['Open'], 'Assigned to': [{ id: 'ou_hod' }], Link: 'https://x/wiki/a', 'Raised at': 3 }),
  R('k2', { Kind: ['Knowledge CR'], Status: ['Open'], 'Assigned to': [{ id: 'ou_hod' }], Link: 'https://x/wiki/b', 'Raised at': 1 }),
  R('k3', { Kind: ['Knowledge CR'], Status: ['Open'] }),
  R('k4', { Kind: ['Knowledge CR'], Status: ['Done'], 'Assigned to': [{ id: 'ou_hod' }] }),
  R('k5', { Kind: ['System problem'], Status: ['Open'], 'Assigned to': [{ id: 'ou_hod' }] }),
], 'ou_founder');
ok('digest: open knowledge CRs per page author, oldest first; one assigned to nobody goes to the Chief',
  dg.get('ou_hod')?.map((x) => x.record).join() === 'k2,k1' && dg.get('ou_founder')?.map((x) => x.record).join() === 'k3' && dg.size === 2, [...dg.entries()]);
ok('row link: from the Base URL', J.rowLink('https://acme.larksuite.com/base/bscOps', 'tReq', 'rec1') === 'https://acme.larksuite.com/base/bscOps?table=tReq&record=rec1');
ok('row link: a URL that already has a query', J.rowLink('https://acme.larksuite.com/base/bscOps?from=x', 'tReq', 'rec1').endsWith('?from=x&table=tReq&record=rec1'));
ok('row link: no URL, or not https, gives none', J.rowLink(null, 't', 'r') === null && J.rowLink('javascript:alert(1)', 't', 'r') === null);
ok('user cells read as open_ids', J.userOf([{ id: 'ou_a' }]) === 'ou_a' && J.userOf({ open_id: 'ou_b' }) === 'ou_b' && J.userOf(null) === null);
ok('times of day', J.hhmmToMinutes('09:00') === 540 && J.hhmmToMinutes('23:59') === 1439 && J.hhmmToMinutes('24:00') === null && J.hhmmToMinutes('9') === null);

// [tickets.wordsOf]
ok('a text message: its words', T.wordsOf({ message_type: 'text', content: 'the printer bot is down' }) === 'the printer bot is down');
ok("a text message as Lark's JSON", T.wordsOf({ message_type: 'text', content: JSON.stringify({ text: 'hello there' }) }) === 'hello there');
ok('a rich-text post: title and lines', T.wordsOf({ message_type: 'post', content: JSON.stringify({ title: 'T', content: [[{ text: 'a' }, { text: 'b' }], [{ text: 'c' }]] }) }) === 'T\nab\nc');
ok('an image, a file or a sticker has no words', ['image', 'file', 'sticker', 'audio'].every((t) => T.wordsOf({ message_type: t, content: '{}' }) === null));
ok('a blank message has no words', T.wordsOf({ message_type: 'text', content: '   ' }) === null);

// [unionOf]
ok("the sender's union_id when lark-cli passes one", S.unionOf({ sender_id: { open_id: 'ou_a', union_id: 'on_a' } }) === 'on_a'
  && S.unionOf({ sender: { union_id: 'on_b' } }) === 'on_b' && S.unionOf({ sender_id: 'ou_a' }) === null);

// [words]
const zh = Wm.W.zh;
const en = Wm.W.en;
const sameKeys = (a, b) => JSON.stringify(Object.keys(a).sort()) === JSON.stringify(Object.keys(b).sort());
ok('both languages say the same things', sameKeys(zh, en) && sameKeys(zh.usage, en.usage) && sameKeys(zh.told, en.told));
const all = [...J.usageAlerts(H({ 'Weekly usage %': 90, 'Extra usage spent': 9, 'Extra usage limit': 10 })),
  ...J.usageAlerts(H({ 'Login route': ['API key'], 'Key spend this month': 9, 'Key spend limit': 10 })),
  ...J.errorAlerts(H({ Stopped: 'X pipe: failed (exit 3)', Note: 'usage not read since never' }))];
ok('every kind of alert is said in both languages, with nothing missing',
  all.length === 5 && all.every((a) => [zh, en].every((w) => { const t = Wm.sayAlert(w, a); return t && !/undefined|NaN|null/.test(t); })), all.map((a) => Wm.sayAlert(en, a)));
const prose = JSON.stringify(Wm.W) + Object.values(en).filter((v) => typeof v === 'function').map((f) => f('x', 'y')).join('\n');
ok('no em dash, double dash or spaced hyphen in anything the bot says', !/—|--| - /.test(prose));
ok('the ticket card quotes the words back, line by line', zh.ticketBody('a\nb', 'SA').includes('> a\n> b') && en.ticketBody('a', 'SA').includes('SA (Super Admin)'));

// [round 8: the Q8 re-ruling's two lines (R40) and the stale self alert (R45)]
const OVER = 'extra usage has started; open claude.ai to see the amount';
ok('R40 Q8 re-ruled: the heartbeat\'s overage words raise one usage alert (extra usage started), said in both languages',
  keys(J.usageAlerts(H({ Note: `weekly use 81.0% (line 80%); ${OVER}` }))).join() === 'usage:overage'
  && [zh, en].every((w) => (Wm.sayAlert(w, { kind: 'usage', what: 'overage' }) || '').includes('claude.ai'))
  && J.OVERAGE_WORDS === OVER, J.usageAlerts(H({ Note: OVER })));
ok('R40 Q8 re-ruled: the overage words and a reading\'s age are not relayed again as notes; weekly 59% raises nothing',
  J.errorAlerts(H({ Note: `${OVER}; usage reading is 3 days old (from 2026-11-20T10:00:00+08:00, renewed by a bot's next Claude run)` })).length === 0
  && J.alertsOf(H({ 'Weekly usage %': 59 }), { now: 1_000_000 }).length === 0,
  J.errorAlerts(H({ Note: `${OVER}; usage reading is 3 days old (from x, renewed by y)` })));
ok('R40 Q8 re-ruled: on the API key route the overage words are not judged (the key\'s own line is)',
  J.usageAlerts(H({ 'Login route': ['API key'], Note: OVER })).length === 0);
const back = H({ Stopped: 'Support bot: failed (exit 2)\nBackup: failed (exit 1)' });
ok('R45 a Support bot coming back never alerts about itself from a stale Stopped value; others still ring',
  keys(J.alertsOf(back, { now: 1_000_000, self: 'Support bot' })).join() === 'stopped:Backup'
  && keys(J.alertsOf(back, { now: 1_000_000 })).join() === 'stopped:Backup,stopped:Support bot',
  J.alertsOf(back, { now: 1_000_000, self: 'Support bot' }));

// [round 8b: B4, it knows itself by both names]
ok('B4 the self check takes its registry Name and the kit\'s machine name: the kit\'s name in Stopped (the heartbeat\'s) is never an alert about itself',
  keys(J.alertsOf(back, { now: 1_000_000, self: ['ZZ-TEST-HCOS-CC Support bot', 'Support bot'] })).join() === 'stopped:Backup'
  && keys(J.alertsOf(back, { now: 1_000_000, self: ['ZZ-TEST-HCOS-CC Support bot'] })).join() === 'stopped:Backup,stopped:Support bot',
  J.alertsOf(back, { now: 1_000_000, self: ['ZZ-TEST-HCOS-CC Support bot', 'Support bot'] }));

// [round 8b: B9, the backup's scopes not checked (Q17 re-ruled)]
const SC = 'backup scopes not checked last night (scopes not checked: Lark\'s scope list came back empty, nothing was judged)';
const scRow = H({ Note: `${SC}; weekly use 81.0% (line 80%); ${OVER}` });
const scAlerts = J.errorAlerts(scRow);
ok('B9 the heartbeat\'s scopes line raises one alert keyed by its words alone, with the run\'s sentence as its reason, beside the usage alerts',
  J.SCOPES_WORDS === 'backup scopes not checked last night'
  && keys(scAlerts).join() === 'backup:scopes' && scAlerts[0].kind === 'scopes'
  && scAlerts[0].why === 'scopes not checked: Lark\'s scope list came back empty, nothing was judged'
  && keys(J.alertsOf(scRow, { now: 1_000_000 })).join() === 'backup:scopes,usage:overage', scAlerts);
ok('B9 another night\'s sentence is the same alert (one Request until the backup checks again); no line, no alert',
  keys(J.errorAlerts(H({ Note: 'backup scopes not checked last night (scopes not checked: Lark answered 99991672)' }))).join() === 'backup:scopes'
  && J.errorAlerts(H({ Note: '' })).length === 0);
ok('B9 the scopes alert is said in both languages, with the reason and what to look at',
  [zh, en].every((w) => { const t = Wm.sayAlert(w, scAlerts[0]); return t && t.includes('99991672') === false && t.includes('came back empty') && !/undefined|null/.test(t); })
  && Wm.sayAlert(en, scAlerts[0]).includes('developer console'), [zh, en].map((w) => Wm.sayAlert(w, scAlerts[0])));

console.log(`COUNT ${n}`);
process.exit(bad ? 1 : 0);
