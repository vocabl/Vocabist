import React, { useCallback, useEffect, useState } from 'react';
import { View, Pressable, ActivityIndicator } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Input } from '@/src/components/Input';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { api, ApiError } from '@/src/api/client';
import { useAuth } from '@/src/auth/AuthContext';
import { newPasswordErrors, parseResetToken, passwordFormValid } from '@/src/auth/passwordReset';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';

type Phase = 'checking' | 'offline' | 'invalid' | 'form' | 'done';

/**
 * Opened from the emailed link (vocabist://reset-password?token=...). Checks the link,
 * then sets the new password. The token is never logged or shown.
 */
export default function ResetPassword() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const params = useLocalSearchParams<{ token?: string | string[] }>();
  const { user, signOut } = useAuth();
  const [token, setToken] = useState<string | null>(() => parseResetToken(params.token));
  const [phase, setPhase] = useState<Phase>(token ? 'checking' : 'invalid');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [touched, setTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const check = useCallback(async () => {
    if (!token) {
      setPhase('invalid');
      return;
    }
    setPhase('checking');
    try {
      const r = await api<{ valid: boolean }>('/auth/password-reset/validate', {
        method: 'POST', auth: false, body: { token }, timeoutMs: 15000,
      });
      setPhase(r.valid ? 'form' : 'invalid');
    } catch (e) {
      // A network problem says nothing about the link: offer Retry, don't call it invalid.
      if (e instanceof ApiError && e.status === 429) {
        setError(e.message);
        setPhase('offline');
      } else {
        setError(null);
        setPhase('offline');
      }
    }
  }, [token]);

  useEffect(() => {
    // Validates the link on mount (a network request); its state updates are intended.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void check();
  }, [check]);

  const errs = newPasswordErrors(password, confirm);

  const submit = async () => {
    setTouched(true);
    setError(null);
    if (!token || !passwordFormValid(password, confirm)) return;
    setSaving(true);
    try {
      await api('/auth/password-reset/confirm', {
        method: 'POST', auth: false, body: { token, new_password: password }, timeoutMs: 20000,
      });
      setToken(null);
      setPassword('');
      setConfirm('');
      setPhase('done');
      // The server has ended every session of this account, including this device's.
      if (user) await signOut().catch(() => {});
    } catch (e) {
      if (e instanceof ApiError && e.status === 400) setPhase('invalid');
      else setError(e instanceof ApiError ? e.message : 'Could not update the password. Try again.');
    } finally {
      setSaving(false);
    }
  };

  const toLogin = () => router.replace('/(auth)/login' as Href);
  const toRequest = () => router.replace('/(auth)/forgot-password' as Href);

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      {phase !== 'done' ? (
        <Pressable testID="back-button" onPress={() => (router.canGoBack() ? router.back() : toLogin())}
                   style={styles.back} hitSlop={10} accessibilityRole="button" accessibilityLabel="Back">
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
      ) : <View style={styles.back} />}
      <KeyboardAwareScrollView
        bottomOffset={24}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        {phase === 'checking' ? (
          <View style={styles.center} testID="reset-checking">
            <ActivityIndicator color={colors.brand} />
            <AppText size={15} color={colors.muted} style={styles.centerText}>Checking your reset link…</AppText>
          </View>
        ) : null}

        {phase === 'offline' ? (
          <View testID="reset-offline">
            <AppText variant="display" accessibilityRole="header" style={styles.title}>No connection</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              {error ?? "We couldn't check your reset link. Check your internet connection and try again."}
            </AppText>
            <Button testID="reset-retry" label="Retry" onPress={check} />
          </View>
        ) : null}

        {phase === 'invalid' ? (
          <View testID="reset-invalid">
            <View style={[styles.badge, { backgroundColor: colors.errorSoft }]}>
              <Icon name="link-variant-off" size={30} color={colors.error} />
            </View>
            <AppText variant="display" accessibilityRole="header" style={styles.title}>Link expired</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              This reset link is invalid, has already been used, or has expired. Request a new one. Only the newest
              link works.
            </AppText>
            <View style={styles.form}>
              <Button testID="reset-request-new" label="Request a new link" onPress={toRequest} />
              <Button testID="reset-invalid-login" variant="ghost" label="Back to log in" onPress={toLogin} />
            </View>
          </View>
        ) : null}

        {phase === 'form' ? (
          <View testID="reset-form">
            <AppText variant="display" accessibilityRole="header" style={styles.title}>Choose a new password</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              Use at least 6 characters. You'll be signed out on all your devices.
            </AppText>
            <View style={styles.form}>
              <Input
                testID="reset-new-password"
                label="New password"
                icon="lock-outline"
                placeholder="New password"
                isPassword
                autoComplete="new-password"
                textContentType="newPassword"
                value={password}
                error={touched ? errs.password ?? undefined : undefined}
                onChangeText={(v: string) => { setPassword(v); setError(null); }}
              />
              <Input
                testID="reset-confirm-password"
                label="Confirm new password"
                icon="lock-check-outline"
                placeholder="Type it again"
                isPassword
                autoComplete="new-password"
                textContentType="newPassword"
                returnKeyType="done"
                onSubmitEditing={submit}
                value={confirm}
                error={touched ? errs.confirm ?? undefined : undefined}
                onChangeText={(v: string) => { setConfirm(v); setError(null); }}
              />
              {error ? <InlineNotice message={error} testID="reset-error" /> : null}
              <Button testID="reset-submit" label="Update password" loading={saving} onPress={submit} />
            </View>
          </View>
        ) : null}

        {phase === 'done' ? (
          <View testID="reset-done">
            <View style={styles.badge}>
              <Icon name="check-circle-outline" size={32} color={colors.brand} />
            </View>
            <AppText variant="display" accessibilityRole="header" style={styles.title}>Password updated</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              Your password has been changed and you've been signed out everywhere. Log in with your new password.
            </AppText>
            <Button testID="reset-done-login" label="Back to log in" onPress={toLogin} />
          </View>
        ) : null}
      </KeyboardAwareScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  back: { marginLeft: t.spacing.md, marginBottom: t.spacing.sm, width: 40, height: 40, justifyContent: 'center' },
  scroll: { paddingHorizontal: t.spacing.xl, flexGrow: 1 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingVertical: t.spacing.xxxl },
  centerText: { marginTop: t.spacing.md },
  badge: {
    width: 64, height: 64, borderRadius: 20, backgroundColor: t.colors.brandTertiary,
    alignItems: 'center', justifyContent: 'center', marginTop: t.spacing.lg,
  },
  title: { marginTop: t.spacing.lg },
  subtitle: { marginTop: t.spacing.xs, marginBottom: t.spacing.xl, lineHeight: 24 },
  form: { gap: t.spacing.lg },
}));
