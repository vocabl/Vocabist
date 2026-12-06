import 'react-native-gesture-handler';
import React, { useEffect, useState } from 'react';
import { View, ActivityIndicator, Text, Pressable } from 'react-native';
import { Stack, useRouter, useSegments } from 'expo-router';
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

SplashScreen.preventAutoHideAsync().catch(() => {});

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
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(t);
  }, []);
  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.surface, padding: 32 }}>
      <ActivityIndicator color={colors.brand} />
      {slow ? (
        <Text style={{ marginTop: 16, fontSize: 14, color: colors.muted, textAlign: 'center' }}>Still connecting…</Text>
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

  useEffect(() => {
    if (status !== 'ready') return;
    const root = segments[0];
    const inAuth = root === '(auth)';
    const inOnboarding = root === 'onboarding';
    if (!user && !inAuth) {
      router.replace('/(auth)/welcome');
    } else if (user && !user.onboarded && !inOnboarding) {
      router.replace('/onboarding');
    } else if (user && user.onboarded && (inAuth || inOnboarding)) {
      router.replace('/(tabs)/home');
    }
  }, [user, status, segments, router]);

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

  // A font failure must not leave the splash/blank screen up forever; fall back to system fonts.
  const fontsReady = fontsLoaded || !!fontError;
  useEffect(() => {
    if (fontsReady) SplashScreen.hideAsync().catch(() => {});
  }, [fontsReady]);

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
