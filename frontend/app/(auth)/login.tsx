import React, { useRef, useState } from 'react';
import { View, Pressable, type TextInput } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Input } from '@/src/components/Input';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { useAuth } from '@/src/auth/AuthContext';
import { GoogleSignInButton } from '@/src/auth/GoogleSignInButton';
import { ApiError } from '@/src/api/client';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';
import { emailError, loginFormValid, loginPasswordError, normalizeEmail } from '@/src/auth/authValidation';

type Touched = { email: boolean; password: boolean };

export default function Login() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { signInEmail } = useAuth();

  const passwordRef = useRef<TextInput>(null);
  const submittingRef = useRef(false);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [touched, setTouched] = useState<Touched>({ email: false, password: false });
  const [submitAttempted, setSubmitAttempted] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [googleAvailable, setGoogleAvailable] = useState(false);

  const emailErr = (touched.email || submitAttempted) ? emailError(email) : null;
  const passwordErr = (touched.password || submitAttempted) ? loginPasswordError(password) : null;
  const canSubmit = !loading && loginFormValid(email, password);

  const submit = async () => {
    if (submittingRef.current || loading) return;
    setSubmitAttempted(true);
    setFormError(null);
    if (!loginFormValid(email, password)) return;

    submittingRef.current = true;
    setLoading(true);
    try {
      await signInEmail(normalizeEmail(email), password);
    } catch (e) {
      setFormError(e instanceof ApiError ? e.message : 'Unable to log in. Please check your details and try again.');
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <View style={styles.topBar}>
        <Pressable
          testID="back-button"
          onPress={() => (router.canGoBack() ? router.back() : router.replace('/(auth)/welcome' as Href))}
          style={({ pressed }) => [styles.back, pressed && { opacity: 0.7 }]}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Back"
        >
          <Icon name="chevron-left" size={24} color={colors.onSurface} />
        </Pressable>
      </View>

      <KeyboardAwareScrollView
        bottomOffset={24}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 28 }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.header}>
          <AppText variant="display" accessibilityRole="header">Welcome back</AppText>
          <AppText variant="body" color={colors.muted} style={styles.subtitle}>
            Log in to pick up your daily plan, reviews and saved vocabulary.
          </AppText>
        </View>

        <View style={styles.card}>
          <View style={styles.form}>
            <Input
              testID="email-input"
              label="Email address"
              icon="email-outline"
              placeholder="you@example.com"
              autoCapitalize="none"
              autoCorrect={false}
              autoComplete="email"
              textContentType="emailAddress"
              keyboardType="email-address"
              returnKeyType="next"
              onSubmitEditing={() => passwordRef.current?.focus()}
              blurOnSubmit={false}
              value={email}
              error={emailErr ?? undefined}
              onBlur={() => setTouched((t) => ({ ...t, email: true }))}
              onChangeText={(v: string) => { setEmail(v); setFormError(null); }}
            />

            <View>
              <Input
                ref={passwordRef}
                testID="password-input"
                label="Password"
                icon="lock-outline"
                placeholder="Your password"
                isPassword
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="current-password"
                textContentType="password"
                returnKeyType="done"
                onSubmitEditing={submit}
                value={password}
                error={passwordErr ?? undefined}
                onBlur={() => setTouched((t) => ({ ...t, password: true }))}
                onChangeText={(v: string) => { setPassword(v); setFormError(null); }}
              />
              <Pressable
                testID="forgot-password-link"
                accessibilityRole="link"
                accessibilityLabel="Forgot password?"
                hitSlop={8}
                onPress={() => router.push({ pathname: '/(auth)/forgot-password', params: email.trim() ? { email: email.trim() } : {} } as Href)}
                style={styles.forgot}
              >
                <AppText size={14} weight="medium" color={colors.brand}>Forgot password?</AppText>
              </Pressable>
            </View>

            {formError ? <InlineNotice testID="login-error" message={formError} /> : null}

            <Button
              testID="login-submit-button"
              label="Log in"
              loading={loading}
              disabled={!canSubmit && !submitAttempted}
              onPress={submit}
              style={{ marginTop: 4 }}
            />

            {googleAvailable ? (
              <View style={styles.dividerRow}>
                <View style={styles.dividerLine} />
                <AppText variant="caption" color={colors.muted}>or</AppText>
                <View style={styles.dividerLine} />
              </View>
            ) : null}
            <GoogleSignInButton onAvailabilityChange={setGoogleAvailable} />
          </View>
        </View>

        <Pressable
          testID="go-to-register-button"
          onPress={() => router.replace('/(auth)/register')}
          accessibilityRole="button"
          style={styles.link}
        >
          <AppText variant="body" color={colors.muted}>New to Vocabist? </AppText>
          <AppText variant="bodyStrong" color={colors.brand}>Create account</AppText>
        </Pressable>
      </KeyboardAwareScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: t.spacing.lg,
    marginBottom: t.spacing.sm,
  },
  back: {
    width: t.layout.minTouch,
    height: t.layout.minTouch,
    borderRadius: t.radius.pill,
    borderWidth: 1.5,
    borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  scroll: { paddingHorizontal: t.layout.screenPadding, flexGrow: 1 },
  header: { marginTop: t.spacing.md, marginBottom: t.spacing.lg },
  subtitle: { marginTop: 6, lineHeight: 22 },
  card: {
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    borderBottomWidth: 3,
    borderColor: t.colors.border,
    backgroundColor: t.colors.surfaceSecondary,
    padding: t.spacing.lg,
    ...t.shadow.sm,
  },
  form: { gap: t.spacing.lg },
  forgot: { alignSelf: 'flex-end', marginTop: t.spacing.sm, paddingVertical: 6, minHeight: 36, justifyContent: 'center' },
  dividerRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  dividerLine: { flex: 1, height: 1, backgroundColor: t.colors.divider },
  link: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    minHeight: t.layout.minTouch,
    marginTop: t.spacing.xl,
  },
}));
