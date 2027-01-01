import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, ApiError } from '@/src/api/client';
import { useAuth } from '@/src/auth/AuthContext';
import { storage } from '@/src/utils/storage';
import { setPreferredAccent } from '@/src/utils/audio';
import { reconcileRemindersSilently } from '@/src/utils/expoNotificationsDriver';
import {
  formatClockTime, formatLongDate, formatNumber, formatShortDate, formatTime, resolveLocale, translate,
  type FormatPrefs, type InterfaceLocale, type TranslateParams,
} from './core';
import { DICTIONARIES } from './messages';
import type { MessageKey } from './messages/en';
import { mergePreferences, PREFERENCES_KEY, type Preferences } from './preferences';
import { deviceTimeZone } from './timezones';
import {
  applyConfirmed, markFields, patchFields, PreferenceSaveError, rollback, saveErrorKind, type FieldSeq,
} from './prefsSync';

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
  /** Show at once and save on the server when signed in. On failure the change is undone
   * and the promise rejects with a PreferenceSaveError saying why. */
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

/** When the learner CHOOSES an English variant, use its accent for audio. Only on that change:
 * loading preferences never overrides the separate pronunciation choice made on this device. */
async function accentForVariant(patch: Partial<Preferences>) {
  if (patch.english_variant === 'american') await setPreferredAccent('us');
  else if (patch.english_variant === 'british') await setPreferredAccent('uk');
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
  // What the server last confirmed, the latest request per field, and the displayed copy
  // (refs: read only inside callbacks).
  const confirmed = useRef<Preferences>(mergePreferences(null));
  const confirmedMinutes = useRef<number | null>(null);
  const shown = useRef<Preferences>(mergePreferences(null));
  const seq = useRef<FieldSeq>({});
  const lastId = useRef(0);
  const show = useCallback((p: Preferences) => { shown.current = p; setPrefs(p); }, []);

  useEffect(() => {
    storage.getJSON<Partial<Preferences>>(PREFERENCES_KEY).then((p) => {
      if (p) { const m = mergePreferences(shown.current, p); shown.current = m; confirmed.current = m; setPrefs(m); }
    }).catch(() => {});
  }, []);

  const userId = user?.user_id;
  const hadUser = React.useRef(false);
  useEffect(() => {
    if (!userId) {
      if (hadUser.current) {
        // Signed out: the next person on this device starts from defaults, not this user's settings.
        hadUser.current = false;
        // Appearance belongs to this device (light, dark or system), not to the account: keep it.
        const keep = { appearance: shown.current.appearance };
        const d = mergePreferences(null, keep);
        confirmed.current = d;
        confirmedMinutes.current = null;
        seq.current = {};
        show(d);
        setDailyMinutes(null);
        setNeeds(false);
        storage.removeItem(PREFERENCES_KEY).then(() => storage.setJSON(PREFERENCES_KEY, keep)).catch(() => {});
      }
      return;
    }
    hadUser.current = true;
    let alive = true;
    api<PrefsResponse>('/preferences', { timeoutMs: 15000 }).then((r) => {
      if (!alive) return;
      const p = mergePreferences(r.preferences);
      confirmed.current = p;
      confirmedMinutes.current = r.daily_minutes;
      // a change made while this was loading is still on its way: keep it on screen
      show(applyConfirmed(shown.current, p, seq.current, 0));
      setDailyMinutes(r.daily_minutes);
      setNeeds(r.needs_regional_setup);
      storage.setJSON(PREFERENCES_KEY, p).catch(() => {});
    }).catch(() => { /* offline: keep the device copy */ });
    return () => { alive = false; };
  }, [userId, show]);

  const update = useCallback(async (patch: Partial<Preferences>, minutes?: number) => {
    const id = ++lastId.current;
    const fields = patchFields(patch, minutes);
    seq.current = markFields(seq.current, fields, id);
    show(mergePreferences(shown.current, patch));
    if (minutes !== undefined) setDailyMinutes(minutes);
    void accentForVariant(patch);
    if (!userId) {
      confirmed.current = shown.current;
      await storage.setJSON(PREFERENCES_KEY, shown.current).catch(() => {});
      return;
    }
    const body: Record<string, unknown> = {};
    if (Object.keys(patch).length) body.preferences = patch;
    if (minutes !== undefined) body.daily_minutes = minutes;
    let r: PrefsResponse;
    try {
      r = await api<PrefsResponse>('/preferences', { method: 'PATCH', body, timeoutMs: 15000 });
    } catch (e) {
      // Not saved: show the last confirmed value again (unless a newer change is pending).
      show(rollback(shown.current, confirmed.current, fields, seq.current, id));
      if (minutes !== undefined && seq.current.daily_minutes === id) setDailyMinutes(confirmedMinutes.current);
      await storage.setJSON(PREFERENCES_KEY, shown.current).catch(() => {});
      const ae = e instanceof ApiError ? e : null;
      throw new PreferenceSaveError(saveErrorKind(ae), ae?.status ?? 0, ae?.message ?? 'save failed');
    }
    const saved = mergePreferences(r.preferences);
    confirmed.current = saved;
    confirmedMinutes.current = r.daily_minutes;
    show(applyConfirmed(shown.current, saved, seq.current, id));
    if ((seq.current.daily_minutes ?? 0) <= id) setDailyMinutes(r.daily_minutes);
    setNeeds(r.needs_regional_setup);
    await storage.setJSON(PREFERENCES_KEY, shown.current).catch(() => {});
  }, [userId, show]);

  const locale = resolveLocale(prefs.interface_locale, deviceLocales());
  const effectiveTimeZone = prefs.timezone_mode === 'manual' && prefs.timezone ? prefs.timezone : deviceTimeZone();

  // Keep on-device reminders aligned on launch, sign-out, preference sync, and timezone changes.
  // allowPermissionPrompt is ALWAYS false here so OS permission is only asked on explicit toggle.
  const { daily_reminder, review_reminder, streak_reminder, reminder_time } = prefs.notifications;
  useEffect(() => {
    void reconcileRemindersSilently({
      daily_reminder: Boolean(userId) && daily_reminder,
      review_reminder: Boolean(userId) && review_reminder,
      streak_reminder: Boolean(userId) && streak_reminder,
      reminder_time,
      timeZone: effectiveTimeZone ?? 'UTC',
    }).catch(() => {});
  }, [userId, daily_reminder, review_reminder, streak_reminder, reminder_time, effectiveTimeZone]);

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
