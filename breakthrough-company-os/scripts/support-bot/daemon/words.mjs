// Everything the Support bot says, in the company's language (config `lang`: zh or en). Fixed
// sentences only: the bot has no model, so nothing here is generated. The only words of a
// person it ever repeats are that person's own, back to that person (the ticket card, and the
// outcome of what they asked).

const cut = (s, n) => { const t = String(s ?? '').replace(/\s+/g, ' ').trim(); return t.length > n ? `${t.slice(0, n - 1)}…` : t; };
const quote = (s) => String(s ?? '').split(/\r?\n/).map((l) => `> ${l}`).join('\n');
const day = (ms) => { if (!ms) return '?'; const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

const KINDS = {
  zh: { 'System problem': '系统问题', 'Knowledge CR': '知识页修改', 'Data CR': '数据修改', 'Re-home': '交接', 'Auditor finding': '稽核发现', 'New table': '建新表', 'New machine': '新 bot', 'Approval change': '审批设定修改' },
  en: { 'System problem': 'system problem', 'Knowledge CR': 'knowledge page change', 'Data CR': 'data change', 'Re-home': 're-home', 'Auditor finding': 'auditor finding', 'New table': 'new table', 'New machine': 'new bot', 'Approval change': 'approval change' },
};

export const W = {
  zh: {
    refuse: '这个 bot 只收公司员工名册上的人报的系统问题。你若是公司的人, 请 Chief 把你加进员工名册。',
    wordsOnly: '请用文字写下是什么问题; 图片、档案和语音从这里传不过去。',
    noRoute: '公司的员工名册上还没有 Super Admin, 也没有 Chief, 这个问题没有人可以交。请直接找 Chief。',
    ticketTitle: '要把这个问题报给 Super Admin 吗?',
    ticketBody: (words, sa) => `你写的:\n${quote(words)}\n\n按「送出」, 这段话原样记进 Requests 表, 交给 ${sa} (Super Admin)。不按就什么都不会送出; 24 小时后这张卡作废。`,
    send: '送出',
    cancel: '不报了',
    sentTitle: '已送出',
    sent: (sa) => `交给 ${sa} 了。处理好了, 我会在这里告诉你。`,
    cancelledTitle: '没有送出',
    cancelled: '这个问题没有报出去。',
    expiredTitle: '已作废',
    expired: '24 小时内没有按, 什么都没有送出。要报的话, 再写一次。',
    failedTitle: '还没送出',
    failed: '这次没写进 Requests 表 (Lark 没接受)。请过几分钟再按一次「送出」。',
    problems: (n) => `有 ${n} 个新的系统问题交给你:`,
    problemsTitle: (n) => `新的系统问题 (${n})`,
    alertTitle: (computer) => `${computer} 需要人看一下`,
    problemLine: (through, who, where) => `- ${through} 报的${who ? `, 报的人 ${who}` : ''}: ${where}`,
    problemsFoot: '这里不带原话: 原话在 Requests 那一行, 或用那一行的 Message ID 回 Lark 找。',
    row: (rec) => `Operations Base 的 Requests 表, 第 ${rec} 行`,
    healthRow: (rec) => `Operations Base 的 Machine Health 表, 第 ${rec} 行`,
    alertHead: (computer) => `${computer} 需要人看一下:`,
    alertFoot: (where) => `已记成 Requests 的系统问题: ${where}`,
    usage: {
      weekly: (a) => `Claude 订阅这周的额度用了 ${a.percent}% (线 ${a.line}%)`,
      extra: (a) => `extra usage 这个月花了 ${a.used}, 上限 ${a.limit} (${a.percent}%, 线 ${a.line}%)`,
      key: (a) => `API key 这个月花了 ${a.used}, 上限 ${a.limit} (${a.percent}%, 线 ${a.line}%)`,
      overage: () => 'extra usage 开始烧了; 金额请到 claude.ai 看',
    },
    stopped: (a) => `${a.name} 没在跑${a.why ? ` (${a.why})` : ''}`,
    scopes: (a) => `备份昨晚没核对到它自己 app 的权限范围${a.why ? ` (${a.why})` : ''}; 多出写入权限就拦不住, 请在开发者后台看这个 app 的权限`,
    note: (a) => a.text,
    alertRequest: (a, text) => `${a.computer}: ${text}`,
    cleared: (when) => `自己恢复了 (${when} 起 Machine Health 不再这样报)`,
    told: { Done: '处理好了', Declined: '没有照办', Expired: '过期了' },
    toldHead: (kind, status) => `你提的${KINDS.zh[kind] || kind}${status}。`,
    toldMine: (words) => `你当时写的: 「${cut(words, 120)}」`,
    toldOutcome: (o) => `结果: ${o || '(没有写)'}`,
    digest: (n) => `你的页上有 ${n} 个修改意见还没处理:`,
    digestLine: (where, since) => `- ${where} (从 ${day(since)} 起)`,
    digestFoot: '原话不在这里: 你的 Session 打开时会列出这些 Requests。',
    digestNoLink: (rec) => `(没有连结) Requests 第 ${rec} 行`,
    more: (n) => `还有 ${n} 个, 在 Requests 表里。`,
    parked: (r, n) => `Support bot 停下来了: ${r}\n下一步: ${n}`,
  },
  en: {
    refuse: "This bot takes problem reports only from people on the company's staff roster. If you work here, ask the Chief to add you to it.",
    wordsOnly: 'Please describe the problem in words; pictures, files and voice notes cannot be passed on from here.',
    noRoute: "The company's staff roster has no Super Admin and no Chief yet, so there is nobody to send this to. Please tell the Chief directly.",
    ticketTitle: 'Report this problem to the Super Admin?',
    ticketBody: (words, sa) => `You wrote:\n${quote(words)}\n\nPress Send and these words go into the Requests table as they are, for ${sa} (Super Admin). Nothing is sent unless you press; this card expires in 24 hours.`,
    send: 'Send',
    cancel: 'Cancel',
    sentTitle: 'Sent',
    sent: (sa) => `It is with ${sa} now. I will tell you here when it is closed.`,
    cancelledTitle: 'Not sent',
    cancelled: 'This problem was not reported.',
    expiredTitle: 'Expired',
    expired: 'Not pressed within 24 hours, so nothing was sent. Write it again to report it.',
    failedTitle: 'Not sent yet',
    failed: 'It did not go into the Requests table this time (Lark did not accept it). Press Send again in a few minutes.',
    problems: (n) => `${n} new system problem${n === 1 ? '' : 's'} for you:`,
    problemsTitle: (n) => `New system problems (${n})`,
    alertTitle: (computer) => `${computer} needs someone to look`,
    problemLine: (through, who, where) => `- from ${through}${who ? `, reported by ${who}` : ''}: ${where}`,
    problemsFoot: "No words are quoted here: they are in the Requests row, or in Lark under the row's Message ID.",
    row: (rec) => `Operations Base, Requests table, row ${rec}`,
    healthRow: (rec) => `Operations Base, Machine Health table, row ${rec}`,
    alertHead: (computer) => `${computer} needs a look:`,
    alertFoot: (where) => `Filed as a system problem in Requests: ${where}`,
    usage: {
      weekly: (a) => `the Claude subscription has used ${a.percent}% of its weekly limit (line ${a.line}%)`,
      extra: (a) => `extra usage has spent ${a.used} of its ${a.limit} monthly cap (${a.percent}%, line ${a.line}%)`,
      key: (a) => `the API key has spent ${a.used} of its ${a.limit} monthly limit (${a.percent}%, line ${a.line}%)`,
      overage: () => 'extra usage has started; open claude.ai to see the amount',
    },
    stopped: (a) => `${a.name} is not running${a.why ? ` (${a.why})` : ''}`,
    scopes: (a) => `the backup could not check its own app's scopes last night${a.why ? ` (${a.why})` : ''}; an extra write scope would not be caught, so look at the app's scopes in the developer console`,
    note: (a) => a.text,
    alertRequest: (a, text) => `${a.computer}: ${text}`,
    cleared: (when) => `cleared on its own (Machine Health stopped saying so at ${when})`,
    told: { Done: 'has been handled', Declined: 'was declined', Expired: 'has expired' },
    toldHead: (kind, status) => `Your ${KINDS.en[kind] || kind} ${status}.`,
    toldMine: (words) => `You wrote: "${cut(words, 120)}"`,
    toldOutcome: (o) => `Outcome: ${o || '(none written)'}`,
    digest: (n) => `${n} change request${n === 1 ? '' : 's'} wait${n === 1 ? 's' : ''} on your pages:`,
    digestLine: (where, since) => `- ${where} (since ${day(since)})`,
    digestFoot: 'No words are quoted here: your Session lists these Requests when it opens.',
    digestNoLink: (rec) => `(no link) Requests row ${rec}`,
    more: (n) => `${n} more in the Requests table.`,
    parked: (r, n) => `The Support bot stopped: ${r}\nNext: ${n}`,
  },
};

export function wordsFor(lang) { return W[lang === 'en' ? 'en' : 'zh']; }

// One alert in words (judge.mjs makes the alert, this says it).
export function sayAlert(w, a) {
  if (a.kind === 'usage') return w.usage[a.what](a);
  if (a.kind === 'stopped') return w.stopped(a);
  if (a.kind === 'scopes') return w.scopes(a);
  return w.note(a);
}
