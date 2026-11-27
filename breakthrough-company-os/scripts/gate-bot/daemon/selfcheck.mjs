// The hard gates a bot can test about itself (gates 4, 5, 6, 10, which the kit ships with), at start and
// hourly. The registry's gates (1, 2, 3, 7, 8) are company.mjs; the route and the cage (9) are checked
// on every run by the shared runner. Any failure here stops the bot.
//
//   4  the app holds nothing it must not: listing wiki spaces as the bot answers, and returns none (an
//      unanswered list stops the bot: it fails closed); reading the Data Hub (and the Intake Base) as the
//      bot is refused, and refused as a permission (a timeout or any other failure is not "cannot
//      open", so the bot parks, as for the wiki half). Nothing here reads the app's own scopes:
//      `gate_bot.py check` holds the app's tenant scopes to the Gate list, read from Lark's own list
//      (GET /open-apis/application/v6/scopes as the bot, shared/app_scopes.py), and the owner can
//      compare by hand with the console's Export and `lark_api.py scopes --check`.
//   5  no lark-cli profile in the bot's own config folder (a profile there could stand in for the app)
//   6  its group is internal and the bot is in it
//   10 no path under ~/Documents, ~/Desktop or ~/Downloads (a schedule cannot open them)

import { readJson } from '#shared/util.mjs';
import { apiArgs, replyData, listOf, larkRefusal, larkKind } from '#shared/lark.mjs';
import { join } from 'node:path';
const PROTECTED = ['Documents', 'Desktop', 'Downloads'];

export function protectedPart(p, home = process.env.HOME || '') {
  for (const d of PROTECTED) {
    const root = join(home, d);
    if (p === root || String(p).startsWith(`${root}/`)) return `~/${d}`;
  }
  return null;
}

// Pure: the paths gate (10) and the profile gate (5).
export function localProblems(cfg, home) {
  for (const [label, p] of [['the home folder', home], ["lark-cli's folder", cfg.lark_config_dir], ['the log folder', cfg.log_dir], ['node', cfg.node_bin], ['lark-cli', cfg.lark_bin], ['claude', cfg.claude_bin]]) {
    if (!p) continue;
    const hit = protectedPart(p);
    if (hit) return { code: 'documents', exit: 2, why: `${label} (${p}) is inside ${hit}`, next: 'configure again outside ~/Documents, ~/Desktop and ~/Downloads' };
  }
  const own = readJson(join(cfg.lark_config_dir || '/nonexistent', 'config.json'), null);
  const profiles = own && (own.profiles || own.apps);
  if (profiles && Object.keys(profiles).length) {
    return { code: 'profile', exit: 2, why: `lark-cli's folder for the bot holds a profile (${Object.keys(profiles).length}); a profile there could stand in for the bot's own app`, next: 'remove that profile from the folder (only the people\'s own folders under logins/ hold profiles), then run check again' };
  }
  return null;
}

export async function larkProblems({ call, cfg, chat, log = () => {}, shipped = null, schema = null, onChat = null }) {
  // 4: no wiki space. The fence fails closed. A refused or unreadable
  // answer is not "no space": the bot does not start until the list answers, and answers empty.
  let spaces;
  try {
    spaces = listOf(await call(apiArgs('GET', '/open-apis/wiki/v2/spaces', { params: { page_size: 10 } })), 'items');
  } catch (err) {
    log('selfcheck.spaces', { code: err.larkCode ?? err.code ?? null });
    const r = larkRefusal(err, 'the wiki space list (GET /open-apis/wiki/v2/spaces)', { shipped, schema });
    return { code: 'wiki-space-unread', exit: 3, why: `whether the app is a member of a wiki space could not be read, so the bot does not start (the wiki-space fence): ${r.why}`, next: r.next };
  }
  if (spaces.length) return { code: 'wiki-space', exit: 2, why: 'the app is a member of a wiki space; a Gate bot reads only the folders shared to it', next: 'the Chief takes the app out of every wiki space' };
  // 4: never the Data Hub or the Intake Base as itself
  for (const [label, base] of [['the Data Hub', cfg.data_hub], ['the Intake Base', cfg.intake_base]]) {
    if (!base) continue;
    let opened = false;
    try { await call(['base', '+table-list', '--base-token', base]); opened = true; } catch (err) {
      // Only a permission refusal is the "cannot open" this gate wants; anything else is no answer.
      if (larkKind(err) !== 'denied') {
        log('selfcheck.base', { code: err.larkCode ?? err.code ?? null, kind: larkKind(err) });
        const r = larkRefusal(err, `whether the app can read ${label} (base +table-list)`, { shipped, schema });
        return { code: 'base-unread', exit: 3, why: `whether the app itself can read ${label} could not be told, so the bot does not start (the Data Hub fence): ${r.why}`, next: r.next };
      }
    }
    if (opened) return { code: 'base-open', exit: 2, why: `the app itself can read ${label}; it must reach it only as the person talking to it`, next: `the Chief takes the app off ${label} (and no role there names it)` };
  }
  // 6: the group is internal and the bot is in it
  let info;
  try { info = replyData(await call(apiArgs('GET', `/open-apis/im/v1/chats/${encodeURIComponent(chat)}`))); } catch (err) {
    const r = larkRefusal(err, `the group ${chat} (GET /open-apis/im/v1/chats)`, { onDenied: 'add the bot to the group, then check again', shipped, schema });
    return { code: 'chat', exit: 3, why: `the group ${chat} could not be read as the bot: ${r.why}`, next: r.next };
  }
  if (onChat) onChat(info);
  if (info?.external === true || info?.external === 'true' || /external/i.test(String(info?.chat_tag || ''))) {
    return { code: 'external', exit: 2, why: 'its group is an external group; a Gate bot runs only in an internal group', next: 'make an internal group for it and register that Chat' };
  }
  if (info?.chat_mode && info.chat_mode !== 'group') return { code: 'chat-mode', exit: 2, why: `its Chat is a ${info.chat_mode}, not a group`, next: 'register the group\'s own id' };
  try {
    const d = replyData(await call(apiArgs('GET', `/open-apis/im/v1/chats/${encodeURIComponent(chat)}/members/is_in_chat`)));
    if (d?.is_in_chat !== true) return { code: 'not-in-chat', exit: 2, why: 'the bot is not in its group', next: 'add the bot to the group' };
  } catch (err) {
    const r = larkRefusal(err, 'whether the bot is in its group (members/is_in_chat)', { onDenied: 'add the bot to the group, then check again', shipped, schema });
    return { code: 'not-in-chat', exit: 3, why: `whether the bot is in its group could not be read: ${r.why}`, next: r.next };
  }
  return null;
}
