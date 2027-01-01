import React, { useCallback, useState } from 'react';
import { View, Pressable, Switch, Linking, Platform } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { Screen } from '@/src/components/Screen';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { APPEARANCE_OPTIONS } from '@/src/utils/appearance';
import { Icon } from '@/src/components/Icon';
import { SectionHeader } from '@/src/components/SectionHeader';
import { SearchPicker, type PickerSection } from '@/src/components/SearchPicker';
import { InlineNotice } from '@/src/components/InlineNotice';
import { tabHref } from '@/src/navigation';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { appTranslationStatus, EXPLANATION_LANGUAGES, formatShortDate, INTERFACE_LOCALES, type DateFormat } from '@/src/i18n/core';
import type { MessageKey } from '@/src/i18n/messages/en';
import { countryName, flagEmoji, popularCountries, searchCountries, sortedCountries } from '@/src/i18n/countries';
import { allTimeZones, deviceTimeZone, searchTimeZones, zoneLabel } from '@/src/i18n/timezones';
import { dailyMinuteOptions, ENGLISH_VARIANTS, LEARNING_GOALS, type NotificationPrefs, type Preferences } from '@/src/i18n/preferences';
import { PreferenceSaveError } from '@/src/i18n/prefsSync';
import { saveErrorKey } from '@/src/i18n/prefsMessages';
import { preferenceSection } from '@/src/utils/settings';
import { REMINDER_TIME_PRESETS, type ReminderKind } from '@/src/utils/reminders';
import { applyReminderPreferences, isNativeNotificationsSupported } from '@/src/utils/expoNotificationsDriver';

const SAMPLE_DATE = new Date(Date.UTC(2026, 11, 31, 12));

/**
 * Preferences. `?section=region|appearance|notifications` shows one part (the Settings
 * destinations on Profile); without it every preference is shown, as before. Every change is shown at once and saved on the server; if the server does not
 * confirm it, the previous value comes back and a notice says why, with "Try again". Nothing here
 * touches progress, streaks, saved words or plans. `?setup=1` shows only the regional part
 * (the light confirmation offered to existing users).
 */
export default function PreferencesScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const { setup, section: sectionParam } = useLocalSearchParams<{ setup?: string; section?: string }>();
  const setupMode = setup === '1';
  const section = setupMode ? null : preferenceSection(sectionParam);
  const { prefs, dailyMinutes, locale, t, fmt, update, effectiveTimeZone } = usePreferences();
  const [picker, setPicker] = useState<'country' | 'explanation' | 'timezone' | null>(null);

  // The last change the server did not save, so "Try again" can send it again.
  const [failed, setFailed] = useState<{ patch: Partial<Preferences>; minutes?: number; message: string } | null>(null);
  const save = useCallback(async (patch: Partial<Preferences>, minutes?: number) => {
    setFailed(null);
    try {
      await update(patch, minutes);
      return true;
    } catch (e) {
      const err = e instanceof PreferenceSaveError ? e : null;
      setFailed({ patch, minutes, message: t(saveErrorKey(err?.kind), { detail: err?.message ?? '' }) });
      return false;
    }
  }, [update, t]);

  const countrySections = useCallback((q: string): PickerSection[] => {
    const row = (c: { code: string; name: string }) => ({ key: c.code, label: c.name, sublabel: c.code, leading: flagEmoji(c.code) });
    if (q.trim()) return [{ title: '', data: searchCountries(q, locale).map(row) }];
    return [{ title: t('country.popular'), data: popularCountries(locale).map(row) },
      { title: t('country.all'), data: sortedCountries(locale).map(row) }];
  }, [locale, t]);
  const explanationSections = useCallback((q: string): PickerSection[] => {
    const ql = q.trim().toLowerCase();
    return [{ title: '', data: EXPLANATION_LANGUAGES
      .filter((l) => !ql || l.englishName.toLowerCase().includes(ql) || l.nativeName.toLowerCase().includes(ql))
      .map((l) => ({ key: l.code, label: l.nativeName, sublabel: l.englishName })) }];
  }, []);
  const zoneSections = useCallback((q: string): PickerSection[] => {
    const zones = searchTimeZones(q, allTimeZones()).slice(0, 400);
    return [{ title: '', data: zones.map((z) => ({ key: z, label: zoneLabel(z), sublabel: z })) }];
  }, []);

  const device = deviceTimeZone();
  const zoneShown = effectiveTimeZone ?? 'UTC';
  const updated = prefs.timezone_updated_at ? new Date(prefs.timezone_updated_at) : null;

  const regional = (
    <View>
      <SectionHeader title={t('prefs.regional')} />
      <Row testID="pref-country" icon="map-marker-outline" label={t('prefs.country')}
        value={prefs.country_code ? `${flagEmoji(prefs.country_code)}  ${countryName(prefs.country_code, locale)}` : t('common.notSet')}
        onPress={() => setPicker('country')} />

      <AppText variant="label" style={styles.label}>{t('prefs.english')}</AppText>
      <View style={styles.chips}>
        {ENGLISH_VARIANTS.map((v) => (
          <Chip key={v} label={t(`english.${v}` as MessageKey)} selected={prefs.english_variant === v}
            onPress={() => save({ english_variant: v })} testID={`pref-english-${v}`} />
        ))}
      </View>
      <AppText variant="caption" color={colors.muted} style={styles.hint}>{t(`english.${prefs.english_variant}Desc` as MessageKey)}</AppText>
      <AppText variant="caption" color={colors.muted} style={styles.hint}>{t('prefs.accentNote')}</AppText>

      <AppText variant="label" style={styles.label}>{t('prefs.interface')}</AppText>
      <View style={styles.chips}>
        {INTERFACE_LOCALES.map((l) => (
          <Chip key={l.code} label={appTranslationStatus(l.code) === 'partial' ? `${l.nativeName} · ${t('language.partial')}` : l.nativeName}
            selected={prefs.interface_locale === l.code} onPress={() => save({ interface_locale: l.code })} testID={`pref-locale-${l.code}`} />
        ))}
      </View>

      <Row testID="pref-explanation" icon="translate" label={t('prefs.explanation')}
        value={EXPLANATION_LANGUAGES.find((l) => l.code === prefs.explanation_language)?.nativeName ?? 'English'}
        onPress={() => setPicker('explanation')} />
      <AppText variant="caption" color={colors.muted} style={styles.hint}>{t('prefs.translationNote')}</AppText>

      <AppText variant="label" style={styles.label}>{t('prefs.timezone')}</AppText>
      <View style={styles.card} testID="pref-timezone">
        <View style={styles.switchRow}>
          <AppText variant="body" style={{ flex: 1 }}>{t('prefs.timezoneDevice')}</AppText>
          <Switch
            testID="pref-timezone-device"
            value={prefs.timezone_mode === 'device'}
            onValueChange={(v) => { void (v
              ? save({ timezone_mode: 'device', timezone: device ?? prefs.timezone })
              : save({ timezone_mode: 'manual', timezone: prefs.timezone ?? device ?? 'UTC' })); }}
            trackColor={{ true: colors.brand, false: colors.borderStrong }}
          />
        </View>
        <AppText variant="bodyStrong" style={{ marginTop: 10 }}>{t('prefs.timezoneCurrent', { zone: zoneLabel(zoneShown) })}</AppText>
        {updated ? <AppText variant="caption" color={colors.muted}>{t('prefs.timezoneUpdated', { date: `${fmt.shortDate(updated)} ${fmt.time(updated)}` })}</AppText> : null}
        {prefs.timezone_mode === 'manual' ? (
          <Pressable onPress={() => setPicker('timezone')} style={styles.inlineLink} accessibilityRole="button" testID="pref-timezone-choose">
            <AppText variant="label" color={colors.brand}>{t('prefs.timezoneManual')}</AppText>
          </Pressable>
        ) : null}
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>{t('prefs.timezoneHint')}</AppText>
      </View>
    </View>
  );

  const appearance = (
    <>
      {/* Light, dark or the phone's setting. Applied at once (every screen reads the theme),
          kept on this device and in the account (PATCH /preferences). */}
      <AppText variant="label" style={styles.label}>{t('prefs.appearance')}</AppText>
      <View style={styles.chips} testID="pref-appearance" accessibilityRole="radiogroup">
        {APPEARANCE_OPTIONS.map((a) => (
          <Chip key={a} label={t(`appearance.${a}` as MessageKey)} selected={prefs.appearance === a}
            onPress={() => { if (prefs.appearance !== a) void save({ appearance: a }); }}
            accessibilityLabel={t(`appearance.${a}` as MessageKey)} testID={`pref-appearance-${a}`} />
        ))}
      </View>
      <AppText variant="caption" color={colors.muted} style={styles.hint} testID="pref-appearance-note">{t('prefs.appearanceChoice')}</AppText>
    </>
  );

  const formats = (
    <>
      <AppText variant="label" style={styles.label}>{t('prefs.timeFormat')}</AppText>
      <View style={styles.chips}>
        {(['auto', '12h', '24h'] as const).map((f) => (
          <Chip key={f} label={`${t(`time.${f}` as MessageKey)} · ${fmtTimeSample(f)}`} selected={prefs.time_format === f}
            onPress={() => save({ time_format: f })} testID={`pref-time-${f}`} />
        ))}
      </View>

      <AppText variant="label" style={styles.label}>{t('prefs.dateFormat')}</AppText>
      <View style={styles.chips}>
        {(['auto', 'dmy', 'mdy', 'ymd'] as DateFormat[]).map((f) => (
          <Chip key={f} label={f === 'auto' ? `${t('date.auto')} · ${formatShortDate(SAMPLE_DATE, { locale, dateFormat: 'auto', timeZone: 'UTC' })}`
            : formatShortDate(SAMPLE_DATE, { locale, dateFormat: f, timeZone: 'UTC' })}
            selected={prefs.date_format === f} onPress={() => save({ date_format: f })} testID={`pref-date-${f}`} />
        ))}
      </View>
      <AppText variant="caption" color={colors.muted} style={styles.hint} testID="pref-date-note">{t('prefs.dateFormatNote')}</AppText>

      {/* Week start is not offered until a weekly view uses it (src/i18n/core.ts firstDayOfWeek has no caller). */}
    </>
  );

  const nativeNotifySupported = isNativeNotificationsSupported();
  const [notifyBusy, setNotifyBusy] = useState(false);
  const [notifyDenied, setNotifyDenied] = useState(prefs.notifications.permission === 'denied');
  const notifyPrefs = prefs.notifications;
  const activeReminderCount = [
    notifyPrefs.daily_reminder,
    notifyPrefs.review_reminder,
    notifyPrefs.streak_reminder,
  ].filter(Boolean).length;

  const updateReminders = useCallback(async (patch: Partial<NotificationPrefs>) => {
    if (!nativeNotifySupported || notifyBusy) return;
    setNotifyBusy(true);
    setNotifyDenied(false);
    try {
      const next: NotificationPrefs = { ...notifyPrefs, ...patch };
      const res = await applyReminderPreferences({
        daily_reminder: next.daily_reminder,
        review_reminder: next.review_reminder,
        streak_reminder: next.streak_reminder,
        reminder_time: next.reminder_time,
        timeZone: zoneShown,
      });
      if (res.status === 'permission_denied' || res.status === 'permission_required') {
        setNotifyDenied(true);
        await save({
          notifications: {
            ...next,
            daily_reminder: false,
            review_reminder: false,
            streak_reminder: false,
            permission: 'denied',
          },
        });
        return;
      }
      if (res.status === 'synced') {
        await save({ notifications: { ...next, permission: 'granted' } });
        return;
      }
      if (res.status === 'disabled_all') {
        await save({ notifications: next });
      }
    } finally {
      setNotifyBusy(false);
    }
  }, [nativeNotifySupported, notifyBusy, notifyPrefs, zoneShown, save]);

  const notifications = (
    <>
      <AppText variant="label" style={styles.label}>{t('prefs.notifications')}</AppText>
      <View style={[styles.card, !nativeNotifySupported && { opacity: 0.72 }]} testID="pref-notifications">
        {(['daily_reminder', 'review_reminder', 'streak_reminder'] as const).map((k: ReminderKind) => {
          const label = t(k === 'daily_reminder' ? 'notify.daily' : k === 'review_reminder' ? 'notify.review' : 'notify.streak');
          return (
            <View key={k} style={styles.switchRow}>
              <AppText variant="body" style={{ flex: 1 }}>{label}</AppText>
              <Switch
                testID={`pref-notify-${k}`}
                value={nativeNotifySupported ? notifyPrefs[k] : false}
                disabled={!nativeNotifySupported || notifyBusy}
                onValueChange={(v) => { void updateReminders({ [k]: v }); }}
                accessibilityLabel={label}
                trackColor={{ true: colors.brand, false: colors.borderStrong }}
              />
            </View>
          );
        })}

        {nativeNotifySupported ? (
          <View style={{ marginTop: 10, paddingTop: 10, borderTopWidth: 1, borderTopColor: colors.divider }}>
            <AppText variant="label">{t('prefs.notifyTime')}</AppText>
            <View style={[styles.chips, { marginTop: 8 }]}>
              {REMINDER_TIME_PRESETS.map((hhmm) => (
                <Chip
                  key={hhmm}
                  label={fmt.clock(hhmm)}
                  selected={notifyPrefs.reminder_time === hhmm}
                  onPress={() => {
                    if (!notifyBusy && notifyPrefs.reminder_time !== hhmm) {
                      void updateReminders({ reminder_time: hhmm });
                    }
                  }}
                  testID={`pref-notify-time-${hhmm.replace(':', '')}`}
                />
              ))}
            </View>
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
              {t('prefs.notifyTimeHint', { zone: zoneLabel(zoneShown) })}
            </AppText>
          </View>
        ) : (
          <View style={{ marginTop: 8, paddingTop: 10, borderTopWidth: 1, borderTopColor: colors.divider }}>
            <AppText variant="caption" color={colors.muted}>
              {t('prefs.notifyWebNote')}
            </AppText>
          </View>
        )}
      </View>

      {nativeNotifySupported && (notifyDenied || notifyPrefs.permission === 'denied') ? (
        <InlineNotice
          testID="pref-notify-denied"
          message={t('prefs.notifyDenied')}
          style={{ marginTop: 10 }}
          action={Platform.OS === 'android' || Platform.OS === 'ios'
            ? { label: t('prefs.notifyOpenSettings'), onPress: () => { void Linking.openSettings(); }, testID: 'pref-notify-settings' }
            : undefined}
        />
      ) : null}

      <AppText variant="caption" color={colors.muted} style={styles.hint} testID="pref-notify-note">
        {!nativeNotifySupported
          ? t('prefs.notifyWebNote')
          : activeReminderCount > 0 && notifyPrefs.permission !== 'denied'
            ? `${t('prefs.notifyActive', { count: activeReminderCount, zone: zoneLabel(zoneShown) })} ${t('prefs.notifyTapHint')}`
            : t('prefs.notifyOff')}
      </AppText>
    </>
  );

  const titles = { region: t('prefs.regional'), appearance: t('prefs.appearance'), notifications: t('prefs.notifications') };

  return (
    <Screen testID="preferences-screen">
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace(tabHref('profile')))}
        hitSlop={10} accessibilityRole="button" accessibilityLabel={t('common.back')} style={styles.back} testID="prefs-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText variant="display" accessibilityRole="header">{setupMode ? t('setup.title') : section ? titles[section] : t('prefs.title')}</AppText>
      <AppText variant="body" color={colors.muted} style={{ marginTop: 4, marginBottom: 20 }}>
        {setupMode ? t('setup.body') : t('prefs.historySafe')}
      </AppText>

      {failed ? (
        <InlineNotice testID="prefs-save-error" message={failed.message} style={{ marginBottom: 12 }}
          action={{ label: t('prefs.retry'), onPress: () => { void save(failed.patch, failed.minutes); }, testID: 'prefs-retry' }} />
      ) : null}

      {!section || section === 'region' ? regional : null}

      {setupMode ? (
        <Button testID="setup-confirm" label={t('setup.confirm')} style={{ marginTop: 24 }}
          onPress={async () => { if (await save({ regional_confirmed: true, timezone: prefs.timezone ?? device })) router.back(); }} />
      ) : section === 'region' ? (
        <View style={styles.section}>{formats}</View>
      ) : section ? null : (
        <>
          <View style={styles.section}>
            <SectionHeader title={t('prefs.display')} />
            {appearance}
            {formats}
          </View>

          <View style={styles.section}>
            <SectionHeader title={t('prefs.learning')} />
            <AppText variant="label" style={styles.label}>{t('prefs.dailyGoal')}</AppText>
            <View style={styles.chips}>
              {dailyMinuteOptions(dailyMinutes).map((m) => (
                <Chip key={m} label={t('daily.minutes', { count: m })} selected={dailyMinutes === m}
                  onPress={() => save({}, m)} testID={`pref-daily-${m}`} />
              ))}
            </View>

            <AppText variant="label" style={styles.label}>{t('prefs.goals')}</AppText>
            <View style={styles.chips}>
              {LEARNING_GOALS.map((g) => {
                const on = prefs.learning_goals.includes(g);
                return (
                  <Chip key={g} label={t(`goal.${g}` as MessageKey)} selected={on} testID={`pref-goal-${g}`}
                    onPress={() => save({ learning_goals: on ? prefs.learning_goals.filter((x) => x !== g) : [...prefs.learning_goals, g] })} />
                );
              })}
            </View>

            {/* Difficulty is not offered until practice uses it (nothing reads preferences.difficulty). */}

            {notifications}
          </View>
        </>
      )}
      {section === 'appearance' ? appearance : section === 'notifications' ? notifications : null}

      <SearchPicker testID="pref-country-picker" visible={picker === 'country'} title={t('prefs.country')}
        placeholder={t('country.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={countrySections} selectedKey={prefs.country_code}
        onSelect={(c) => { setPicker(null); void save({ country_code: c }); }} onClose={() => setPicker(null)} />
      <SearchPicker testID="pref-explanation-picker" visible={picker === 'explanation'} title={t('prefs.explanation')}
        placeholder={t('common.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={explanationSections} selectedKey={prefs.explanation_language}
        onSelect={(c) => { setPicker(null); void save({ explanation_language: c }); }} onClose={() => setPicker(null)} />
      <SearchPicker testID="pref-timezone-picker" visible={picker === 'timezone'} title={t('prefs.timezoneManual')}
        placeholder={t('common.search')} emptyText={t('common.noMatches')} closeLabel={t('common.cancel')}
        sectionsFor={zoneSections} selectedKey={prefs.timezone}
        onSelect={(z) => { setPicker(null); void save({ timezone_mode: 'manual', timezone: z }); }} onClose={() => setPicker(null)} />
    </Screen>
  );

  function fmtTimeSample(f: 'auto' | '12h' | '24h') {
    const d = new Date(Date.UTC(2026, 0, 1, 19, 30));
    try {
      return new Intl.DateTimeFormat(locale, { hour: 'numeric', minute: '2-digit', hour12: f === 'auto' ? undefined : f === '12h', timeZone: 'UTC' }).format(d);
    } catch {
      return f === '12h' ? '7:30 PM' : '19:30';
    }
  }
}

function Row({ icon, label, value, onPress, testID }: {
  icon: React.ComponentProps<typeof Icon>['name']; label: string; value: string; onPress: () => void; testID: string;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable onPress={onPress} testID={testID} accessibilityRole="button" accessibilityLabel={`${label}: ${value}`}
      style={({ pressed }) => [styles.row, pressed && { opacity: 0.7 }]}>
      <Icon name={icon} size={22} color={colors.muted} />
      <View style={{ flex: 1 }}>
        <AppText variant="caption" color={colors.muted}>{label}</AppText>
        <AppText variant="bodyStrong" numberOfLines={2}>{value}</AppText>
      </View>
      <Icon name="chevron-right" size={22} color={colors.muted} />
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 40, height: 40, justifyContent: 'center', marginLeft: -t.spacing.sm, marginBottom: t.spacing.sm },
  section: { marginTop: t.spacing.xxl },
  label: { marginTop: t.spacing.lg, marginBottom: t.spacing.sm },
  hint: { marginTop: t.spacing.xs },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  card: {
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.lg, borderWidth: 1,
    borderColor: t.colors.border, padding: t.spacing.lg,
  },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, padding: t.spacing.lg, marginTop: t.spacing.md,
    backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
  },
  switchRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingVertical: 6 },
  inlineLink: { paddingVertical: 8 },
}));

