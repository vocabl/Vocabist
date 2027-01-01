import { Platform } from 'react-native';
import * as Notifications from 'expo-notifications';
import {
  convertWallClockToDevice,
  REMINDER_DEEP_LINKS,
  type ReminderScheduleSpec,
} from '@/src/utils/reminders';
import {
  syncLocalReminders,
  type LocalNotificationDriver,
  type PermissionStatus,
  type ReminderPreferencesInput,
  type ReminderSyncResult,
} from '@/src/utils/reminderScheduler';
import { deviceTimeZone } from '@/src/i18n/timezones';

const ALLOWED_DEEP_LINKS = new Set<string>(Object.values(REMINDER_DEEP_LINKS));

let handlerConfigured = false;

export function isNativeNotificationsSupported(): boolean {
  return Platform.OS === 'android' || Platform.OS === 'ios';
}

/**
 * Show local reminders as banners/sound even when the app is open, without badge spam.
 * Safe no-op on web and idempotent across hot reloads.
 */
export function configureForegroundNotifications(): void {
  if (!isNativeNotificationsSupported() || handlerConfigured) return;
  handlerConfigured = true;
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldPlaySound: true,
      shouldSetBadge: false,
      shouldShowBanner: true,
      shouldShowList: true,
    }),
  });
}

function mapPermission(res: Notifications.NotificationPermissionsStatus): PermissionStatus {
  if (res.granted) return 'granted';
  if (res.status === 'denied' && !res.canAskAgain) return 'denied';
  if (res.status === 'denied') return 'denied';
  return 'undetermined';
}

/** Extract and allowlist-validate a Vocabist deep link from a tapped notification response. */
export function extractReminderDeepLink(
  response: Notifications.NotificationResponse | null | undefined,
): string | null {
  const raw = response?.notification?.request?.content?.data?.deepLink;
  if (typeof raw !== 'string') return null;
  return ALLOWED_DEEP_LINKS.has(raw) ? raw : null;
}

export function createExpoNotificationsDriver(): LocalNotificationDriver {
  return {
    async ensureAndroidChannels(channels) {
      if (Platform.OS !== 'android') return;
      for (const ch of channels) {
        await Notifications.setNotificationChannelAsync(ch.id, {
          name: ch.name,
          description: ch.description,
          importance: Notifications.AndroidImportance.DEFAULT,
          lightColor: '#0E6B6E',
          sound: 'default',
        });
      }
    },
    async getPermissionStatus() {
      const res = await Notifications.getPermissionsAsync();
      return mapPermission(res);
    },
    async requestPermission() {
      const res = await Notifications.requestPermissionsAsync();
      return mapPermission(res);
    },
    async getScheduledIds() {
      const list = await Notifications.getAllScheduledNotificationsAsync();
      return list.map((item) => item.identifier);
    },
    async cancelById(id) {
      await Notifications.cancelScheduledNotificationAsync(id);
    },
    async scheduleDaily(spec: ReminderScheduleSpec) {
      const deviceTz = deviceTimeZone() ?? spec.timeZone;
      const { hour, minute } = convertWallClockToDevice(
        spec.hour,
        spec.minute,
        spec.timeZone,
        deviceTz,
      );
      return Notifications.scheduleNotificationAsync({
        identifier: spec.id,
        content: {
          title: spec.title,
          body: spec.body,
          sound: 'default',
          data: {
            deepLink: spec.deepLink,
            kind: spec.kind,
            reminderId: spec.id,
            timeZone: spec.timeZone,
          },
        },
        trigger: {
          type: Notifications.SchedulableTriggerInputTypes.DAILY,
          channelId: spec.channelId,
          hour,
          minute,
        },
      });
    },
  };
}

/**
 * Reconcile scheduled reminders from user action (may prompt for OS permission when enabling).
 */
export async function applyReminderPreferences(
  prefs: ReminderPreferencesInput,
): Promise<ReminderSyncResult | { status: 'unsupported' }> {
  if (!isNativeNotificationsSupported()) return { status: 'unsupported' };
  configureForegroundNotifications();
  return syncLocalReminders(createExpoNotificationsDriver(), prefs, {
    allowPermissionPrompt: true,
  });
}

/**
 * Silent reconciliation on startup, sign-out, preference sync, or timezone change.
 * Never triggers an OS permission dialog.
 */
export async function reconcileRemindersSilently(
  prefs: ReminderPreferencesInput,
): Promise<ReminderSyncResult | { status: 'unsupported' }> {
  if (!isNativeNotificationsSupported()) return { status: 'unsupported' };
  configureForegroundNotifications();
  return syncLocalReminders(createExpoNotificationsDriver(), prefs, {
    allowPermissionPrompt: false,
  });
}
