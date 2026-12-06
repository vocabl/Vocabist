import React from 'react';
import { View, Pressable } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { GoogleSignInButton } from '@/src/auth/GoogleSignInButton';
import { apiConfigured, currentServer, serverOverrideEnabled } from '@/src/api/client';
import { useFocusEffect, type Href } from 'expo-router';
import { usePreferences } from '@/src/i18n/PreferencesProvider';

const SERVER_ROUTE = '/(auth)/server' as Href;

export default function Welcome() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { t } = usePreferences();
  const [server, setServer] = React.useState(currentServer());
  useFocusEffect(React.useCallback(() => { setServer(currentServer()); }, []));
  const connected = apiConfigured() && !!server;
  // Release builds always use the built-in server; the Server screen is for development builds.
  const canChangeServer = serverOverrideEnabled();

  return (
    <View style={[styles.container, { paddingTop: insets.top + 24, paddingBottom: insets.bottom + 24 }]}>
      <View style={styles.hero}>
        <View style={styles.logo}>
          <Icon name="book-open-page-variant" size={34} color={colors.onBrand} />
        </View>
        <AppText weight="semibold" size={40} style={styles.title}>Vocabist</AppText>
        <AppText weight="semibold" size={22} style={styles.headline} testID="welcome-title">{t('welcome.title')}</AppText>
        <AppText size={17} color={colors.muted} style={styles.tagline}>{t('welcome.subtitle')}</AppText>

        <View style={styles.loopRow}>
          {['Discover', 'Recall', 'Master'].map((s, i) => (
            <View key={s} style={styles.loopItem}>
              <View style={styles.loopDot}>
                <Icon name={i === 0 ? 'compass-outline' : i === 1 ? 'brain' : 'trophy-outline'} size={18} color={colors.brand} />
              </View>
              <AppText size={12} weight="medium" color={colors.onSurfaceTertiary}>{s}</AppText>
            </View>
          ))}
        </View>
      </View>

      <View style={styles.actions}>
        {!connected && canChangeServer ? (
          <Pressable testID="server-not-set" onPress={() => router.push(SERVER_ROUTE)} style={styles.serverWarn}
                     accessibilityRole="button" accessibilityLabel="Set the server address">
            <Icon name="lan-disconnect" size={18} color={colors.error} />
            <AppText size={14} color={colors.onSurfaceTertiary} style={{ flex: 1 }}>
              Not connected to a server yet. Tap to set the server address.
            </AppText>
          </Pressable>
        ) : null}
        {/* Onboarding works offline; the account is created at the end. */}
        <Button testID="get-started-button" label={t('welcome.getStarted')} onPress={() => router.push('/(auth)/get-started' as Href)} />
        {connected ? <GoogleSignInButton key={server} /> : null}
        <Pressable testID="go-to-login-button" onPress={() => router.push('/(auth)/login')} style={styles.loginLink}>
          <AppText size={15} weight="medium" color={colors.brand}>{t('welcome.haveAccount')}</AppText>
        </Pressable>
        {canChangeServer ? (
        <Pressable testID="server-settings-link" onPress={() => router.push(SERVER_ROUTE)} style={styles.serverLink}
                   accessibilityRole="button" accessibilityLabel="Server settings">
          <Icon name="server-network" size={14} color={colors.muted} />
          <AppText size={12} color={colors.muted} numberOfLines={1}>
            {connected ? server.replace(/^https?:\/\//, '') : 'Server settings'}
          </AppText>
        </Pressable>
        ) : null}
      </View>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface, paddingHorizontal: t.spacing.xl, justifyContent: 'space-between' },
  hero: { flex: 1, justifyContent: 'center' },
  logo: {
    width: 72, height: 72, borderRadius: 22, backgroundColor: t.colors.brand,
    alignItems: 'center', justifyContent: 'center', marginBottom: t.spacing.xl, ...t.shadow.md,
  },
  title: { marginBottom: t.spacing.sm },
  headline: { marginBottom: t.spacing.sm, lineHeight: 30 },
  tagline: { lineHeight: 25, maxWidth: 340 },
  loopRow: { flexDirection: 'row', gap: t.spacing.xl, marginTop: t.spacing.xxxl },
  loopItem: { alignItems: 'center', gap: t.spacing.sm },
  loopDot: {
    width: 44, height: 44, borderRadius: t.radius.md, backgroundColor: t.colors.brandTertiary,
    alignItems: 'center', justifyContent: 'center',
  },
  actions: { gap: t.spacing.md },
  loginLink: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', paddingVertical: t.spacing.sm },
  serverLink: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 6, paddingVertical: 4 },
  serverWarn: {
    flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, padding: t.spacing.md,
    borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
}));
