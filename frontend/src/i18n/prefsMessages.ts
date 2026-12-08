// Which message explains a failed preference save. Pure (tested with node --test).
import type { SaveErrorKind } from './prefsSync';

export type SaveErrorMessageKey =
  | 'prefs.saveError.offline' | 'prefs.saveError.timeout' | 'prefs.saveError.outdated'
  | 'prefs.saveError.invalid' | 'prefs.saveError.signedOut' | 'prefs.saveError.server';

export function saveErrorKey(kind: SaveErrorKind | null | undefined): SaveErrorMessageKey {
  switch (kind) {
    case 'offline': return 'prefs.saveError.offline';
    case 'timeout': return 'prefs.saveError.timeout';
    case 'outdated_server': return 'prefs.saveError.outdated';
    case 'invalid': return 'prefs.saveError.invalid';
    case 'signed_out': return 'prefs.saveError.signedOut';
    default: return 'prefs.saveError.server';
  }
}
