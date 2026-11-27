// The Watcher's writer: the shared per-person Base writer (shared/person-base.mjs, lifted out of
// this file) bound to the Watcher's own choices. Writing a row is as the person who
// pressed, never as the app; each person's profile is `watcher-<slug>`; the
// Base is the config's Data Hub; the stamps are Source Ref and Source Note; the login asks for the
// five scopes in scopes.json beside this file (shared with watcher.py) and no other.

import { readFileSync } from 'node:fs';
import { createPersonWriter, extraScopesOf, profileFor, WATCHER_STAMPS } from '#shared/person-base.mjs';

export { WriteError, personEnv, loginIdOf, loginDir, toCell, cellText, cellMatches, recordsIn, fieldsIn } from '#shared/person-base.mjs';

const SCOPES = JSON.parse(readFileSync(new URL('./scopes.json', import.meta.url), 'utf8'));
export const FIVE_SCOPES = SCOPES.five;
export const LARK_OWN_SCOPES = SCOPES.lark_own;
export const extraScopes = (granted) => extraScopesOf(granted, FIVE_SCOPES, LARK_OWN_SCOPES);
export const profileOf = (slug) => profileFor('watcher', slug);

export const createWriter = ({ cfg, paths, log, limits = {} }) =>
  createPersonWriter({ cfg, paths, log, limits, base: cfg.data_hub, profilePrefix: 'watcher', stamps: WATCHER_STAMPS });
