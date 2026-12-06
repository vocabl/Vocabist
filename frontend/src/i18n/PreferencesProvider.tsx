import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api } from '@/src/api/client';
import { useAuth } from '@/src/auth/AuthContext';
import { storage } from '@/src/utils/storage';
import { setPreferredAccent } from '@/src/utils/audio';
import {
  formatClockTime, formatLongDate, formatNumber, formatShortDate, formatTime, resolveLocale, translate,
  type FormatPrefs, type InterfaceLocale, type TranslateParams,
} from './core';
import { DICTIONARIES } from './messages';
import type { MessageKey } from './messages/en';
import { mergePreferences, PREFERENCES_KEY, type Preferences } from './preferences';
import { deviceTimeZone } from './timezones';

type PrefsResponse = { preferences: Partial<Preferences>; daily_minutes: number; needs_regional_setup: boolean };

type Ctx = {
  prefs: Preferences;
  dailyMinutes: number | null;
  locale: InterfaceLocale;
  needsRegionalSetup: boolean;
  t: (key: MessageKey, params?: TranslateParams) => string;
  formatPrefs: FormatPrefs;
  fmt: {
    longDate: (d: Date, opts?: Intl.DateTimeFormatOptions) => string;
    shortDate: (d: Date) => string;
    time: (d: Date) => string;
    clock: (hhmm: string) => string;
    number: (n: number) => string;
  };
  /** Save locally at once and on the server when signed in. Rejects if the server refuses. */
  update: (patch: Partial<Preferences>, dailyMinutes?: number) => Promise<void>;
  /** The zone the learning day follows right now (manual, else this device). */
  effectiveTimeZone: string | null;
};

const PreferencesContext = createContext<Ctx | null>(null);

function deviceLocales(): string[] {
  try {
    return [Intl.DateTimeFormat().resolvedOptions().locale];
  } catch {
    return [];
  }
}

/** Keeps device settings in step with preferences that other parts of the app read. */
async function applySideEffects(p: Preferences) {
  if (p.english_variant === 'american') await setPreferredAccent('us');
  else if (p.english_variant === 'british') await setPreferredAccent('uk');
  if (p.explanation_language && p.explanation_language !== 'en') {
    await storage.setItem('vocabist.translationLanguage', p.explanation_language).catch(() => {});
  }
}

/**
 * Preferences for the whole app. Never blocks startup: English defaults render at once,
 * the device copy loads next, and the server copy replaces it once the user is signed in.
 */
export function PreferencesProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [prefs, setPrefs] = useState<Preferences>(() => mergePreferences(null));
  const [dailyMinutes, setDailyMinutes] = useState<number | null>(null);
  const [needsRegionalSetup, setNeeds] = useState(false);

  useEffect(() => {
    storage.getJSON<Partial<Preferences>>(PREFERENCES_KEY).then((p) => {
      if (p) setPrefs((cur) => mergePreferences(cur, p));
    }).catch(() => {});
  }, []);

  const userId = user?.user_id;
  const hadUser = React.useRef(false);
  useEffect(() => {
    if (!userId) {
      if (hadUser.current) {
        // Signed out: the next person on this device starts from defaults, not this user's settings.
        hadUser.current = false;
        setPrefs(mergePreferences(null));
        setDailyMinutes(null);
        setNeeds(false);
        storage.removeItem(PREFERENCES_KEY).catch(() => {});
      }
      return;
    }
    hadUser.current = true;
    let alive = true;
    api<PrefsResponse>('/preferences', { timeoutMs: 15000 }).then((r) => {
      if (!alive) return;
      const p = mergePreferences(r.preferences);
      setPrefs(p);
      setDailyMinutes(r.daily_minutes);
      setNeeds(r.needs_regional_setup);
      storage.setJSON(PREFERENCES_KEY, p).catch(() => {});
      void applySideEffects(p);
    }).catch(() => { /* offline: keep the device copy */ });
    return () => { alive = false; };
  }, [userId]);

  const update = useCallback(async (patch: Partial<Preferences>, minutes?: number) => {
    const next = mergePreferences(prefs, patch);
    setPrefs(next);
    await storage.setJSON(PREFERENCES_KEY, next).catch(() => {});
    void applySideEffects(next);
    if (!userId) return;
    const body: Record<string, unknown> = {};
    if (Object.keys(patch).length) body.preferences = patch;
    if (minutes !== undefined) body.daily_minutes = minutes;
    const r = await api<PrefsResponse>('/preferences', { method: 'PATCH', body, timeoutMs: 15000 });
    const saved = mergePreferences(r.preferences);
    setPrefs(saved);
    setDailyMinutes(r.daily_minutes);
    setNeeds(r.needs_regional_setup);
    await storage.setJSON(PREFERENCES_KEY, saved).catch(() => {});
  }, [prefs, userId]);

  const locale = resolveLocale(prefs.interface_locale, deviceLocales());
  const effectiveTimeZone = prefs.timezone_mode === 'manual' && prefs.timezone ? prefs.timezone : deviceTimeZone();

  const value = useMemo<Ctx>(() => {
    const formatPrefs: FormatPrefs = {
      locale, timeFormat: prefs.time_format, dateFormat: prefs.date_format, timeZone: effectiveTimeZone,
    };
    return {
      prefs, dailyMinutes, locale, needsRegionalSetup, formatPrefs, effectiveTimeZone,
      t: (key, params) => translate(DICTIONARIES, locale, key, params),
      fmt: {
        longDate: (d, opts) => formatLongDate(d, formatPrefs, opts),
        shortDate: (d) => formatShortDate(d, formatPrefs),
        time: (d) => formatTime(d, formatPrefs),
        clock: (hhmm) => formatClockTime(hhmm, formatPrefs),
        number: (n) => formatNumber(n, locale),
      },
      update,
    };
  }, [prefs, dailyMinutes, locale, needsRegionalSetup, effectiveTimeZone, update]);

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}

/** Works outside the provider too (English defaults), so a missing provider never crashes a screen. */
export function usePreferences(): Ctx {
  const ctx = useContext(PreferencesContext);
  if (ctx) return ctx;
  const prefs = mergePreferences(null);
  const formatPrefs: FormatPrefs = { locale: 'en', timeFormat: 'auto', dateFormat: 'auto', timeZone: deviceTimeZone() };
  return {
    prefs, dailyMinutes: null, locale: 'en', needsRegionalSetup: false, formatPrefs, effectiveTimeZone: deviceTimeZone(),
    t: (key, params) => translate(DICTIONARIES, 'en', key, params),
    fmt: {
      longDate: (d, opts) => formatLongDate(d, formatPrefs, opts),
      shortDate: (d) => formatShortDate(d, formatPrefs),
      time: (d) => formatTime(d, formatPrefs),
      clock: (hhmm) => formatClockTime(hhmm, formatPrefs),
      number: (n) => formatNumber(n, 'en'),
    },
    update: async () => {},
  };
}
