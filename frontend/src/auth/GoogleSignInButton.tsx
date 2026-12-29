import React, { useEffect, useState } from 'react';
import { Platform } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import * as Google from 'expo-auth-session/providers/google';
import { Button } from '@/src/components/Button';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { useAuth } from '@/src/auth/AuthContext';

WebBrowser.maybeCompleteAuthSession();

// OAuth client IDs are public identifiers (not secrets). They come from the
// build environment; without them the button is not shown.
const IOS_ID = process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID;
const ANDROID_ID = process.env.EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID;
const WEB_ID = process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID;

function clientIdForPlatform(): string | undefined {
  if (Platform.OS === 'ios') return IOS_ID;
  if (Platform.OS === 'android') return ANDROID_ID;
  return WEB_ID;
}

/** Renders "Continue with Google" only when this build and the server both support it. */
export function GoogleSignInButton({ onAvailabilityChange }: { onAvailabilityChange?: (available: boolean) => void } = {}) {
  const [serverEnabled, setServerEnabled] = useState(false);
  const hasClientId = !!clientIdForPlatform();
  useEffect(() => {
    let alive = true;
    if (!hasClientId) {
      onAvailabilityChange?.(false);
      return;
    }
    api<{ google: boolean }>('/auth/providers', { auth: false, timeoutMs: 8000 })
      .then((p) => {
        if (!alive) return;
        const ok = !!p.google;
        setServerEnabled(ok);
        onAvailabilityChange?.(ok);
      })
      .catch(() => {
        if (!alive) return;
        setServerEnabled(false);
        onAvailabilityChange?.(false);
      });
    return () => { alive = false; };
  }, [hasClientId, onAvailabilityChange]);
  if (!hasClientId || !serverEnabled) return null;
  return <GoogleButtonInner />;
}

function GoogleButtonInner() {
  const { signInGoogleIdToken } = useAuth();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [request, , promptAsync] = Google.useIdTokenAuthRequest({
    iosClientId: IOS_ID,
    androidClientId: ANDROID_ID,
    webClientId: WEB_ID,
  });

  const onPress = async () => {
    setBusy(true);
    try {
      const result = await promptAsync();
      if (result.type !== 'success') {
        if (result.type === 'error') toast.show('Google sign-in failed. Try again.', 'error');
        return;
      }
      const idToken = result.params?.id_token || result.authentication?.idToken;
      if (!idToken) throw new Error('no id token');
      await signInGoogleIdToken(idToken);
    } catch {
      toast.show('Google sign-in failed. Try again.', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Button
      testID="google-signin-button"
      label="Continue with Google"
      variant="ghost"
      icon="google"
      loading={busy}
      disabled={!request}
      onPress={onPress}
    />
  );
}
