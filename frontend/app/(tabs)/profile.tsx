import React, { useEffect, useState } from 'react';
import { View, Pressable, TextInput, Linking, Platform } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ListRow } from '@/src/components/ListRow';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { LANGUAGES } from '@/src/components/TranslatePanel';
import { useAuth } from '@/src/auth/AuthContext';
import { useEntitlement } from '@/src/hooks/useEntitlement';
import { useIsAdmin } from '@/src/api/admin';
import { api, ApiError } from '@/src/api/client';
import { storage } from '@/src/utils/storage';
import { getPreferredAccent, setPreferredAccent, type Accent } from '@/src/utils/audio';

type ProfileData = {
  user: { user_id: string; email?: string; name?: string; picture?: string | null; created_at?: string };
  profile: { daily_minutes?: number; level?: string | null; reason?: string | null; exam_slug?: string | null };
};
type Summary = { goal: { target: number; done: number } };

const MINUTES = [5, 10, 15, 20, 30];
const LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
const REASONS = ['School', 'Competitive exams', 'IELTS', 'TOEFL', 'SAT', 'GRE', 'Study abroad', 'Career', 'Everyday English', 'Academic English'];
const LANG_KEY = 'vocabist.translationLanguage';
// Published links (set at build time). Rows are hidden until they exist.
const PRIVACY_URL = process.env.EXPO_PUBLIC_PRIVACY_URL || '';
const TERMS_URL = process.env.EXPO_PUBLIC_TERMS_URL || '';
const SUPPORT_EMAIL = process.env.EXPO_PUBLIC_SUPPORT_EMAIL || '';

/** Words per day for a time budget: the same rule the daily plan uses. */
const wordsFor = (minutes: number) => Math.max(5, Math.round(minutes * 1.2));

function errMsg(e: unknown) {
  if (e instanceof ApiError) return e.network ? "You're offline. Try again when connected." : e.message;
  return 'Something went wrong. Please try again.';
}

export default function Profile() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { user, signOut, refresh } = useAuth();
  const ent = useEntitlement();
  const { isAdmin } = useIsAdmin();
  const tz = new Date().getTimezoneOffset();

  const profQ = useQuery({ queryKey: ['profile'], queryFn: () => api<ProfileData>('/profile') });
  const sumQ = useQuery({ queryKey: ['home-summary', tz], queryFn: () => api<Summary>(`/home/summary?tz_offset=${tz}`) });
  const prof = profQ.data?.profile;

  // ---- device preferences ----
  const [lang, setLang] = useState<string | null>(null);
  const [accent, setAccent] = useState<Accent>('us');
  useEffect(() => {
    storage.getItem(LANG_KEY).then(setLang).catch(() => {});
    getPreferredAccent().then(setAccent);
  }, []);

  // ---- account preferences (server) ----
  const [saving, setSaving] = useState<string | null>(null);
  const save = async (field: string, body: Record<string, unknown>, ok: string) => {
    setSaving(field);
    try {
      await api('/profile', { method: 'PATCH', body });
      await qc.invalidateQueries({ queryKey: ['profile'] });
      for (const k of ['home-summary', 'mission', 'practice-overview', 'discover-overview', 'progress-overview']) qc.invalidateQueries({ queryKey: [k] });
      toast.show(ok, 'success');
    } catch (e) {
      toast.show(errMsg(e), 'error');
    } finally {
      setSaving(null);
    }
  };

  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState('');
  const saveName = async () => {
    if (!nameDraft.trim()) return;
    await save('name', { name: nameDraft.trim() }, 'Name updated');
    await refresh();
    setEditingName(false);
  };

  // ---- password ----
  const [pwOpen, setPwOpen] = useState(false);
  const [pwCur, setPwCur] = useState('');
  const [pwNew, setPwNew] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [pwErr, setPwErr] = useState<string | null>(null);
  const changePassword = async () => {
    if (pwNew.length < 6) { setPwErr('Use at least 6 characters.'); return; }
    setPwBusy(true);
    setPwErr(null);
    try {
      await api('/auth/password', { method: 'POST', body: { current_password: pwCur, new_password: pwNew } });
      toast.show('Password changed', 'success');
      setPwOpen(false); setPwCur(''); setPwNew('');
    } catch (e) {
      setPwErr(errMsg(e));
    } finally {
      setPwBusy(false);
    }
  };

  const minutes = prof?.daily_minutes ?? 10;
  const goal = sumQ.data?.goal;
  const newCap = ent.limits?.daily_new_words;
  const name = profQ.data?.user.name || user?.name || '';
  const joined = profQ.data?.user.created_at ? new Date(profQ.data.user.created_at) : null;

  return (
    <Screen testID="profile-screen" refreshing={profQ.isRefetching} onRefresh={() => { profQ.refetch(); sumQ.refetch(); ent.refresh(); }}>
      <ScreenHeader title="Profile" />

      {/* A. Identity */}
      <View style={styles.identity} testID="profile-identity">
        <Avatar name={name} picture={user?.picture} size={64} />
        <View style={{ flex: 1 }}>
          {editingName ? (
            <View style={{ gap: 8 }}>
              <TextInput value={nameDraft} onChangeText={setNameDraft} autoFocus maxLength={60} style={styles.input}
                accessibilityLabel="Your name" returnKeyType="done" onSubmitEditing={saveName} testID="name-input" />
              <View style={styles.rowGap}>
                <Button label="Save" size="md" onPress={saveName} loading={saving === 'name'} disabled={!nameDraft.trim()} testID="name-save" />
                <Button label="Cancel" size="md" variant="ghost" onPress={() => setEditingName(false)} />
              </View>
            </View>
          ) : (
            <>
              <AppText variant="heading" testID="profile-name">{name || 'Add your name'}</AppText>
              {user?.email ? <AppText variant="caption" color={colors.muted}>{user.email}</AppText> : null}
              {joined && !isNaN(joined.getTime()) ? (
                <AppText variant="caption" color={colors.muted}>Learning since {joined.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</AppText>
              ) : null}
              <Pressable onPress={() => { setNameDraft(name); setEditingName(true); }} accessibilityRole="button" hitSlop={8} style={styles.textBtn} testID="name-edit">
                <AppText variant="label" color={colors.brand}>Edit name</AppText>
              </Pressable>
            </>
          )}
        </View>
      </View>

      {/* Progress entry */}
      <ListRow testID="profile-progress" icon="chart-line" title="Your progress"
        subtitle="Words learned, recall, levels and topics" onPress={() => router.push('/progress' as Href)} style={{ marginTop: 20 }} />

      {/* C. Daily goal */}
      <View style={styles.section}>
        <SectionHeader title="Daily goal" />
        {profQ.isLoading ? <Skeleton height={120} rounded={16} /> : profQ.isError ? (
          <InlineNotice message="Couldn't load your settings." action={{ label: 'Retry', onPress: () => profQ.refetch() }} />
        ) : (
          <View testID="profile-goal">
            {goal ? (
              <>
                <AppText variant="bodyStrong">{goal.done} of {goal.target} words today</AppText>
                <ProgressBar value={goal.target ? goal.done / goal.target : 0} style={{ marginTop: 8 }} accessibilityLabel={`${goal.done} of ${goal.target} words practised today`} />
              </>
            ) : null}
            <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Time each day</AppText>
            <View style={styles.wrap}>
              {MINUTES.map((m) => (
                <Chip key={m} label={`${m} min`} selected={minutes === m} accessibilityLabel={`${m} minutes, about ${wordsFor(m)} words`}
                  onPress={() => m !== minutes && save('minutes', { daily_minutes: m }, 'Daily goal updated')} testID={`goal-${m}`} />
              ))}
            </View>
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }}>
              {minutes} minutes plans about {wordsFor(minutes)} words a day: reviews that are due come first, then new words.
              {newCap && newCap < 1000 ? ` Your plan includes up to ${newCap} new words a day.` : ''}
            </AppText>
          </View>
        )}
      </View>

      {/* B. Learning preferences */}
      <View style={styles.section}>
        <SectionHeader title="Learning preferences" />
        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub0}>Your level</AppText>
        <View style={styles.wrap} testID="pref-level">
          {LEVELS.map((l) => (
            <Chip key={l} label={l} selected={prof?.level === l} onPress={() => l !== prof?.level && save('level', { level: l }, 'Level updated')} testID={`level-${l}`} />
          ))}
        </View>
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>Used to choose new words for you.</AppText>

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Why you're learning</AppText>
        <View style={styles.wrap} testID="pref-reason">
          {REASONS.map((r) => (
            <Chip key={r} label={r} selected={prof?.reason === r} onPress={() => r !== prof?.reason && save('reason', { reason: r }, 'Saved')} testID={`reason-${r}`} />
          ))}
        </View>
        <ListRow icon="school-outline" tone="neutral" title="Exam goal" subtitle={prof?.exam_slug ? prof.exam_slug.toUpperCase() : 'Not set'}
          onPress={() => router.push('/exams' as Href)} style={{ marginTop: 14 }} testID="pref-exam" />

        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Translation language</AppText>
        <View style={styles.wrap} testID="pref-language">
          {LANGUAGES.map((l) => (
            <Chip key={l.code} label={l.label} selected={lang === l.code}
              onPress={() => { setLang(l.code); storage.setItem(LANG_KEY, l.code).catch(() => {}); }} testID={`lang-${l.code}`} />
          ))}
        </View>
        <AppText variant="label" color={colors.onSurfaceTertiary} style={styles.sub}>Pronunciation</AppText>
        <View style={styles.wrap} testID="pref-accent">
          <Chip label="American (US)" selected={accent === 'us'} onPress={() => { setAccent('us'); setPreferredAccent('us'); }} testID="accent-us" />
          <Chip label="British (UK)" selected={accent === 'uk'} onPress={() => { setAccent('uk'); setPreferredAccent('uk'); }} testID="accent-uk" />
        </View>
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
          Language and pronunciation are saved on this device. Recordings use your accent when one exists for the word.
        </AppText>
      </View>

      {/* F. Plan */}
      <View style={styles.section}>
        <SectionHeader title="Plan" />
        <View style={styles.plain} testID="profile-plan">
          <AppText variant="bodyStrong">{ent.isPro ? 'Vocabist Pro' : 'Vocabist Free'}</AppText>
          {ent.limits ? (
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>
              {ent.limits.unlimited ? 'No daily limits.' : `Up to ${ent.limits.daily_new_words} new words and ${ent.limits.ai_coach_per_day} explanations a day.`}
              {ent.limits.locked_exams.length ? ` Not included: ${ent.limits.locked_exams.map((x) => x.toUpperCase()).join(', ')} word lists.` : ''}
            </AppText>
          ) : null}
          {ent.isPro && ent.data?.source === 'mock' ? <AppText variant="caption" color={colors.muted}>Preview subscription (no payment taken).</AppText> : null}
          <Pressable onPress={() => router.push('/paywall')} accessibilityRole="button" style={styles.textBtn} testID="plan-open">
            <AppText variant="label" color={colors.brand}>{ent.isPro ? 'Manage plan' : 'Compare plans'}</AppText>
          </Pressable>
        </View>
      </View>

      {/* E. Account & security */}
      <View style={styles.section}>
        <SectionHeader title="Account" />
        <View style={styles.list}>
          <Pressable onPress={() => setPwOpen((v) => !v)} accessibilityRole="button" accessibilityState={{ expanded: pwOpen }} style={styles.row} testID="password-toggle">
            <Icon name="lock-outline" size={20} color={colors.onSurfaceTertiary} />
            <AppText variant="body" style={{ flex: 1 }}>Change password</AppText>
            <Icon name={pwOpen ? 'chevron-up' : 'chevron-down'} size={20} color={colors.muted} />
          </Pressable>
          {pwOpen ? (
            <View style={styles.pwForm}>
              <TextInput value={pwCur} onChangeText={setPwCur} secureTextEntry placeholder="Current password" placeholderTextColor={colors.muted}
                style={styles.input} autoCapitalize="none" accessibilityLabel="Current password" testID="pw-current" />
              <TextInput value={pwNew} onChangeText={setPwNew} secureTextEntry placeholder="New password (6+ characters)" placeholderTextColor={colors.muted}
                style={styles.input} autoCapitalize="none" accessibilityLabel="New password" testID="pw-new" />
              {pwErr ? <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite">{pwErr}</AppText> : null}
              <Button label="Change password" size="md" onPress={changePassword} loading={pwBusy} disabled={!pwCur || !pwNew} testID="pw-save" />
            </View>
          ) : null}
          {PRIVACY_URL ? <LinkRow icon="shield-account-outline" label="Privacy policy" onPress={() => Linking.openURL(PRIVACY_URL)} /> : null}
          {TERMS_URL ? <LinkRow icon="file-document-outline" label="Terms of service" onPress={() => Linking.openURL(TERMS_URL)} /> : null}
          {SUPPORT_EMAIL ? <LinkRow icon="email-outline" label="Contact support" onPress={() => Linking.openURL(`mailto:${SUPPORT_EMAIL}`)} /> : null}
          {SUPPORT_EMAIL ? (
            <LinkRow icon="account-remove-outline" label="Request account deletion"
              onPress={() => Linking.openURL(`mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('Delete my Vocabist account')}&body=${encodeURIComponent(`Please delete the account for ${user?.email ?? ''}.`)}`)} />
          ) : null}
        </View>
        {!SUPPORT_EMAIL ? (
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }} testID="deletion-note">
            Deleting your account isn't available in the app yet{PRIVACY_URL ? '' : ', and the privacy policy is not published yet'}.
          </AppText>
        ) : null}
        <Button label="Sign out" variant="ghost" icon="logout" onPress={signOut} style={{ marginTop: 16 }} testID="logout-button" />
      </View>

      {isAdmin ? (
        <ListRow icon="shield-crown-outline" tone="neutral" title="Admin" subtitle="Content and AI settings"
          onPress={() => router.push('/admin' as Href)} style={{ marginTop: 20 }} testID="admin-entry" />
      ) : null}
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 20, textAlign: 'center' }}>
        Vocabist · {Platform.OS === 'web' ? 'web' : Platform.OS}
      </AppText>
    </Screen>
  );
}

function LinkRow({ icon, label, onPress }: { icon: React.ComponentProps<typeof Icon>['name']; label: string; onPress: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable onPress={onPress} accessibilityRole="link" style={({ pressed }) => [styles.row, styles.divider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
      <Icon name={icon} size={20} color={colors.onSurfaceTertiary} />
      <AppText variant="body" style={{ flex: 1 }}>{label}</AppText>
      <Icon name="open-in-new" size={18} color={colors.muted} />
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  identity: { flexDirection: 'row', alignItems: 'flex-start', gap: t.spacing.lg },
  section: { marginTop: t.layout.sectionGap },
  sub0: { marginBottom: 10 },
  sub: { marginTop: 18, marginBottom: 10 },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  rowGap: { flexDirection: 'row', gap: t.spacing.sm },
  textBtn: { minHeight: t.layout.minTouch, justifyContent: 'center', alignSelf: 'flex-start' },
  plain: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.lg },
  list: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, overflow: 'hidden' },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 52 },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
  pwForm: { paddingHorizontal: t.spacing.lg, paddingBottom: t.spacing.lg, gap: 10 },
  input: {
    height: 48, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, paddingHorizontal: t.spacing.md,
    fontSize: 16, fontFamily: t.fontFamily.regular, color: t.colors.onSurface, backgroundColor: t.colors.surfaceSecondary,
  },
}));
