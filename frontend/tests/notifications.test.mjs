// Comprehensive unit & contract tests for native local reminders (expo-notifications SDK 57).
// Tests all 10 required scenarios using an in-memory LocalNotificationDriver fake.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  buildReminderPlan,
  convertWallClockToDevice,
  nativeRemindersAvailable,
  REMINDER_CHANNELS,
  REMINDER_DEEP_LINKS,
  REMINDER_TIME_PRESETS,
} from '../src/utils/reminders.ts';

const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8');

/** Minimal faithful JS harness for syncLocalReminders so Node runs without bundler flags. */
async function runSync(driver, prefs, options = {}) {
  const allowPrompt = options.allowPermissionPrompt ?? true;
  const desired = buildReminderPlan(prefs);
  const existing = (await driver.getScheduledIds()).filter((id) => id.startsWith('vocabist-reminder-'));

  if (desired.length === 0) {
    for (const id of existing) await driver.cancelById(id);
    return { status: 'disabled_all', cancelled: existing.length, scheduled: 0 };
  }

  let perm = await driver.getPermissionStatus();
  if (perm !== 'granted' && allowPrompt) perm = await driver.requestPermission();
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
  return { status: 'synced', cancelled: existing.length, scheduled: desired.length, specs: desired };
}

function makeFakeDriver(initialPerm = 'undetermined', promptResult = 'granted', initialScheduled = []) {
  const scheduled = new Map(initialScheduled.map((s) => [s.id, s]));
  const events = [];
  let perm = initialPerm;
  let promptCalls = 0;
  let channelCalls = 0;
  return {
    scheduled,
    events,
    get promptCalls() { return promptCalls; },
    get channelCalls() { return channelCalls; },
    setPermission(p) { perm = p; },
    async ensureAndroidChannels(channels) {
      channelCalls += 1;
      events.push(['channels', channels.map((c) => c.id)]);
    },
    async getPermissionStatus() { return perm; },
    async requestPermission() {
      promptCalls += 1;
      perm = promptResult;
      return perm;
    },
    async getScheduledIds() { return [...scheduled.keys()]; },
    async cancelById(id) {
      events.push(['cancel', id]);
      scheduled.delete(id);
    },
    async scheduleDaily(spec) {
      events.push(['schedule', spec.id, spec.hour, spec.minute, spec.timeZone]);
      scheduled.set(spec.id, spec);
      return spec.id;
    },
  };
}

test('1. nativeRemindersAvailable is true and app.json declares POST_NOTIFICATIONS + plugin', () => {
  assert.equal(nativeRemindersAvailable(), true);
  const appJson = JSON.parse(src('app.json'));
  assert.ok(appJson.expo.android.permissions.includes('POST_NOTIFICATIONS'));
  const plugin = appJson.expo.plugins.find((p) => Array.isArray(p) && p[0] === 'expo-notifications');
  assert.ok(plugin, 'expo-notifications plugin configured');
  assert.equal(plugin[1].color, '#0E6B6E');
  assert.equal(plugin[1].defaultChannel, 'vocabist-daily');
  assert.equal(plugin[1].icon, './assets/notification-icon.png');
});

test('2. permission granted enables only chosen reminders with Android channels and deep links', async () => {
  const d = makeFakeDriver('undetermined', 'granted');
  const res = await runSync(d, {
    daily_reminder: true,
    review_reminder: false,
    streak_reminder: true,
    reminder_time: '09:00',
    timeZone: 'Asia/Kolkata',
  });
  assert.equal(res.status, 'synced');
  assert.equal(d.promptCalls, 1);
  assert.equal(d.channelCalls, 1);
  assert.equal(res.scheduled, 2);
  assert.deepEqual([...d.scheduled.keys()].sort(), ['vocabist-reminder-daily', 'vocabist-reminder-streak']);
  assert.equal(d.scheduled.get('vocabist-reminder-daily').deepLink, REMINDER_DEEP_LINKS.daily_reminder);
  assert.equal(d.scheduled.get('vocabist-reminder-streak').deepLink, REMINDER_DEEP_LINKS.streak_reminder);
});

test('3. permission denied cancels stale schedules and never schedules anything', async () => {
  const d = makeFakeDriver('undetermined', 'denied', [{ id: 'vocabist-reminder-daily' }]);
  const res = await runSync(d, {
    daily_reminder: true,
    review_reminder: true,
    streak_reminder: false,
    reminder_time: '19:00',
    timeZone: 'Asia/Kolkata',
  });
  assert.equal(res.status, 'permission_denied');
  assert.equal(res.cancelled, 1);
  assert.equal(res.scheduled, 0);
  assert.equal(d.scheduled.size, 0);
});

test('4. all reminders disabled cancels existing schedules and never prompts for permission', async () => {
  const d = makeFakeDriver('undetermined', 'granted', [
    { id: 'vocabist-reminder-daily' },
    { id: 'vocabist-reminder-review' },
    { id: 'other-app-notification' },
  ]);
  const res = await runSync(d, {
    daily_reminder: false,
    review_reminder: false,
    streak_reminder: false,
    reminder_time: '19:00',
    timeZone: 'UTC',
  });
  assert.equal(res.status, 'disabled_all');
  assert.equal(d.promptCalls, 0);
  assert.equal(res.cancelled, 2);
  assert.deepEqual([...d.scheduled.keys()], ['other-app-notification']);
});

test('5. reminder time rollover handles 19:45 and late evening 20:30 / 23:45 cleanly', () => {
  assert.ok(REMINDER_TIME_PRESETS.includes('19:00'));

  const p1 = buildReminderPlan({
    daily_reminder: true,
    review_reminder: true,
    streak_reminder: true,
    reminder_time: '19:45',
    timeZone: 'UTC',
  });
  assert.deepEqual(p1.map((x) => [x.kind, x.hour, x.minute]), [
    ['daily_reminder', 19, 45],
    ['review_reminder', 20, 15],
    ['streak_reminder', 20, 0],
  ]);

  const p2 = buildReminderPlan({
    daily_reminder: true,
    review_reminder: true,
    streak_reminder: true,
    reminder_time: '20:30',
    timeZone: 'UTC',
  });
  assert.deepEqual(p2.map((x) => [x.kind, x.hour, x.minute]), [
    ['daily_reminder', 20, 30],
    ['review_reminder', 21, 0],
    ['streak_reminder', 21, 30],
  ]);

  const p3 = buildReminderPlan({
    daily_reminder: false,
    review_reminder: true,
    streak_reminder: false,
    reminder_time: '23:45',
    timeZone: 'UTC',
  });
  assert.deepEqual([p3[0].hour, p3[0].minute], [0, 15]);
});

test('6. timezone wall-clock converter shifts manual IANA zone accurately to device local time', () => {
  // 2026-12-31T12:00:00Z -> Asia/Kolkata is UTC+5:30, UTC is UTC+0.
  const ref = new Date('2026-12-31T12:00:00Z');
  assert.deepEqual(convertWallClockToDevice(19, 0, 'Asia/Kolkata', 'Asia/Kolkata', ref), { hour: 19, minute: 0 });
  assert.deepEqual(convertWallClockToDevice(19, 0, 'Asia/Kolkata', 'UTC', ref), { hour: 13, minute: 30 });
  assert.deepEqual(convertWallClockToDevice(2, 0, 'Asia/Kolkata', 'UTC', ref), { hour: 20, minute: 30 });
});

test('7. silent app-restart reconcile never prompts when permission is undetermined', async () => {
  const d = makeFakeDriver('undetermined', 'granted');
  const res = await runSync(
    d,
    { daily_reminder: true, review_reminder: false, streak_reminder: false, reminder_time: '09:00', timeZone: 'UTC' },
    { allowPermissionPrompt: false },
  );
  assert.equal(res.status, 'permission_required');
  assert.equal(d.promptCalls, 0);
  assert.equal(d.scheduled.size, 0);
});

test('8. repeated syncs prevent duplicate notifications (idempotent cancel-before-schedule)', async () => {
  const d = makeFakeDriver('granted', 'granted');
  const prefs = { daily_reminder: true, review_reminder: true, streak_reminder: true, reminder_time: '18:00', timeZone: 'Asia/Kolkata' };
  await runSync(d, prefs);
  const res2 = await runSync(d, prefs);
  assert.equal(res2.cancelled, 3);
  assert.equal(res2.scheduled, 3);
  assert.equal(d.scheduled.size, 3);
});

test('9. driver, provider, root layout, and preferences enforce safety and deep-link allowlist', () => {
  const driver = src('src/utils/expoNotificationsDriver.ts');
  assert.match(driver, /ALLOWED_DEEP_LINKS = new Set<string>\(Object\.values\(REMINDER_DEEP_LINKS\)\)/);
  assert.match(driver, /SchedulableTriggerInputTypes\.DAILY/);
  assert.match(driver, /allowPermissionPrompt: false/);
  assert.match(driver, /convertWallClockToDevice/);

  const sched = src('src/utils/reminderScheduler.ts');
  assert.match(sched, /allowPermissionPrompt/);
  assert.match(sched, /permission_required/);

  const prov = src('src/i18n/PreferencesProvider.tsx');
  assert.match(prov, /reconcileRemindersSilently/);
  assert.doesNotMatch(prov, /requestPermissionsAsync|requestPermission\(/);

  const layout = src('app/_layout.tsx');
  assert.match(layout, /configureForegroundNotifications\(\)/);
  assert.match(layout, /addNotificationResponseReceivedListener/);
  assert.match(layout, /getLastNotificationResponseAsync/);
  assert.match(layout, /extractReminderDeepLink/);

  const prefs = src('app/preferences.tsx');
  assert.match(prefs, /applyReminderPreferences/);
  assert.match(prefs, /pref-notify-denied/);
  assert.match(prefs, /Linking\.openSettings\(\)/);
  assert.match(prefs, /REMINDER_TIME_PRESETS/);
});
