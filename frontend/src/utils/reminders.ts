// Study reminder planning, Android channel definitions, and timezone helpers (pure; no RN imports).
// Native OS delivery is handled by src/utils/expoNotificationsDriver.ts using `expo-notifications`
// (~57.0.26) and android.permission.POST_NOTIFICATIONS.

export type ReminderKind = 'daily_reminder' | 'review_reminder' | 'streak_reminder';

export type ReminderScheduleSpec = {
  id: string;
  kind: ReminderKind;
  channelId: string;
  title: string;
  body: string;
  hour: number;
  minute: number;
  timeZone: string;
  deepLink: string;
};

export const REMINDER_CHANNELS = [
  { id: 'vocabist-daily', name: 'Daily practice', description: 'Your daily vocabulary session reminder.' },
  { id: 'vocabist-reviews', name: 'Reviews due', description: 'FSRS-6 spaced review reminders.' },
  { id: 'vocabist-streaks', name: 'Streak check-in', description: 'Gentle evening nudge to protect your streak.' },
] as const;

export const REMINDER_TIME_PRESETS = ['07:30', '09:00', '12:30', '18:00', '19:00', '20:30', '21:30'] as const;

export const REMINDER_DEEP_LINKS: Record<ReminderKind, string> = {
  daily_reminder: '/plan',
  review_reminder: '/review',
  streak_reminder: '/(tabs)/home',
};

/** Parse "HH:MM" safely into hour (0-23) and minute (0-59); defaults to 19:00. */
export function parseReminderTime(raw: string | null | undefined): { hour: number; minute: number } {
  const m = String(raw || '').trim().match(/^(\d{1,2}):(\d{2})$/);
  if (!m) return { hour: 19, minute: 0 };
  const hour = Number(m[1]);
  const minute = Number(m[2]);
  if (!Number.isInteger(hour) || !Number.isInteger(minute) || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return { hour: 19, minute: 0 };
  }
  return { hour, minute };
}

/**
 * Current UTC offset in minutes for an IANA timezone at `refDate` (e.g., Asia/Kolkata -> +330).
 * Returns null if the timezone is invalid or unsupported by Intl.
 */
function zoneOffsetMinutes(timeZone: string, refDate: Date): number | null {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      hour12: false,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }).formatToParts(refDate);
    const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? NaN);
    const y = get('year');
    const mo = get('month');
    const d = get('day');
    const h = get('hour') % 24;
    const mi = get('minute');
    const s = get('second');
    if ([y, mo, d, h, mi, s].some((n) => Number.isNaN(n))) return null;
    const asUtc = Date.UTC(y, mo - 1, d, h, mi, s);
    return Math.round((asUtc - refDate.getTime()) / 60_000);
  } catch {
    return null;
  }
}

/**
 * Convert a wall-clock hour/minute in `targetTimeZone` to the equivalent local wall-clock
 * hour/minute in `deviceTimeZone` so Android's local DailyTriggerInput honors manual timezones.
 */
export function convertWallClockToDevice(
  hour: number,
  minute: number,
  targetTimeZone: string,
  deviceTimeZone: string,
  refDate: Date = new Date(),
): { hour: number; minute: number } {
  if (!targetTimeZone || !deviceTimeZone || targetTimeZone === deviceTimeZone) {
    return { hour, minute };
  }
  const targetOff = zoneOffsetMinutes(targetTimeZone, refDate);
  const deviceOff = zoneOffsetMinutes(deviceTimeZone, refDate);
  if (targetOff === null || deviceOff === null) return { hour, minute };
  const shifted = ((hour * 60 + minute + (deviceOff - targetOff)) % 1440 + 1440) % 1440;
  return { hour: Math.floor(shifted / 60), minute: shifted % 60 };
}

/**
 * Compute deterministic, deduplicated reminder schedule entries for enabled preferences.
 * Never schedules a disabled reminder, handles hour rollover cleanly, and carries the effective timezone.
 */
export function buildReminderPlan(opts: {
  daily_reminder: boolean;
  review_reminder: boolean;
  streak_reminder: boolean;
  reminder_time?: string | null;
  timeZone: string;
}): ReminderScheduleSpec[] {
  const { hour, minute } = parseReminderTime(opts.reminder_time);
  const tz = opts.timeZone || 'UTC';
  const out: ReminderScheduleSpec[] = [];

  if (opts.daily_reminder) {
    out.push({
      id: 'vocabist-reminder-daily',
      kind: 'daily_reminder',
      channelId: 'vocabist-daily',
      title: 'Time for a quick word session',
      body: "Today's Vocabist plan is ready whenever you are.",
      hour,
      minute,
      timeZone: tz,
      deepLink: REMINDER_DEEP_LINKS.daily_reminder,
    });
  }
  if (opts.review_reminder) {
    const reviewTotal = (hour * 60 + minute + 30) % (24 * 60);
    out.push({
      id: 'vocabist-reminder-review',
      kind: 'review_reminder',
      channelId: 'vocabist-reviews',
      title: 'Words ready to review',
      body: 'A short Smart Review keeps new vocabulary fresh.',
      hour: Math.floor(reviewTotal / 60),
      minute: reviewTotal % 60,
      timeZone: tz,
      deepLink: REMINDER_DEEP_LINKS.review_reminder,
    });
  }
  if (opts.streak_reminder) {
    const streakTotal = hour < 20 ? 20 * 60 : Math.min(23 * 60 + 30, hour * 60 + minute + 60);
    out.push({
      id: 'vocabist-reminder-streak',
      kind: 'streak_reminder',
      channelId: 'vocabist-streaks',
      title: 'Keep your streak going',
      body: 'Practise one short round before the day ends.',
      hour: Math.floor(streakTotal / 60),
      minute: streakTotal % 60,
      timeZone: tz,
      deepLink: REMINDER_DEEP_LINKS.streak_reminder,
    });
  }
  return out;
}

/** True in this SDK-57 build where `expo-notifications` is installed and configured in app.json. */
export function nativeRemindersAvailable(): boolean {
  return true;
}
