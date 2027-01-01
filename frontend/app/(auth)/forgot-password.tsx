import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Input } from '@/src/components/Input';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { api, ApiError } from '@/src/api/client';
import { LINK_LIFETIME_MINUTES, emailError, normalizeEmail, resendWait } from '@/src/auth/passwordReset';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';

/** Request a reset link, then confirm it was sent (without saying whether the account exists). */
export default function ForgotPassword() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const params = useLocalSearchParams<{ email?: string }>();
  const submittingRef = useRef(false);
  const [email, setEmail] = useState(typeof params.email === 'string' ? params.email : '');
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [sentAt, setSentAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const wait = resendWait(sentAt, now);
  useEffect(() => {
    if (!wait) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [wait]);

  const send = async () => {
    if (submittingRef.current || loading) return;
    const problem = emailError(email);
    setFieldError(problem);
    setError(null);
    if (problem) return;
    const address = normalizeEmail(email);
    submittingRef.current = true;
    setLoading(true);
    try {
      await api('/auth/password-reset/request', {
        method: 'POST', auth: false, body: { email: address }, timeoutMs: 20000,
      });
      setSentTo(address);
      const t = Date.now();
      setSentAt(t);
      setNow(t);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not send the email. Try again.');
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  };

  const toLogin = () => router.replace('/(auth)/login' as Href);
  const goBack = () => (router.canGoBack() ? router.back() : toLogin());

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <Pressable testID="back-button" onPress={goBack} style={styles.back} hitSlop={10}
                 accessibilityRole="button" accessibilityLabel="Back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <KeyboardAwareScrollView
        bottomOffset={24}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        {sentTo ? (
          <View testID="reset-sent">
            <View style={styles.badge}>
              <Icon name="email-check-outline" size={30} color={colors.brand} />
            </View>
            <AppText variant="display" accessibilityRole="header" style={styles.title}>Check your email</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              If an account exists for <AppText size={16} weight="medium">{sentTo}</AppText>, we've sent a link to
              reset the password. Open it on this phone. It works once and expires in {LINK_LIFETIME_MINUTES} minutes.
            </AppText>
            <AppText size={14} color={colors.muted} style={styles.hint}>
              Nothing arrived? Check your spam folder, or make sure you typed the address you signed up with.
            </AppText>
            {error ? <InlineNotice message={error} style={styles.notice} testID="reset-error" /> : null}
            <View style={styles.form}>
              <Button testID="reset-back-to-login" label="Back to log in" onPress={toLogin} />
              <Button
                testID="reset-resend"
                variant="ghost"
                label={wait ? `Resend email in ${wait}s` : 'Resend email'}
                disabled={wait > 0}
                loading={loading}
                loadingLabel="Sending link…"
                onPress={send}
              />
              <Pressable testID="reset-change-email" onPress={() => { setSentTo(null); setError(null); }} style={styles.link}>
                <AppText size={15} weight="medium" color={colors.brand}>Use a different email</AppText>
              </Pressable>
            </View>
          </View>
        ) : (
          <View>
            <AppText variant="display" accessibilityRole="header" style={styles.title}>Forgot password?</AppText>
            <AppText size={16} color={colors.muted} style={styles.subtitle}>
              Enter the email you use for Vocabist. We'll send you a link to choose a new password.
            </AppText>
            <View style={styles.form}>
              <Input
                testID="reset-email-input"
                label="Email"
                icon="email-outline"
                placeholder="you@example.com"
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="email"
                keyboardType="email-address"
                returnKeyType="send"
                onSubmitEditing={send}
                value={email}
                error={fieldError ?? undefined}
                onChangeText={(v: string) => { setEmail(v); setFieldError(null); setError(null); }}
              />
              {error ? <InlineNotice message={error} testID="reset-error" /> : null}
              <Button testID="reset-send" label="Send reset link" loading={loading} loadingLabel="Sending link…" onPress={send} />
              <Pressable testID="reset-to-login-link" onPress={toLogin} style={styles.link} accessibilityRole="button">
                <AppText size={15} weight="medium" color={colors.brand}>Back to log in</AppText>
              </Pressable>
            </View>
          </View>
        )}
      </KeyboardAwareScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  back: { marginLeft: t.spacing.md, marginBottom: t.spacing.sm, width: 40, height: 40, justifyContent: 'center' },
  scroll: { paddingHorizontal: t.spacing.xl, flexGrow: 1 },
  badge: {
    width: 64, height: 64, borderRadius: 20, backgroundColor: t.colors.brandTertiary,
    alignItems: 'center', justifyContent: 'center', marginTop: t.spacing.lg,
  },
  title: { marginTop: t.spacing.lg },
  subtitle: { marginTop: t.spacing.xs, marginBottom: t.spacing.lg, lineHeight: 24 },
  hint: { marginBottom: t.spacing.xl, lineHeight: 21 },
  notice: { marginBottom: t.spacing.lg },
  form: { gap: t.spacing.lg },
  link: { alignItems: 'center', paddingVertical: t.spacing.sm },
}));
