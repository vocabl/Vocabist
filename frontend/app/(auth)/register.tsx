import React, { useEffect, useRef, useState } from 'react';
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
import { storage } from '@/src/utils/storage';
import { DRAFT_KEY, estimatedWordsPerDay, usableDraft, type OnboardingDraft } from '@/src/i18n/preferences';
import {
  emailError, isEmailAlreadyRegistered, nameError, normalizeEmail, passwordRequirements,
  registerFormValid, registerPasswordError,
} from '@/src/auth/authValidation';

type Touched = { name: boolean; email: boolean; password: boolean };

export default function Register() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { signUpEmail } = useAuth();

  const emailRef = useRef<TextInput>(null);
  const passwordRef = useRef<TextInput>(null);
  const submittingRef = useRef(false);

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [touched, setTouched] = useState<Touched>({ name: false, email: false, password: false });
  const [submitAttempted, setSubmitAttempted] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [emailTaken, setEmailTaken] = useState(false);
  const [loading, setLoading] = useState(false);
  const [slowSignup, setSlowSignup] = useState(false);
  const [googleAvailable, setGoogleAvailable] = useState(false);
  const [savedPlan, setSavedPlan] = useState<OnboardingDraft | null>(null);
  const slowTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let alive = true;
    storage.getJSON(DRAFT_KEY)
      .then((d) => {
        if (alive && usableDraft(d)) setSavedPlan(d);
      })
      .catch(() => {});
    return () => {
      alive = false;
      if (slowTimerRef.current) clearTimeout(slowTimerRef.current);
    };
  }, []);

  const nameErr = (touched.name || submitAttempted) ? nameError(name) : null;
  const emailErr = (touched.email || submitAttempted) ? emailError(email) : null;
  const passwordErr = (touched.password || submitAttempted) ? registerPasswordError(password) : null;
  const reqs = passwordRequirements(password);
  const canSubmit = !loading && registerFormValid(name, email, password);

  const submit = async () => {
    if (submittingRef.current || loading) return;
    setSubmitAttempted(true);
    setFormError(null);
    setEmailTaken(false);
    if (!registerFormValid(name, email, password)) return;

    submittingRef.current = true;
    setLoading(true);
    setSlowSignup(false);
    if (slowTimerRef.current) clearTimeout(slowTimerRef.current);
    slowTimerRef.current = setTimeout(() => setSlowSignup(true), 3500);
    try {
      await signUpEmail(normalizeEmail(email), password, name.trim());
    } catch (e) {
      let msg = 'Could not create your account. Please try again.';
      let status: number | null = null;
      if (e instanceof ApiError) {
        status = e.status;
        if (e.code === 'timeout') {
          msg = 'Account creation timed out. Please check your connection and try again.';
        } else if (e.network) {
          msg = "Can't reach the server right now. Check your connection and try again.";
        } else {
          msg = e.message;
        }
      }
      setFormError(msg);
      setEmailTaken(isEmailAlreadyRegistered(status, msg));
    } finally {
      if (slowTimerRef.current) {
        clearTimeout(slowTimerRef.current);
        slowTimerRef.current = null;
      }
      submittingRef.current = false;
      setSlowSignup(false);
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
        <View style={styles.topBadge}>
          <Icon name="shield-check-outline" size={14} color={colors.accent} />
          <AppText variant="overline" color={colors.muted}>Private & secure</AppText>
        </View>
      </View>

      <KeyboardAwareScrollView
        bottomOffset={24}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 28 }]}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.header}>
          <AppText variant="display" accessibilityRole="header">Create your account</AppText>
          <AppText variant="body" color={colors.muted} style={styles.subtitle}>
            Save your vocabulary progress, reviews and personal preferences across sessions.
          </AppText>
        </View>

        {savedPlan ? (
          <View style={styles.planBanner} testID="register-saved-plan">
            <View style={styles.planIcon}>
              <Icon name="bookmark-check-outline" size={18} color={colors.brand} />
            </View>
            <View style={{ flex: 1 }}>
              <AppText variant="label" color={colors.onSurface}>Your learning plan is ready</AppText>
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 1 }}>
                {`${savedPlan.level ?? 'B1'} · ${savedPlan.daily_minutes} min/day (~${estimatedWordsPerDay(savedPlan.daily_minutes)} words) — applied as soon as you sign up.`}
              </AppText>
            </View>
          </View>
        ) : null}

        <View style={styles.card}>
          <View style={styles.form}>
            <Input
              testID="name-input"
              label="Full name"
              icon="account-outline"
              placeholder="Your name"
              autoCapitalize="words"
              autoCorrect={false}
              autoComplete="name"
              textContentType="name"
              returnKeyType="next"
              onSubmitEditing={() => emailRef.current?.focus()}
              blurOnSubmit={false}
              value={name}
              error={nameErr ?? undefined}
              onBlur={() => setTouched((t) => ({ ...t, name: true }))}
              onChangeText={(v: string) => { setName(v); setFormError(null); }}
            />

            <Input
              ref={emailRef}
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
              onChangeText={(v: string) => { setEmail(v); setFormError(null); setEmailTaken(false); }}
            />

            <View style={{ gap: 8 }}>
              <Input
                ref={passwordRef}
                testID="password-input"
                label="Password"
                icon="lock-outline"
                placeholder="At least 6 characters"
                isPassword
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="new-password"
                textContentType="newPassword"
                returnKeyType="done"
                onSubmitEditing={submit}
                value={password}
                error={passwordErr ?? undefined}
                onBlur={() => setTouched((t) => ({ ...t, password: true }))}
                onChangeText={(v: string) => { setPassword(v); setFormError(null); }}
              />

              <View style={styles.reqList} testID="password-requirements">
                {reqs.map((r) => (
                  <View key={r.id} style={styles.reqRow}>
                    <Icon
                      name={r.met ? 'check-circle' : 'circle-outline'}
                      size={14}
                      color={r.met ? colors.success : colors.muted}
                    />
                    <AppText variant="caption" color={r.met ? colors.success : colors.muted}>
                      {r.label}
                    </AppText>
                  </View>
                ))}
              </View>
            </View>

            {formError ? (
              <InlineNotice
                testID="register-error"
                message={formError}
                action={emailTaken ? { label: 'Log in', onPress: () => router.replace('/(auth)/login'), testID: 'register-existing-login' } : undefined}
              />
            ) : null}

            <Button
              testID="register-submit-button"
              label="Create account"
              loading={loading}
              loadingLabel={slowSignup ? 'Still creating account…' : 'Creating account…'}
              disabled={!canSubmit && !submitAttempted}
              onPress={submit}
              style={{ marginTop: 4 }}
            />
            {slowSignup && loading ? (
              <AppText variant="caption" color={colors.muted} style={{ textAlign: 'center' }} testID="register-slow-note">
                This is taking a little longer than usual. Please wait while the server wakes up…
              </AppText>
            ) : null}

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

        <View style={styles.metaNote}>
          <Icon name="email-outline" size={15} color={colors.muted} />
          <AppText variant="caption" color={colors.muted} style={{ flex: 1, lineHeight: 18 }}>
            We&apos;ll send a confirmation link to verify your email address. You can start learning straight away.
          </AppText>
        </View>

        <View style={styles.legalRow}>
          <AppText variant="caption" color={colors.muted}>By creating an account, you agree to our </AppText>
          <Pressable onPress={() => router.push('/legal/terms' as Href)} hitSlop={6} accessibilityRole="link">
            <AppText variant="caption" color={colors.brand} style={styles.legalLink}>Terms</AppText>
          </Pressable>
          <AppText variant="caption" color={colors.muted}> and </AppText>
          <Pressable onPress={() => router.push('/legal/privacy' as Href)} hitSlop={6} accessibilityRole="link">
            <AppText variant="caption" color={colors.brand} style={styles.legalLink}>Privacy Policy</AppText>
          </Pressable>
          <AppText variant="caption" color={colors.muted}>.</AppText>
        </View>

        <Pressable
          testID="go-to-login-button"
          onPress={() => router.replace('/(auth)/login')}
          accessibilityRole="button"
          style={styles.link}
        >
          <AppText variant="body" color={colors.muted}>Already have an account? </AppText>
          <AppText variant="bodyStrong" color={colors.brand}>Log in</AppText>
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
    justifyContent: 'space-between',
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
  topBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1.5,
    borderColor: t.colors.border,
  },
  scroll: { paddingHorizontal: t.layout.screenPadding, flexGrow: 1 },
  header: { marginTop: t.spacing.md, marginBottom: t.spacing.lg },
  subtitle: { marginTop: 6, lineHeight: 22 },
  planBanner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    padding: t.spacing.md,
    marginBottom: t.spacing.lg,
    borderRadius: t.radius.lg,
    backgroundColor: t.colors.brandTertiary,
  },
  planIcon: {
    width: 38,
    height: 38,
    borderRadius: t.radius.sm,
    backgroundColor: t.colors.surfaceSecondary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  card: {
    paddingTop: t.spacing.xs,
  },
  form: { gap: t.spacing.lg },
  reqList: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.md, paddingLeft: 2 },
  reqRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  dividerRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  dividerLine: { flex: 1, height: 1, backgroundColor: t.colors.divider },
  metaNote: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: t.spacing.sm,
    marginTop: t.spacing.lg,
    paddingHorizontal: 4,
  },
  legalRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    marginTop: t.spacing.md,
    paddingHorizontal: 8,
  },
  legalLink: { textDecorationLine: 'underline' },
  link: {
    flexDirection: 'row',
    justifyContent: 'center',
    alignItems: 'center',
    minHeight: t.layout.minTouch,
    marginTop: t.spacing.md,
  },
}));
