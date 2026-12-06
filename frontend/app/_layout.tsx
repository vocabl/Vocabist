import 'react-native-gesture-handler';
import React, { useEffect, useState } from 'react';
import { View, ActivityIndicator, Text, Pressable } from 'react-native';
import { Stack, useRouter, useSegments, type Href } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { KeyboardProvider } from 'react-native-keyboard-controller';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useFonts } from 'expo-font';
import * as SplashScreen from 'expo-splash-screen';
import { AuthProvider, useAuth } from '@/src/auth/AuthContext';
import { ToastProvider } from '@/src/components/Toast';
import { colors } from '@/src/theme';
import { createSplashGuard, routeFor } from '@/src/startup/startup';
import { trace } from '@/src/startup/trace';

trace.mark('app.init');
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
  defaultOptions: { queries: { retry: 1, staleTime: 30_000, refetchOnWindowFocus: false } },
});

class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { hasError: boolean }> {
  state = { hasError: false };
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  render() {
    if (this.state.hasError) {
      // Plain RN text: custom fonts/components may be what failed.
      return (
        <View style={{ flex: 1, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', padding: 32 }}>
          <Text style={{ fontSize: 20, fontWeight: '600', color: colors.onSurface, marginBottom: 8 }}>Something went wrong</Text>
          <Text style={{ fontSize: 15, color: colors.muted, textAlign: 'center', marginBottom: 24 }}>
            Vocabist hit an unexpected problem. Your progress is saved on the server.
          </Text>
          <Pressable
            accessibilityRole="button"
            onPress={() => this.setState({ hasError: false })}
            style={{ backgroundColor: colors.brand, paddingHorizontal: 24, paddingVertical: 12, borderRadius: 12 }}
          >
            <Text style={{ color: colors.onBrand, fontSize: 16, fontWeight: '600' }}>Try again</Text>
          </Pressable>
        </View>
      );
    }
    return this.props.children;
  }
}

function Loading() {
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
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface, padding: 32 }}>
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
  return (
    <View
      testID="connection-error"
      style={{ flex: 1, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center', padding: 32 }}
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

function RootNav() {
  const { user, status, retry } = useAuth();
  const segments = useSegments();
  const router = useRouter();

  const first = segments[0] as string | undefined;
  useEffect(() => {
    if (status !== 'ready') return;
    const target = routeFor(status, user, first);
    trace.mark('nav.decision', { at: first ?? '/', to: target ?? 'stay', signedIn: !!user });
    if (target) router.replace(target as Href);
  }, [user, status, first, router]);

  useEffect(() => {
    if (status === 'ready') trace.mark('startup.complete', { signedIn: !!user });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  if (status === 'booting') return <Loading />;
  if (status === 'unreachable') return <ConnectionError onRetry={retry} />;

  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.surface } }}>
      <Stack.Screen name="(auth)" />
      <Stack.Screen name="onboarding" />
      <Stack.Screen name="(tabs)" />
      <Stack.Screen name="session" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
      <Stack.Screen name="paywall" options={{ presentation: 'modal', animation: 'slide_from_bottom' }} />
      <Stack.Screen name="word/[id]" options={{ animation: 'slide_from_right' }} />
      <Stack.Screen name="exam/[slug]" options={{ animation: 'slide_from_right' }} />
      <Stack.Screen name="exams" options={{ animation: 'slide_from_right' }} />
      <Stack.Screen name="progress" options={{ animation: 'slide_from_right' }} />
    </Stack>
  );
}

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts({
    'PlusJakartaSans-Regular': require('../assets/fonts/PlusJakartaSans-Regular.ttf'),
    'PlusJakartaSans-Medium': require('../assets/fonts/PlusJakartaSans-Medium.ttf'),
    'PlusJakartaSans-SemiBold': require('../assets/fonts/PlusJakartaSans-SemiBold.ttf'),
  });

  // Fonts must never keep the app blank: a font error, or waiting too long, falls back to
  // system fonts. The native splash screen is also force-hidden by `splash` after SPLASH_MAX_MS.
  const [fontWaitOver, setFontWaitOver] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setFontWaitOver(true), SPLASH_MAX_MS - 500);
    return () => clearTimeout(t);
  }, []);
  const fontsReady = fontsLoaded || !!fontError || fontWaitOver;
  useEffect(() => {
    if (fontsLoaded) trace.mark('fonts.loaded');
    else if (fontError) trace.mark('fonts.error');
    else if (fontWaitOver) trace.mark('fonts.timeout');
    if (fontsReady) splash.release();
  }, [fontsLoaded, fontError, fontWaitOver, fontsReady]);

  if (!fontsReady) return null;

  return (
    <ErrorBoundary>
      <GestureHandlerRootView style={{ flex: 1 }}>
        <SafeAreaProvider>
          <KeyboardProvider>
            <QueryClientProvider client={queryClient}>
              <AuthProvider>
                <ToastProvider>
                  <StatusBar style="dark" />
                  <RootNav />
                </ToastProvider>
              </AuthProvider>
            </QueryClientProvider>
          </KeyboardProvider>
        </SafeAreaProvider>
      </GestureHandlerRootView>
    </ErrorBoundary>
  );
}
