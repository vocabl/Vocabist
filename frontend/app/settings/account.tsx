import React, { useState } from 'react';
import { View, Pressable, TextInput } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Avatar } from '@/src/components/Avatar';
import { BackHeader } from '@/src/components/BackHeader';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { useToast } from '@/src/components/Toast';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';

type ProfileData = { user: { user_id: string; email?: string; name?: string } };

function errMsg(e: unknown) {
  if (e instanceof ApiError) return e.network ? "You're offline. Try again when connected." : e.message;
  return 'Something went wrong. Please try again.';
}

/** Account & security: name, email, password, sign out and account deletion (same calls as before). */
export default function AccountSettings() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { user, signOut, refresh } = useAuth();
  const profQ = useQuery({ queryKey: ['profile'], queryFn: () => api<ProfileData>('/profile') });
  const name = profQ.data?.user.name || user?.name || '';
  const email = profQ.data?.user.email || user?.email || '';

  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState('');
  const [savingName, setSavingName] = useState(false);
  const saveName = async () => {
    if (!nameDraft.trim()) return;
    setSavingName(true);
    try {
      await api('/profile', { method: 'PATCH', body: { name: nameDraft.trim() } });
      await qc.invalidateQueries({ queryKey: ['profile'] });
      await refresh();
      toast.show('Name updated', 'success');
      setEditingName(false);
    } catch (e) {
      toast.show(errMsg(e), 'error');
    } finally {
      setSavingName(false);
    }
  };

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

  return (
    <Screen testID="settings-account-screen">
      <BackHeader title="Account & security" testID="settings-account-title" />

      <SectionHeader title="Your account" />
      <View style={styles.card}>
        {editingName ? (
          <View style={{ gap: 8 }}>
            <TextInput value={nameDraft} onChangeText={setNameDraft} autoFocus maxLength={60} style={styles.input}
              accessibilityLabel="Your name" returnKeyType="done" onSubmitEditing={saveName} testID="name-input" />
            <View style={styles.rowGap}>
              <Button label="Save" size="md" onPress={saveName} loading={savingName} disabled={!nameDraft.trim()} testID="name-save" />
              <Button label="Cancel" size="md" variant="ghost" onPress={() => setEditingName(false)} />
            </View>
          </View>
        ) : (
          <>
            <AppText variant="caption" color={colors.muted}>Name</AppText>
            <AppText variant="bodyStrong" testID="account-name">{name || 'Not set'}</AppText>
            <Pressable onPress={() => { setNameDraft(name); setEditingName(true); }} accessibilityRole="button" hitSlop={8} style={styles.textBtn} testID="name-edit">
              <AppText variant="label" color={colors.brand}>Edit name</AppText>
            </Pressable>
          </>
        )}
        {email ? (
          <View style={styles.divider}>
            <AppText variant="caption" color={colors.muted}>Email</AppText>
            <AppText variant="bodyStrong" testID="account-email">{email}</AppText>
          </View>
        ) : null}
        <Pressable onPress={() => router.push('/settings/photo' as Href)} accessibilityRole="button" testID="account-photo"
          style={[styles.divider, { flexDirection: 'row', alignItems: 'center', gap: 12 }]}>
          <Avatar name={name} picture={user?.picture} size={40} />
          <AppText variant="body" style={{ flex: 1 }}>Profile photo</AppText>
          <Icon name="chevron-right" size={18} color={colors.muted} />
        </Pressable>
      </View>

      <View style={styles.section}>
        <SectionHeader title="Security" />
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
          <Pressable onPress={() => router.push('/account-delete' as Href)} accessibilityRole="button" testID="delete-account-link"
            style={({ pressed }) => [styles.row, styles.rowDivider, pressed && { backgroundColor: colors.surfaceTertiary }]}>
            <Icon name="account-remove-outline" size={20} color={colors.onErrorSoft} />
            <AppText variant="body" color={colors.onErrorSoft} style={{ flex: 1 }}>Delete account</AppText>
            <Icon name="chevron-right" size={18} color={colors.muted} />
          </Pressable>
        </View>
        <Button label="Sign out" variant="ghost" icon="logout" onPress={signOut} style={{ marginTop: 16 }} testID="logout-button" />
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  section: { marginTop: t.layout.sectionGap },
  rowGap: { flexDirection: 'row', gap: t.spacing.sm },
  textBtn: { minHeight: t.layout.minTouch, justifyContent: 'center', alignSelf: 'flex-start' },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, padding: t.spacing.lg },
  divider: { borderTopWidth: 1, borderTopColor: t.colors.divider, paddingTop: t.spacing.md, marginTop: t.spacing.sm },
  list: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, overflow: 'hidden' },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, paddingHorizontal: t.spacing.lg, minHeight: 52 },
  rowDivider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
  pwForm: { paddingHorizontal: t.spacing.lg, paddingBottom: t.spacing.lg, gap: 10 },
  input: {
    height: 48, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, paddingHorizontal: t.spacing.md,
    fontSize: 16, fontFamily: t.fontFamily.regular, color: t.colors.onSurface, backgroundColor: t.colors.surfaceSecondary,
  },
}));
