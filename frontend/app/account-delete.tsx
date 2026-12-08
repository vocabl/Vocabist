import React, { useState } from 'react';
import { View, Pressable, TextInput } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';

type Providers = { email: boolean; google: boolean };

/**
 * Two steps: read what will be deleted, then confirm with your password (or,
 * for Google accounts, your email). The server checks ownership from the
 * session token and deletes everything linked to this account.
 */
export default function AccountDelete() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { user, forgetAccount } = useAuth();
  const [step, setStep] = useState<'explain' | 'confirm'>('explain');
  const [password, setPassword] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Google-only accounts have no password; the server tells us by rejecting a password.
  const [usesEmailConfirm, setUsesEmailConfirm] = useState(false);
  useQuery({ queryKey: ['auth-providers'], queryFn: () => api<Providers>('/auth/providers', { auth: false }) });

  const del = async () => {
    setBusy(true);
    setError(null);
    try {
      await api('/account/delete', {
        method: 'POST',
        body: usesEmailConfirm ? { confirm_email: email.trim() } : { password },
      });
      await forgetAccount();
      router.replace('/(auth)/welcome' as Href);
    } catch (e) {
      if (e instanceof ApiError && e.status === 403 && /email/i.test(e.message)) {
        setUsesEmailConfirm(true);
        setError('This account signs in with Google. Type your account email to confirm.');
      } else if (e instanceof ApiError && e.network) {
        setError("You're offline. Nothing was deleted. Try again when connected.");
      } else {
        setError(e instanceof ApiError ? e.message : 'Something went wrong. Nothing was confirmed as deleted; please try again.');
      }
    } finally {
      setBusy(false);
    }
  };

  const canDelete = usesEmailConfirm ? email.trim().length > 3 : password.length > 0;

  return (
    <KeyboardAwareScrollView
      resetKey={step}
      style={styles.container}
      contentContainerStyle={[styles.inner, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 32 }]}
      keyboardShouldPersistTaps="handled"
      bottomOffset={24}
    >
      <Pressable onPress={() => router.back()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Back" style={styles.back}>
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText variant="display" accessibilityRole="header">Delete account</AppText>
      <AppText variant="body" color={colors.muted} style={{ marginTop: 6 }}>{user?.email}</AppText>

      <View style={styles.box} testID="delete-explain">
        <AppText variant="bodyStrong">This permanently deletes:</AppText>
        {[
          'Your account, name and sign-in sessions on all devices',
          'Your progress, answers, review schedule and mastery',
          'Your saved words, practice sessions and learning paths',
          'Your profile, preferences and learning activity',
        ].map((t) => (
          <View key={t} style={styles.bullet}>
            <AppText variant="body">•</AppText>
            <AppText variant="body" style={{ flex: 1 }}>{t}</AppText>
          </View>
        ))}
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }}>
          It cannot be undone. The shared word library is not affected. Records of Pro access changes and payment
          notifications, if your account has any, are kept.
        </AppText>
      </View>

      {step === 'explain' ? (
        <View style={{ gap: 10, marginTop: 24 }}>
          <Button label="Continue" variant="danger" onPress={() => setStep('confirm')} testID="delete-continue" />
          <Button label="Keep my account" variant="ghost" onPress={() => router.back()} />
        </View>
      ) : (
        <View style={{ gap: 12, marginTop: 24 }} testID="delete-confirm">
          {usesEmailConfirm ? (
            <TextInput value={email} onChangeText={setEmail} placeholder="Your account email" placeholderTextColor={colors.muted}
              autoCapitalize="none" keyboardType="email-address" style={styles.input} accessibilityLabel="Your account email" testID="delete-email" />
          ) : (
            <TextInput value={password} onChangeText={setPassword} placeholder="Your password" placeholderTextColor={colors.muted}
              secureTextEntry autoCapitalize="none" style={styles.input} accessibilityLabel="Your password" testID="delete-password" />
          )}
          {error ? <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite" testID="delete-error">{error}</AppText> : null}
          <Button label="Delete my account permanently" variant="danger" onPress={del} loading={busy} disabled={!canDelete} testID="delete-submit" />
          <Button label="Cancel" variant="ghost" onPress={() => router.back()} />
        </View>
      )}
    </KeyboardAwareScrollView>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  inner: { paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
  back: { width: t.layout.minTouch, height: t.layout.minTouch, marginLeft: -12, justifyContent: 'center', alignItems: 'center' },
  box: { marginTop: 24, padding: t.spacing.lg, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary, gap: 6 },
  bullet: { flexDirection: 'row', gap: 8 },
  input: {
    height: 52, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, paddingHorizontal: t.spacing.md,
    fontSize: 16, fontFamily: t.fontFamily.regular, color: t.colors.onSurface, backgroundColor: t.colors.surfaceSecondary,
  },
}));
