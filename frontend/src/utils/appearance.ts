// Pure appearance rules (no React or native imports; tested with node --test).

export type AppearancePref = 'system' | 'light' | 'dark';
export type Scheme = 'light' | 'dark';

export const APPEARANCE_OPTIONS: AppearancePref[] = ['system', 'light', 'dark'];

/** The scheme to draw. "System" follows the device; an unknown device answer (null, or
 * 'unspecified' on some Android versions) means light, the app's original look. */
export function resolveScheme(pref: AppearancePref | string | null | undefined, device: string | null | undefined): Scheme {
  if (pref === 'light' || pref === 'dark') return pref;
  return device === 'dark' ? 'dark' : 'light';
}

/** Status bar icons must contrast with the screen: light icons on the dark theme. */
export function statusBarStyle(scheme: Scheme): 'light' | 'dark' {
  return scheme === 'dark' ? 'light' : 'dark';
}

/** The Settings row subtitle. */
export function appearanceLabel(pref: AppearancePref | string | null | undefined): string {
  return pref === 'light' ? 'Light' : pref === 'dark' ? 'Dark' : 'System';
}
