import React, { useState } from 'react';
import { View, Pressable } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Input } from '@/src/components/Input';
import { Icon } from '@/src/components/Icon';
import { useToast } from '@/src/components/Toast';
import { ApiError, buildDefaultServer, currentServer, resetServer, saveServer } from '@/src/api/client';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';

/**
 * Which Vocabist API this app talks to. Store builds ship with the hosted API as
 * the default; preview builds can be pointed at any Vocabist server. The address
 * is checked (GET /api/) before it is saved, so a wrong address is never kept.
 */
export default function ServerSettings() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const toast = useToast();
  const [url, setUrl] = useState(currentServer());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fallback = buildDefaultServer();

  const connect = async () => {
    setBusy(true);
    setError(null);
    try {
      await saveServer(url);
      toast.show('Connected to the server', 'success');
      router.back();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not connect');
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    await resetServer();
    setUrl(buildDefaultServer());
    toast.show(fallback ? 'Using the built-in server' : 'Server address cleared', 'info');
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <Pressable testID="server-back" onPress={() => router.back()} style={styles.back} hitSlop={10}
                 accessibilityRole="button" accessibilityLabel="Back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <KeyboardAwareScrollView
        bottomOffset={24}
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 24 }]}
        keyboardShouldPersistTaps="handled"
      >
        <AppText variant="display" accessibilityRole="header">Server</AppText>
        <AppText size={15} color={colors.muted} style={styles.subtitle}>
          The Vocabist server this app uses for your account, words and practice.
        </AppText>

        <View style={styles.form}>
          <Input
            testID="server-url-input"
            label="Server address"
            icon="server-network"
            placeholder="https://your-vocabist-server"
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="url"
            value={url}
            onChangeText={(v: string) => { setUrl(v); setError(null); }}
          />
          {error ? (
            <View style={styles.errorRow}>
              <Icon name="alert-circle-outline" size={18} color={colors.error} />
              <AppText size={14} color={colors.error} style={{ flex: 1 }}>{error}</AppText>
            </View>
          ) : null}
          <Button testID="server-connect" label="Check and connect" loading={busy} disabled={!url.trim()} onPress={connect} />
          <Button testID="server-reset" label={fallback ? 'Use the built-in server' : 'Clear address'} variant="ghost" onPress={reset} />
        </View>

        <AppText size={13} color={colors.muted} style={styles.note}>
          {fallback ? `Built-in server: ${fallback}` : 'This preview build has no built-in server.'}
        </AppText>
      </KeyboardAwareScrollView>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  back: { marginLeft: t.spacing.md, marginBottom: t.spacing.sm, width: 40, height: 40, justifyContent: 'center' },
  scroll: { paddingHorizontal: t.spacing.xl, flexGrow: 1 },
  subtitle: { marginTop: t.spacing.xs, marginBottom: t.spacing.xl, lineHeight: 22 },
  form: { gap: t.spacing.lg },
  errorRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  note: { marginTop: t.spacing.xl, lineHeight: 19 },
}));
