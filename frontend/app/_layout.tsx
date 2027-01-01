import 'react-native-gesture-handler';
import React, { useCallback, useEffect, useState } from 'react';
import { View, ActivityIndicator, Text, Pressable, useColorScheme, Platform } from 'react-native';
import { Stack, usePathname, useRootNavigationState, useRouter, useSegments, type Href } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { KeyboardProvider } from 'react-native-keyboard-controller';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useFonts } from 'expo-font';
import * as SplashScreen from 'expo-splash-screen';
import * as Notifications from 'expo-notifications';
import { AuthProvider, useAuth } from '@/src/auth/AuthContext';
import { PreferencesProvider, usePreferences } from '@/src/i18n/PreferencesProvider';
import { ToastProvider } from '@/src/components/Toast';
import * as SystemUI from 'expo-system-ui';
import { colors as lightColors, darkColors, FONT_FILES, ThemeProvider, useTheme } from '@/src/theme';
import { resolveScheme, statusBarStyle } from '@/src/utils/appearance';
import { createSplashGuard, isLanded, isStalled, navTarget, routeFor } from '@/src/startup/startup';
import { BUILD_ID, DIAGNOSTIC_BANNER, diag, trace } from '@/src/startup/trace';
import { DiagnosticBanner, StallPanel } from '@/src/startup/StartupDiagnostics';
import { shouldRetryQuery } from '@/src/utils/requestPolicy';
import {
  configureForegroundNotifications,
  extractReminderDeepLink,
  isNativeNotificationsSupported,
} from '@/src/utils/expoNotificationsDriver';

trace.mark('app.init', { build: BUILD_ID });
configureForegroundNotifications();

// Record uncaught JS errors in the startup trace (message only), then defer to the default handler.
const errorUtils = (globalThis as any).ErrorUtils;
if (errorUtils?.getGlobalHandler && errorUtils?.setGlobalHandler) {
  const previous = errorUtils.getGlobalHandler();
  errorUtils.setGlobalHandler((error: any, isFatal?: boolean) => {
    trace.mark('js.error', { message: String(error?.message ?? error), fatal: !!isFatal });
    previous?.(error, isFatal);
  });
}
SplashScreen.preventAutoHideAsync().then(
  () => trace.mark('splash.prevent'),
  () => trace.mark('splash.prevent.failed'),
);
/** Hard limit for the native splash screen: it is hidden by this time whatever else happens. */
const SPLASH_MAX_MS = 4000;
const splash = createSplashGuard(
  () => SplashScreen.hideAsync().then(() => trace.mark('splash.hide'), () => trace.mark('splash.hide.failed')),
  SPLASH_MAX_MS,
  () => trace.mark('splash.hide.timeout'),
);

const queryClient = new QueryClient({
  // One more try only for offline, timeout and server errors; a 4xx answer is shown at once.
  defaultOptions: { queries: { retry: (n, e) => shouldRetryQuery(n, e), staleTime: 30_000, refetchOnWindowFocus: false } },
});

class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { hasError: boolean }> {
  state = { hasError: false };
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  componentDidCatch(error: Error) {
    trace.mark('react.error', { message: String(error?.message ?? error) });
  }
  render() {
    if (this.state.hasError) {
      // Plain RN text: custom fonts/components may be what failed. Light colours: the theme
      // provider may be what failed.
      return (
        <View style={{ flex: 1, backgroundColor: lightColors.surface, alignItems: 'center', justifyContent: 'center', padding: 32 }}>
          <Text style={{ fontSize: 20, fontWeight: '600', color: lightColors.onSurface, marginBottom: 8 }}>Something went wrong</Text>
          <Text style={{ fontSize: 15, color: lightColors.muted, textAlign: 'center', marginBottom: 24 }}>
            Vocabist hit an unexpected problem. Your progress is saved on the server.
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => this.setState({ hasError: false })}
            style={{ backgroundColor: lightColors.brand, paddingHorizontal: 24, paddingVertical: 12, borderRadius: 12 }}
          >
            <Text style={{ color: lightColors.onBrand, fontSize: 16, fontWeight: '600' }}>Try again</Text>
          </Pressable>
        </View>
      );
    }
    return this.props.children;
  }
}

/** Covers the always-mounted navigator while startup is not finished. */
const OVERLAY = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, zIndex: 100, elevation: 100 } as const;

/** Show the stall diagnostic after this long in one state without reaching a screen. */
const STALL_LIMITS = { bootingMs: 45_000, readyMs: 8_000 };

function Loading() {
  const { colors } = useTheme();
  // If startup is slow (cold server, weak signal) say so instead of spinning silently.
  const [slow, setSlow] = useState(false);
  const [stuckAt, setStuckAt] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 6000);
    // After a long wait show the last startup phase (no secrets) so a stuck device can be diagnosed.
    const t2 = setTimeout(() => setStuckAt(trace.last()?.phase ?? 'none'), 15000);
    return () => {
      clearTimeout(t);
      clearTimeout(t2);
    };
  }, []);
  return (
    <View
      testID="startup-loading"
      style={{ ...OVERLAY, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface, padding: 32 }}
    >
      <ActivityIndicator color={colors.brand} />
      {slow ? (
        <Text style={{ marginTop: 16, fontSize: 14, color: colors.muted, textAlign: 'center' }}>Still connecting…</Text>
      ) : null}
      {stuckAt ? (
        <Text style={{ marginTop: 8, fontSize: 12, color: colors.muted, textAlign: 'center' }}>Startup phase: {stuckAt}</Text>
      ) : null}
    </View>
  );
}

/** Shown when startup could not reach the server. The saved sign-in is kept. */
function ConnectionError({ onRetry }: { onRetry: () => void }) {
  const { colors } = useTheme();
  return (
    <View
      testID="connection-error"
      style={{ ...OVERLAY, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', padding: 32 }}
    >
      <Text style={{ fontSize: 20, fontWeight: '600', color: colors.onSurface, marginBottom: 8, textAlign: 'center' }}>
        No connection
      </Text>
      <Text style={{ fontSize: 15, color: colors.muted, textAlign: 'center', marginBottom: 24 }}>
        Unable to connect. Check your internet connection and try again.
      </Text>
      <Pressable
        testID="connection-retry"
        accessibilityRole="button"
        accessibilityLabel="Retry"
        onPress={onRetry}
        style={{ backgroundColor: colors.brand, paddingHorizontal: 24, paddingVertical: 12, borderRadius: 12 }}
      >
        <Text style={{ color: colors.onBrand, fontSize: 16, fontWeight: '600' }}>Retry</Text>
      </Pressable>
    </View>
  );
}

function RootNav({ fontsReady }: { fontsReady: boolean }) {
  const { colors } = useTheme();
  const { user, status, retry } = useAuth();
  const segments = useSegments();
  const pathname = usePathname();
  const router = useRouter();
  // The root navigator reports a state (with a key) once it is mounted and able to navigate.
  const navState = useRootNavigationState();
  const navReady = !!navState?.key;
  // Typed routes can narrow segments to a short tuple; read it as a plain list.
  const segs = segments as readonly string[];
  const first = segs[0] as string | undefined;
  const second = segs[1] as string | undefined;

  useEffect(() => {
    diag.set('status', status);
    diag.set('signedIn', !!user);
    diag.set('navReady', navReady);
    diag.set('pathname', pathname);
    diag.set('segment', first ?? '/');
  }, [status, user, navReady, pathname, first]);

  useEffect(() => {
    trace.mark(navReady ? 'nav.ready' : 'nav.not_ready');
  }, [navReady]);

  const navigate = useCallback((target: string, why: string) => {
    try {
      router.replace(target as Href);
      trace.mark('nav.replace', { to: target, why });
    } catch (e) {
      trace.mark('nav.replace.error', { to: target, why, message: String((e as Error)?.message ?? e) });
    }
  }, [router]);

  // The single owner of startup navigation. Waits for the navigator, then routes from wherever the app is.
  useEffect(() => {
    if (status !== 'ready') return;
    const target = navTarget(status, user, first, navReady, second);
    trace.mark('nav.decision', { at: first ?? '/', to: target ?? 'stay', navReady, signedIn: !!user });
    if (target) navigate(target, 'guard');
  }, [user, status, first, second, navReady, navigate]);

  // Handle reminder notification taps (both warm foreground/background and cold launch).
  const handledNotifRef = React.useRef<string | null>(null);
  useEffect(() => {
    if (!isNativeNotificationsSupported() || !navReady || status !== 'ready' || !user) return;
    const handleResponse = (response: Notifications.NotificationResponse | null | undefined) => {
      const target = extractReminderDeepLink(response);
      if (!target || !response) return;
      const key = `${response.notification.request.identifier}:${response.actionIdentifier}`;
      if (handledNotifRef.current === key) return;
      handledNotifRef.current = key;
      try {
        router.push(target as Href);
        trace.mark('notification.open', { to: target });
      } catch {
        /* ignore if navigator isn't ready */
      }
    };
    const sub = Notifications.addNotificationResponseReceivedListener(handleResponse);
    if (Platform.OS !== 'web') {
      void Notifications.getLastNotificationResponseAsync().then(handleResponse).catch(() => {});
    }
    return () => sub.remove();
  }, [navReady, status, user, router]);

  const landed = isLanded(status, pathname);
  useEffect(() => {
    if (landed) trace.mark('startup.complete', { path: pathname });
    // Mark only when landing first happens, not on every later navigation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [landed]);

  // Stall detection: time in the current status without reaching a screen.
  // Reset in the same render the status changes (an effect would lag one render behind).
  const [since, setSince] = useState(() => ({ status, at: Date.now() }));
  // Runs only when the status changes, to time-stamp the new status.
  // eslint-disable-next-line react-hooks/purity
  if (since.status !== status) setSince({ status, at: Date.now() });
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (landed) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [landed]);
  const stalled = since.status === status && isStalled(now - since.at, status, landed, STALL_LIMITS);
  useEffect(() => {
    if (stalled) trace.mark('startup.stalled', { status, navReady, path: pathname });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stalled]);

  const continueTarget = status === 'ready' ? routeFor('ready', user, undefined) : null;

  return (
    <View style={{ flex: 1 }}>
      {/* Mounted from the first render: Expo Router needs the root navigator before any navigation. */}
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.surface } }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="(auth)" />
        <Stack.Screen name="onboarding" />
        <Stack.Screen name="(tabs)" />
        <Stack.Screen name="session" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
        <Stack.Screen name="paywall" options={{ presentation: 'modal', animation: 'slide_from_bottom' }} />
        <Stack.Screen name="word/[id]" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="exam/[slug]" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="exams" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="progress" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="preferences" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="settings/learning" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="settings/account" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="settings/support" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="settings/photo" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="raman" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="games/index" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="games/play/[gameId]" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
        <Stack.Screen name="library/collection/[id]" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="library/word/[id]" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="library/import" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="offline" options={{ animation: 'slide_from_right' }} />
        <Stack.Screen name="social/index" options={{ animation: 'slide_from_right' }} />
      </Stack>
      {status === 'booting' || !fontsReady ? <Loading /> : null}
      {status === 'unreachable' ? <ConnectionError onRetry={retry} /> : null}
      {stalled ? (
        <StallPanel
          onRetry={() => {
            trace.mark('startup.stall.retry');
            const t = Date.now();
            setSince({ status, at: t });
            setNow(t);
            if (status === 'ready' && continueTarget) navigate(continueTarget, 'stall-retry');
            else retry();
          }}
          onContinue={continueTarget ? () => navigate(continueTarget, 'stall-continue') : null}
          continueLabel={user ? 'Open Home' : 'Sign in'}
        />
      ) : null}
    </View>
  );
}

/**
 * Light, dark or the phone's setting (Settings → Appearance). useColorScheme() re-renders when
 * the phone switches while the app is open, so "System" follows it live. The status bar icons
 * and the native window background (seen behind transitions and the keyboard) follow too.
 */
function AppearanceRoot({ children }: { children: React.ReactNode }) {
  const { prefs } = usePreferences();
  const device = useColorScheme();
  const scheme = resolveScheme(prefs.appearance, device);
  useEffect(() => {
    trace.mark('appearance', { scheme });
    SystemUI.setBackgroundColorAsync(scheme === 'dark' ? darkColors.surface : lightColors.surface).catch(() => {});
  }, [scheme]);
  return (
    <ThemeProvider scheme={scheme}>
      <StatusBar style={statusBarStyle(scheme)} />
      {children}
    </ThemeProvider>
  );
}

export default function RootLayout() {
  // DM Sans + Outfit (src/theme.ts FONT_FILES). The loading overlay stays until they
  // are ready, so no screen is ever drawn in a fallback font and then re-laid out.
  const [fontsLoaded, fontError] = useFonts(FONT_FILES);

  // Fonts never block rendering: the navigator mounts immediately and the loading overlay
  // stays until fonts are loaded, have failed, or the wait limit passed (system fonts then).
  const [fontWaitOver, setFontWaitOver] = useState(false);
  useEffect(() => {
    trace.mark('react.root.mounted');
    // The first React frame is on screen: hand over from the native splash right away.
    splash.release();
    const t = setTimeout(() => setFontWaitOver(true), SPLASH_MAX_MS - 500);
    return () => clearTimeout(t);
  }, []);
  const fontsReady = fontsLoaded || !!fontError || fontWaitOver;
  const fontTraceSent = React.useRef(false);
  useEffect(() => {
    if (fontTraceSent.current) return;
    if (fontsLoaded) {
      fontTraceSent.current = true;
      trace.mark('fonts.loaded');
    } else if (fontError) {
      fontTraceSent.current = true;
      trace.mark('fonts.error', { message: String(fontError?.message ?? fontError) });
    } else if (fontWaitOver) {
      fontTraceSent.current = true;
      trace.mark('fonts.timeout');
    }
  }, [fontsLoaded, fontError, fontWaitOver]);

  return (
    <View style={{ flex: 1 }}>
    <ErrorBoundary>
      <GestureHandlerRootView style={{ flex: 1 }}>
        <SafeAreaProvider>
          <KeyboardProvider>
            <QueryClientProvider client={queryClient}>
              <AuthProvider>
                {/* Renders children immediately with defaults; never delays startup. */}
                <PreferencesProvider>
                  <AppearanceRoot>
                    <ToastProvider>
                      <RootNav fontsReady={fontsReady} />
                    </ToastProvider>
                  </AppearanceRoot>
                </PreferencesProvider>
              </AuthProvider>
            </QueryClientProvider>
          </KeyboardProvider>
        </SafeAreaProvider>
      </GestureHandlerRootView>
    </ErrorBoundary>
    {/* Outside the error boundary so it stays visible even if the app tree fails. */}
    {DIAGNOSTIC_BANNER ? <DiagnosticBanner /> : null}
    </View>
  );
}
