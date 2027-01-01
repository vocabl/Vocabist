// Pure local-reminder reconciler & adapter contract.
// Concrete native implementation lives in src/utils/expoNotificationsDriver.ts.

import { buildReminderPlan, REMINDER_CHANNELS, type ReminderScheduleSpec } from './reminders';

export type PermissionStatus = 'granted' | 'denied' | 'undetermined';

/** Minimal driver interface matching expo-notifications for local-only reminders. */
export interface LocalNotificationDriver {
  ensureAndroidChannels(channels: typeof REMINDER_CHANNELS): Promise<void>;
  getPermissionStatus(): Promise<PermissionStatus>;
  requestPermission(): Promise<PermissionStatus>;
  getScheduledIds(): Promise<string[]>;
  cancelById(id: string): Promise<void>;
  scheduleDaily(spec: ReminderScheduleSpec): Promise<string>;
}

export type ReminderPreferencesInput = {
  daily_reminder: boolean;
  review_reminder: boolean;
  streak_reminder: boolean;
  reminder_time?: string | null;
  timeZone: string;
};

export type ReminderSyncOptions = {
  /** Only true when the learner actively enables a reminder in Preferences. */
  allowPermissionPrompt?: boolean;
};

export type ReminderSyncResult =
  | { status: 'disabled_all'; cancelled: number; scheduled: 0 }
  | { status: 'permission_denied'; cancelled: number; scheduled: 0 }
  | { status: 'permission_required'; cancelled: number; scheduled: 0 }
  | { status: 'synced'; cancelled: number; scheduled: number; specs: ReminderScheduleSpec[] };

export const VOCABIST_REMINDER_PREFIX = 'vocabist-reminder-';

/**
 * Safe, idempotent local reminder reconciler:
 * 1. Never requests OS notification permission when all reminders are off.
 * 2. Never requests OS notification permission during background/restart reconciliation.
 * 3. Cancels stale/disabled Vocabist reminders cleanly before rescheduling (no duplicates).
 * 4. Respects permission denial honestly without scheduling anything.
 * 5. Configures Android channels before scheduling.
 */
export async function syncLocalReminders(
  driver: LocalNotificationDriver,
  prefs: ReminderPreferencesInput,
  options: ReminderSyncOptions = {},
): Promise<ReminderSyncResult> {
  const allowPrompt = options.allowPermissionPrompt ?? true;
  const desired = buildReminderPlan(prefs);
  const existing = (await driver.getScheduledIds()).filter((id) => id.startsWith(VOCABIST_REMINDER_PREFIX));

  if (desired.length === 0) {
    for (const id of existing) await driver.cancelById(id);
    return { status: 'disabled_all', cancelled: existing.length, scheduled: 0 };
  }

  let perm = await driver.getPermissionStatus();
  if (perm !== 'granted' && allowPrompt) {
    perm = await driver.requestPermission();
  }
  if (perm !== 'granted') {
    for (const id of existing) await driver.cancelById(id);
    return {
      status: perm === 'undetermined' ? 'permission_required' : 'permission_denied',
      cancelled: existing.length,
      scheduled: 0,
    };
  }

  await driver.ensureAndroidChannels(REMINDER_CHANNELS);

  for (const id of existing) await driver.cancelById(id);
  for (const spec of desired) await driver.scheduleDaily(spec);

  return {
    status: 'synced',
    cancelled: existing.length,
    scheduled: desired.length,
    specs: desired,
  };
}
