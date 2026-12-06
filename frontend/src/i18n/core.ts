/**
 * Localisation core: locale resolution, translation with fallback and plurals, and
 * Intl-based date/time/number/currency formatting. No React Native imports, so the
 * Node tests (tests/i18n.test.mjs) exercise it directly.
 *
 * Interface language (menus, instructions) is separate from the learning language
 * (always English here) and from the explanation language (meanings), and from the
 * English variant. Nothing in this file translates vocabulary.
 */
import type { Messages } from './messages/en';

export type InterfaceLocale = 'en' | 'es' | 'fr' | 'de' | 'pt' | 'it' | 'nl' | 'pl' | 'hi';
export type TimeFormat = 'auto' | '12h' | '24h';
export type DateFormat = 'auto' | 'dmy' | 'mdy' | 'ymd';
export type WeekStart = 'auto' | 'monday' | 'sunday' | 'saturday';

export const FALLBACK_LOCALE: InterfaceLocale = 'en';

export type LocaleInfo = { code: InterfaceLocale; englishName: string; nativeName: string };

export const INTERFACE_LOCALES: LocaleInfo[] = [
  { code: 'en', englishName: 'English', nativeName: 'English' },
  { code: 'es', englishName: 'Spanish', nativeName: 'Español' },
  { code: 'fr', englishName: 'French', nativeName: 'Français' },
  { code: 'de', englishName: 'German', nativeName: 'Deutsch' },
  { code: 'pt', englishName: 'Portuguese', nativeName: 'Português' },
  { code: 'it', englishName: 'Italian', nativeName: 'Italiano' },
  { code: 'nl', englishName: 'Dutch', nativeName: 'Nederlands' },
  { code: 'pl', englishName: 'Polish', nativeName: 'Polski' },
  { code: 'hi', englishName: 'Hindi', nativeName: 'हिन्दी' },
];

/** Explanation languages offered (the server's /translate handles these). 'en' = no translation. */
export const EXPLANATION_LANGUAGES: { code: string; englishName: string; nativeName: string }[] = [
  { code: 'en', englishName: 'English', nativeName: 'English' },
  { code: 'es', englishName: 'Spanish', nativeName: 'Español' },
  { code: 'fr', englishName: 'French', nativeName: 'Français' },
  { code: 'de', englishName: 'German', nativeName: 'Deutsch' },
  { code: 'pt', englishName: 'Portuguese', nativeName: 'Português' },
  { code: 'it', englishName: 'Italian', nativeName: 'Italiano' },
  { code: 'nl', englishName: 'Dutch', nativeName: 'Nederlands' },
  { code: 'pl', englishName: 'Polish', nativeName: 'Polski' },
  { code: 'hi', englishName: 'Hindi', nativeName: 'हिन्दी' },
  { code: 'ja', englishName: 'Japanese', nativeName: '日本語' },
  { code: 'zh', englishName: 'Chinese', nativeName: '中文' },
  { code: 'ar', englishName: 'Arabic', nativeName: 'العربية' },
];

export type Dictionaries = Partial<Record<InterfaceLocale, Partial<Messages>>> & { en: Messages };

export function isInterfaceLocale(v: unknown): v is InterfaceLocale {
  return typeof v === 'string' && INTERFACE_LOCALES.some((l) => l.code === v);
}

/** The interface locale to use: the user's choice, else the first supported device locale, else English. */
export function resolveLocale(preferred: string | null | undefined, deviceLocales: readonly string[] = []): InterfaceLocale {
  for (const tag of [preferred, ...deviceLocales]) {
    if (!tag) continue;
    const base = tag.toLowerCase().split(/[-_]/)[0];
    if (isInterfaceLocale(base)) return base;
  }
  return FALLBACK_LOCALE;
}

/** Share of English keys a dictionary translates (0..1). Shown to users as "partial". */
export function coverage(dicts: Dictionaries, locale: InterfaceLocale): number {
  const keys = Object.keys(dicts.en);
  if (locale === 'en') return 1;
  const d = dicts[locale] ?? {};
  return keys.filter((k) => (d as Record<string, unknown>)[k] !== undefined).length / keys.length;
}

/**
 * App-wide status shown to users. Only English covers every screen; every other language
 * translates onboarding and Preferences (some only onboarding), so all of them are
 * "partial" in the app, whatever their dictionary coverage.
 */
export function appTranslationStatus(locale: InterfaceLocale): 'complete' | 'partial' {
  return locale === 'en' ? 'complete' : 'partial';
}

// ---- plurals -----------------------------------------------------------------

type PluralCategory = 'zero' | 'one' | 'two' | 'few' | 'many' | 'other';

export function pluralCategory(locale: string, n: number): PluralCategory {
  try {
    if (typeof Intl !== 'undefined' && typeof Intl.PluralRules === 'function') {
      return new Intl.PluralRules(locale).select(n) as PluralCategory;
    }
  } catch {
    /* engine without PluralRules: fall through */
  }
  return n === 1 ? 'one' : 'other';
}

// ---- translation ---------------------------------------------------------------

export type TranslateParams = Record<string, string | number>;

/**
 * Translate `key`. Values may be a string or a plural map ({ one, few, many, other });
 * `{count}` selects the plural form. Missing keys fall back to English; a key missing in
 * English returns the key itself (visible in development, never crashes).
 */
export function translate(dicts: Dictionaries, locale: InterfaceLocale, key: keyof Messages | string,
  params?: TranslateParams): string {
  const pick = (loc: InterfaceLocale) => (dicts[loc] as Record<string, unknown> | undefined)?.[key as string];
  let raw = pick(locale);
  let used: InterfaceLocale = locale;
  if (raw === undefined) {
    raw = pick(FALLBACK_LOCALE);
    used = FALLBACK_LOCALE;
  }
  if (raw === undefined) return String(key);
  let text: string;
  if (typeof raw === 'string') {
    text = raw;
  } else if (raw && typeof raw === 'object') {
    const forms = raw as Record<string, string>;
    const n = Number(params?.count ?? 0);
    text = forms[pluralCategory(used, n)] ?? forms.other ?? '';
  } else {
    return String(key);
  }
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (m, name: string) => (params[name] !== undefined ? formatParam(params[name], used) : m));
}

function formatParam(v: string | number, locale: string): string {
  return typeof v === 'number' ? formatNumber(v, locale) : v;
}

// ---- formatting ------------------------------------------------------------------

export type FormatPrefs = {
  locale: string;
  timeFormat?: TimeFormat;
  dateFormat?: DateFormat;
  timeZone?: string | null;
};

function hour12(timeFormat: TimeFormat | undefined): boolean | undefined {
  if (timeFormat === '12h') return true;
  if (timeFormat === '24h') return false;
  return undefined; // 'auto': the locale decides
}

function safeZone(timeZone: string | null | undefined): string | undefined {
  if (!timeZone) return undefined;
  try {
    new Intl.DateTimeFormat('en', { timeZone }).format(0);
    return timeZone;
  } catch {
    return undefined;
  }
}

export function formatTime(d: Date, p: FormatPrefs): string {
  try {
    // 24-hour times are shown with two-digit hours (07:30), as is conventional.
    const opts: Intl.DateTimeFormatOptions = p.timeFormat === '24h'
      ? { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }
      : { hour: 'numeric', minute: '2-digit', hour12: hour12(p.timeFormat) };
    return new Intl.DateTimeFormat(p.locale, { ...opts, timeZone: safeZone(p.timeZone) }).format(d);
  } catch {
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }
}

/** "HH:MM" (24-hour, as stored) shown in the user's time format. */
export function formatClockTime(hhmm: string, p: FormatPrefs): string {
  const m = /^(\d{2}):(\d{2})$/.exec(hhmm);
  if (!m) return hhmm;
  const d = new Date(Date.UTC(2026, 0, 1, Number(m[1]), Number(m[2])));
  return formatTime(d, { ...p, timeZone: 'UTC' });
}

/** Long, readable date ("Sunday, 6 December" / "Sunday, December 6"), localised by Intl. */
export function formatLongDate(d: Date, p: FormatPrefs, opts: Intl.DateTimeFormatOptions = { weekday: 'long', day: 'numeric', month: 'long' }): string {
  try {
    return new Intl.DateTimeFormat(p.locale, { ...opts, timeZone: safeZone(p.timeZone) }).format(d);
  } catch {
    return d.toDateString();
  }
}

/** Numeric date following the user's date format; 'auto' lets the locale decide. */
export function formatShortDate(d: Date, p: FormatPrefs): string {
  const tz = safeZone(p.timeZone);
  if (!p.dateFormat || p.dateFormat === 'auto') {
    try {
      return new Intl.DateTimeFormat(p.locale, { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: tz }).format(d);
    } catch {
      return d.toISOString().slice(0, 10);
    }
  }
  let parts: Record<string, string> = {};
  try {
    for (const x of new Intl.DateTimeFormat('en-GB', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: tz }).formatToParts(d)) {
      parts[x.type] = x.value;
    }
  } catch {
    const iso = d.toISOString();
    parts = { year: iso.slice(0, 4), month: iso.slice(5, 7), day: iso.slice(8, 10) };
  }
  const { day, month, year } = parts;
  if (p.dateFormat === 'dmy') return `${day}/${month}/${year}`;
  if (p.dateFormat === 'mdy') return `${month}/${day}/${year}`;
  return `${year}-${month}-${day}`;
}

export function formatNumber(n: number, locale: string, opts?: Intl.NumberFormatOptions): string {
  try {
    return new Intl.NumberFormat(locale, opts).format(n);
  } catch {
    return String(n);
  }
}

/** Prices: always from an ISO 4217 code supplied by the server/store, never assumed from the country. */
export function formatCurrency(amount: number, currency: string, locale: string): string {
  try {
    return new Intl.NumberFormat(locale, { style: 'currency', currency }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${currency}`;
  }
}

/** 0 = Sunday ... 6 = Saturday. 'auto' uses Intl.Locale weekInfo when the engine has it. */
export function firstDayOfWeek(weekStart: WeekStart, region: string | null | undefined, locale: string): number {
  if (weekStart === 'monday') return 1;
  if (weekStart === 'sunday') return 0;
  if (weekStart === 'saturday') return 6;
  try {
    const L = (Intl as unknown as { Locale?: new (t: string) => { weekInfo?: { firstDay: number }; getWeekInfo?: () => { firstDay: number } } }).Locale;
    if (L) {
      const loc = new L(region ? `${locale.split('-')[0]}-${region}` : locale);
      const info = loc.getWeekInfo?.() ?? loc.weekInfo;
      if (info?.firstDay) return info.firstDay % 7;
    }
  } catch {
    /* fall back below */
  }
  return 1; // ISO 8601: Monday
}
