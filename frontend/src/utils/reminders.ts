// Study reminder planning, Android channel definitions, and schedule helpers (pure).
// Native OS delivery requires adding `expo-notifications` + rebuilding Android APK with
// android.permission.POST_NOTIFICATIONS. Until that native module is linked, the UI must
// honestly keep toggles disabled rather than pretending background reminders will fire.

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
 * Compute deterministic, deduplicated reminder schedule entries for enabled preferences.
 * Never schedules a disabled reminder, and always uses the learner's effective timezone.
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
    out.push({
      id: 'vocabist-reminder-review',
      kind: 'review_reminder',
      channelId: 'vocabist-reviews',
      title: 'Words ready to review',
      body: 'A short Smart Review keeps new vocabulary fresh.',
      hour,
      minute: (minute + 30) % 60,
      timeZone: tz,
      deepLink: REMINDER_DEEP_LINKS.review_reminder,
    });
  }
  if (opts.streak_reminder) {
    out.push({
      id: 'vocabist-reminder-streak',
      kind: 'streak_reminder',
      channelId: 'vocabist-streaks',
      title: 'Keep your streak going',
      body: 'Practise one short round before the day ends.',
      hour: Math.max(hour, 20),
      minute: 0,
      timeZone: tz,
      deepLink: REMINDER_DEEP_LINKS.streak_reminder,
    });
  }
  return out;
}

/** Honest capability check: true only when expo-notifications is actually linked in the binary. */
export function nativeRemindersAvailable(): boolean {
  return false;
}
