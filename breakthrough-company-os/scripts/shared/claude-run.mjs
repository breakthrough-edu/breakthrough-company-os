// One `claude -p` run, shared by the Remote Port and the Watcher.
//
// Ported from breakthrough-edu/claude-code-chat-bridge (MIT, bridge/run-claude.mjs and
// bridge/idle-watch.mjs): the message as one argv element, the clean env with USER and SHELL,
// `--tools` as the real allowlist, `--permission-mode` on the command line,
// `--strict-mcp-config` with no MCP config, a detached child killed as a process group, the
// `system/init` cage check, the silence watchdog that pauses while a tool is open, the hard
// cap, and one fresh retry after a dead `--resume`.
//
// Added here: the cage (the pinned tool list and the permission mode) as a parameter, so each
// daemon pins its own (the Remote Port's ten live in remote-port/daemon/claude-run.mjs); the
// settings file through `--settings`, `--setting-sources user`, the daemon's rules appended to
// the system prompt, every Bash tool_use and its result collected for the after-run gate check,
// the answer taken as the full text after the last tool result (the auto-continue Lesson:
// `result` holds only the last segment), and the auth-error flag that starts the login probe.
//
// The route (the API key switch): every run is told which login this computer runs Claude
// on (claude-route.mjs). Claude Code names the one it came up on in system/init (`apiKeySource`),
// before the model is asked anything; a run on any other route is stopped right there and refused
// like a cage breach (`cageBreach.route`). A refused key is retried by Claude Code up to ten
// times over minutes (a probe showed it): the first `api_retry` that says 401 ends the run as an
// auth error instead. Each run's cost from its result line is added to this month's cost file.
// Usage: the run's newest rate_limit_event is kept as this user's
// usage reading (claude-route.mjs recordRateLimit), which the company computer's heartbeat copies.

import { spawn } from 'node:child_process';
import { checkInit, recordCost, rateLimitReading, recordRateLimit } from './claude-route.mjs';

// AFTER_RESULT_GRACE_MS: how long claude may stay up after its result before its group is killed.
// His own user hooks load (`--setting-sources user`) and Stop-time hooks run after the final text
// (live: about 2 s), so it is generous; background shells are refused in the gate, which makes this
// kill a backstop only. PIPE_FORCE_CLOSE_MS stays the pipe close after a kill.
export const RUN_LIMITS = { IDLE_MS: 5 * 60_000, HARD_CAP_MS: 45 * 60_000, PIPE_FORCE_CLOSE_MS: 1000, AFTER_RESULT_GRACE_MS: 15_000 };
const DEAD_RESUME_TEXT = 'No conversation found with session ID';
export const AUTH_ERROR = /OAuth (session|token)[^\n]{0,40}expired|authentication_error|Invalid API key|Please run \/login|not logged in|Credit balance is too low|401 Unauthorized|invalid x-api-key/i;

// pinned: the tool list (may be empty); mode: the permission mode. Both are required: a daemon
// that forgets its cage gets an error, never another daemon's tools.
function cageOf({ pinned, mode }) {
  if (!Array.isArray(pinned) || typeof mode !== 'string' || !mode) throw new TypeError('claude-run: the cage (pinned, mode) is required');
  return { pinned, mode };
}

// The Watcher adds three things, each off unless asked for, so the Remote Port's argv is unchanged:
//   input                 the message goes in on stdin as stream-json lines (image blocks need it)
//   settingSources        which settings Claude Code loads ('user' by default; the Watcher passes
//                         'project', so his own hooks never run inside a drafting run)
//   noSessionPersistence  nothing of the run is kept in Claude Code's session history
export function buildArgs({ prompt, sessionId, settingsFile, systemPrompt, model, pinned, mode, input = null, settingSources = 'user', noSessionPersistence = false }) {
  const cage = cageOf({ pinned, mode });
  const args = [
    ...(input ? ['-p', '--input-format', 'stream-json'] : ['-p', prompt]),
    '--output-format', 'stream-json',
    '--verbose',
    '--include-partial-messages',
    '--permission-mode', cage.mode,
    '--strict-mcp-config',
    '--tools', cage.pinned.join(','),
    '--allowedTools', cage.pinned.join(','),
    '--settings', settingsFile,
    '--setting-sources', settingSources,
    '--append-system-prompt', systemPrompt,
  ];
  if (noSessionPersistence) args.push('--no-session-persistence');
  if (model) args.push('--model', model);
  if (sessionId) args.push('--resume', sessionId);
  return args;
}

// null when the cage ({ pinned, mode }) holds exactly; otherwise what differs. The check splits by direction:
// anything beyond the pinned tools (an extra tool, an `mcp__` tool, a connected MCP server, another
// permission mode) is a breach: an MCP send or delete would pass a Bash-only gate. A pinned tool
// that did not load only narrows the session (`narrow: true`): fewer tools is less reach, never
// more, so the job runs on (a newer Claude Code may drop one, as 2.1.310 dropped TodoWrite).
export function checkCage(ev, cage) {
  const { pinned, mode } = cageOf(cage || {});
  const tools = [...(ev.tools || [])];
  const servers = (ev.mcp_servers || []).filter((s) => s && s.status !== 'disabled');
  const extra = tools.filter((t) => !pinned.includes(t));
  const missing = pinned.filter((t) => !tools.includes(t));
  const breach = extra.length > 0 || ev.permissionMode !== mode || servers.length > 0;
  if (!breach && !missing.length) return null;
  return { extra, missing, mode: ev.permissionMode ?? null, mcp_servers: servers.length, narrow: !breach };
}

// A Bash call Claude Code refused before any hook ran (live: `Blocked: standalone sleep 90 ...`)
// never ran: its result is an error that is wholly one `<tool_use_error>` block. A command's own
// output cannot take that shape: a failed command's result starts with `Exit code N`.
const PRE_EXEC = /^<tool_use_error>[\s\S]*<\/tool_use_error>$/;
export function neverRan(result) {
  return Boolean(result && result.isError && PRE_EXEC.test(String(result.text || '').trim()));
}

export function killGroup(child, pipeForceMs = RUN_LIMITS.PIPE_FORCE_CLOSE_MS) {
  try { process.kill(-child.pid, 'SIGKILL'); } catch { try { child.kill('SIGKILL'); } catch {} }
  const t = setTimeout(() => { child.stdout?.destroy(); child.stderr?.destroy(); }, pipeForceMs);
  t.unref();
}

function textOf(content) {
  if (typeof content === 'string') return content;
  if (Array.isArray(content)) return content.map((b) => (typeof b === 'string' ? b : b?.text ?? '')).join('\n');
  return '';
}

function runOnce(opts, sessionId) {
  const { claudeBin, cwd, env, log, idleMs = RUN_LIMITS.IDLE_MS, hardCapMs = RUN_LIMITS.HARD_CAP_MS, onSpawn = () => {} } = opts;
  const child = spawn(claudeBin, buildArgs({ ...opts, sessionId }), { cwd, env, detached: true, stdio: [opts.input ? 'pipe' : 'ignore', 'pipe', 'pipe'] });
  onSpawn(child.pid);
  if (opts.input) {
    // One stream-json user message per line, then end of input.
    child.stdin.on('error', () => {});
    child.stdin.end(opts.input.map((m) => JSON.stringify(m)).join('\n') + '\n');
  }

  const out = {
    sessionId: null, initSessionId: null, isError: true, numTurns: null, resultText: '', segments: [],
    bashUses: [], uses: [], toolResults: {}, stoppedReason: null, cageBreach: null, sawInit: false, sawResult: false,
    exitCode: null, stderr: '', deadResume: false, resumed: Boolean(sessionId), authError: false, garbageLines: 0,
    apiKeySource: null, costUsd: null, rateLimit: null,
  };
  let current = [];            // assistant text since the last tool result
  const open = new Set();      // tool calls open (the watchdog pauses while one is)
  let idle = null;
  let hard = null;
  let stopped = false;
  let exited = false;          // the claude process itself is gone
  let afterResult = null;      // the kill timer armed once the result is seen

  const arm = () => {
    clearTimeout(idle); idle = null;
    if (stopped || out.sawResult) return;
    if (open.size === 0) idle = setTimeout(() => { log('run.idle-stop', { pid: child.pid, idle_ms: idleMs }); stop('idle'); }, idleMs);
  };
  // A stop kills the process group whenever claude is still alive, result seen or not: after its
  // result Claude Code can stay up for a background shell and wake the model again (live fix 3, 13).
  const stop = (reason) => {
    if (out.stoppedReason || exited) return;
    out.stoppedReason = reason;
    stopped = true;
    clearTimeout(idle); clearTimeout(hard); clearTimeout(afterResult);
    killGroup(child, opts.pipeForceMs);
  };

  const handle = (line) => {
    // After a cage or route breach nothing the process says counts, even lines already read.
    if (out.cageBreach) return;
    let ev;
    try { ev = JSON.parse(line); } catch { out.garbageLines++; return; }
    const content = ev?.message?.content;
    if (ev.type === 'rate_limit_event') { out.rateLimit = rateLimitReading(ev) || out.rateLimit; arm(); return; }
    if (ev.type === 'system' && ev.subtype === 'init') {
      out.sawInit = true;
      out.initSessionId = ev.session_id || null;
      out.apiKeySource = ev.apiKeySource ?? null;
      const wrong = checkInit(ev, opts.route);
      if (wrong) { out.cageBreach = { route: wrong, extra: [], missing: [], mode: ev.permissionMode ?? null }; log('run.route-breach', { want: wrong.want, got: String(wrong.got) }); stop('route'); return; }
      const cage = checkCage(ev, opts);
      if (cage && !cage.narrow) { out.cageBreach = cage; log('run.cage-breach', { extra: cage.extra.join('|'), missing: cage.missing.join('|'), mode: cage.mode }); stop('cage'); return; }
      if (cage) log('run.cage-narrow', { missing: cage.missing.join('|'), tools: (ev.tools || []).length, mode: ev.permissionMode });
      else log('run.cage-ok', { tools: (ev.tools || []).length, mode: ev.permissionMode });
    }
    if (ev.type === 'assistant' && Array.isArray(content)) {
      for (const b of content) {
        if (b?.type === 'tool_use') {
          open.add(b.id);
          if (b.name === 'Bash') out.bashUses.push({ id: b.id, command: typeof b.input?.command === 'string' ? b.input.command : null });
          // Every tool call, for the gate check on WebFetch and the audit line under the reply
          // the address, the path or the command, never kept past the job.
          if (!out.uses.some((u) => u.id === b.id)) {
            const i = b.input || {};
            const pick = (v) => (typeof v === 'string' ? v.slice(0, 8000) : null);
            out.uses.push({ id: b.id, name: b.name, url: pick(i.url), path: pick(i.file_path || i.notebook_path), command: pick(i.command) });
          }
        } else if (b?.type === 'text' && typeof b.text === 'string') {
          current.push(b.text);
        }
      }
    }
    if (ev.type === 'user' && Array.isArray(content)) {
      for (const b of content) {
        if (b?.type === 'tool_result') {
          open.delete(b.tool_use_id);
          out.toolResults[b.tool_use_id] = { text: textOf(b.content), isError: Boolean(b.is_error) };
          if (current.length) out.segments.push(current.join('\n\n'));
          current = [];
        }
      }
    }
    // A refused key: Claude Code would retry it for minutes. The first 401 ends the run as an auth error.
    if (ev.type === 'system' && ev.subtype === 'api_retry' && (ev.error_status === 401 || ev.error === 'authentication_failed')) {
      out.authError = true;
      log('run.auth-retry', { attempt: ev.attempt ?? null, status: ev.error_status ?? null });
      stop('auth');
      return;
    }
    if (ev.type === 'result') {
      out.sawResult = true;
      out.costUsd = typeof ev.total_cost_usd === 'number' ? ev.total_cost_usd : null;
      out.resultText = typeof ev.result === 'string' ? ev.result : '';
      out.sessionId = ev.session_id || null;
      out.isError = Boolean(ev.is_error);
      out.numTurns = ev.num_turns ?? null;
      if (out.resultText.includes(DEAD_RESUME_TEXT)) out.deadResume = true;
      if (out.isError && AUTH_ERROR.test(out.resultText)) out.authError = true;
      clearTimeout(idle); clearTimeout(hard);
      // The answer is complete. A process still alive after the grace is killed, so the queue never
      // waits on it (the result stands; this is not a stop).
      if (!afterResult && !exited) {
        const grace = opts.afterResultGraceMs ?? RUN_LIMITS.AFTER_RESULT_GRACE_MS;
        afterResult = setTimeout(() => {
          if (exited || stopped) return;
          out.killedAfterResult = true;
          log('run.after-result-kill', { pid: child.pid, grace_ms: grace });
          killGroup(child, opts.pipeForceMs);
        }, grace);
      }
    }
    arm();
  };

  const done = new Promise((resolve) => {
    child.on('error', (err) => { out.stderr += String(err.code || err.message); });
    let buf = '';
    child.stdout.on('data', (chunk) => {
      buf += chunk;
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (line) handle(line);
      }
    });
    child.stderr.on('data', (c) => { if (out.stderr.length < 20000) out.stderr += c; });
    child.on('exit', () => { exited = true; clearTimeout(afterResult); });
    child.on('close', (code) => {
      exited = true;
      clearTimeout(idle); clearTimeout(hard); clearTimeout(afterResult);
      out.exitCode = code;
      if (out.stderr.includes(DEAD_RESUME_TEXT)) out.deadResume = true;
      if (!out.sawResult && AUTH_ERROR.test(out.stderr)) out.authError = true;
      if (out.sawResult && !out.sawInit && !out.isError) {
        out.cageBreach = { reason: 'no system/init event, cage not verified', extra: [], missing: [], mode: null };
        out.isError = true;
        log('run.cage-unverified', {});
      }
      if (current.length) out.segments.push(current.join('\n\n'));
      // The cost, on both routes. A run stopped at init never reached the model and cost nothing; a
      // run that ended without a result line cost something nobody can read (null).
      if (out.sawInit && !out.cageBreach && !(out.authError && !out.sawResult)) {
        recordCost(opts.route, { by: opts.costBy || 'run', usd: out.sawResult ? out.costUsd : null, model: opts.model || null });
      }
      // The newest usage reading this run saw, whatever its outcome: the event is Claude's own word.
      if (out.rateLimit) recordRateLimit(opts.route, out.rateLimit);
      // The answer: the full text after the last tool result. If the stream carried no text
      // block at all, the result string is the answer.
      const last = current.length ? current.join('\n\n') : '';
      out.answer = last || (Object.keys(out.toolResults).length === 0 && out.segments.length ? out.segments.at(-1) : '') || out.resultText;
      resolve(out);
    });
  });

  arm();
  hard = setTimeout(() => { log('run.hardcap-stop', { pid: child.pid, cap_ms: hardCapMs }); stop('hardcap'); }, hardCapMs);
  return { child, done, stop };
}

// opts: { prompt, sessionId, cwd, env, claudeBin, settingsFile, systemPrompt, model, log,
//         idleMs, hardCapMs, onSpawn, pinned, mode, input, settingSources, noSessionPersistence,
//         route, costBy }
// route (readRoute's answer) is required like the cage: a run that cannot be checked is not started.
export function runClaude(opts) {
  if (!opts?.route || !['subscription', 'api-key'].includes(opts.route.name)) throw new TypeError('claude-run: the route is required');
  const handle = { pid: null, stop: () => {}, done: null };
  let stoppedReason = null;
  const start = (sessionId) => {
    const a = runOnce({ ...opts, onSpawn: (pid) => { handle.pid = pid; opts.onSpawn?.(pid); } }, sessionId);
    handle.stop = (reason) => { stoppedReason = reason; a.stop(reason); };
    return a.done;
  };
  handle.done = (async () => {
    let res = await start(opts.sessionId);
    const dead = res.resumed && res.isError && (res.numTurns === 0 || res.deadResume);
    if (dead && !stoppedReason && !res.cageBreach && !res.authError) {
      opts.log('run.dead-resume-retry', {});
      res = await start(null);
      res.retriedFresh = true;
    }
    if (stoppedReason && !res.stoppedReason) res.stoppedReason = stoppedReason;
    return res;
  })();
  return handle;
}
