// The Remote Port's cage around the shared `claude -p` runner.
//
// The run itself (ported from breakthrough-edu/claude-code-chat-bridge, MIT) lives in
// ../../shared/claude-run.mjs and is shared with the Watcher. What is the Remote Port's own is
// here: its ten pinned tools and acceptEdits, bound into every call, so `buildArgs`, `checkCage`
// and `runClaude` keep the shape they had before the move. remote_port.py check reads PINNED,
// WANTED_MODE and buildArgs from this file in the installed code.

import * as shared from '#shared/claude-run.mjs';

// Ten: TodoWrite dropped, Claude Code 2.1.310 no longer loads it
// and a one-message job has no use for a to-do list.
export const PINNED = ['Bash', 'Read', 'Edit', 'Write', 'Glob', 'Grep', 'NotebookEdit', 'WebFetch', 'WebSearch', 'Skill'];
export const WANTED_MODE = 'acceptEdits';
const CAGE = Object.freeze({ pinned: PINNED, mode: WANTED_MODE });

export const { RUN_LIMITS, AUTH_ERROR, neverRan, killGroup } = shared;
export const buildArgs = (opts) => shared.buildArgs({ ...opts, ...CAGE });
export const checkCage = (ev) => shared.checkCage(ev, CAGE);
export const runClaude = (opts) => shared.runClaude({ ...opts, ...CAGE });
