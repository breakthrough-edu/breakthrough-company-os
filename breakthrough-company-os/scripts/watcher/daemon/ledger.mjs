// The Watcher's ledger: the shared message ledger (shared/ledger.mjs, lifted out of this file) in
// state/ledger.json, with the Watcher's own sections: the WhatsApp watermark
// (wa), the Intake rows seen (intake) and the daily read count per channel (days). The route a
// watermark is saved here before the rows above it are used, so a restart never reads a message
// twice. The words of recent messages live in state/context/<channel>.json (0600, three days).

import { join } from 'node:path';
import { createLedger as sharedLedger, createContext as sharedContext } from '#shared/ledger.mjs';

export { LEDGER_LIMITS } from '#shared/ledger.mjs';

export const createLedger = (paths) => sharedLedger(join(paths.state, 'ledger.json'), {
  sections: { wa: {}, intake: {}, days: {} },  // { watermark, lastRowAt, lastBell } · tableId -> { seen } · channel -> { day, read, lastLine }
});

export const createContext = (paths) => sharedContext(join(paths.state, 'context'));
