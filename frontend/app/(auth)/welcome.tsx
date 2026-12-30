import React from 'react';
import { View, Pressable, Text, useWindowDimensions, type LayoutChangeEvent } from 'react-native';
import { useRouter, useFocusEffect, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { cefrTones, fontFamily, radius, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { GoogleSignInButton } from '@/src/auth/GoogleSignInButton';
import { apiConfigured, currentServer, serverOverrideEnabled } from '@/src/api/client';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { WelcomeArtwork } from '@/src/components/welcome/WelcomeArt';
import { BrandLogo } from '@/src/components/BrandLogo';
import { statusBarStyle } from '@/src/utils/appearance';

const SERVER_ROUTE = '/(auth)/server' as Href;

export default function Welcome() {
  const { colors, scheme } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { t } = usePreferences();
  const { height } = useWindowDimensions();
  const [server, setServer] = React.useState(currentServer());
  useFocusEffect(React.useCallback(() => { setServer(currentServer()); }, []));
  const connected = apiConfigured() && !!server;
  const canChangeServer = serverOverrideEnabled();

  const tiny = height < 680;
  const compact = height < 760;
  const sz = tiny
    ? { logo: 132, headline: 27, headLine: 31, sub: 14, subLine: 20, gapB: 12, gapC: 12 }
    : compact
      ? { logo: 148, headline: 31, headLine: 36, sub: 15, subLine: 21, gapB: 14, gapC: 16 }
      : { logo: 164, headline: 34, headLine: 40, sub: 15.5, subLine: 22, gapB: 18, gapC: 18 };
  const ART_MIN = 110;

  const tones = cefrTones[scheme];
  const pillars = [
    { label: 'Discover', icon: 'compass-outline' as const, bg: tones.A.bg, ink: tones.A.ink },
    { label: 'Recall', icon: 'lightning-bolt' as const, bg: tones.B.bg, ink: tones.B.ink },
    { label: 'Master', icon: 'check-decagram-outline' as const, bg: tones.C.bg, ink: tones.C.ink },
  ];

  const [art, setArt] = React.useState({ width: 0, height: 0 });
  const onArtLayout = (e: LayoutChangeEvent) => {
    const { width, height: h } = e.nativeEvent.layout;
    if (Math.abs(width - art.width) > 1 || Math.abs(h - art.height) > 1) setArt({ width, height: h });
  };

  return (
    <View
      style={{
        flex: 1,
        backgroundColor: colors.surface,
        paddingHorizontal: 22,
        paddingTop: insets.top + (tiny ? 10 : compact ? 14 : 20),
        paddingBottom: insets.bottom + (tiny ? 10 : compact ? 14 : 22),
      }}
    >
      <StatusBar style={statusBarStyle(scheme)} />

      {/* Brand pill: crisp bright housing keeps the locked wordmark clear in Light & Dark modes */}
      <View style={{ alignItems: 'center' }}>
        <View
          style={{
            backgroundColor: '#FFFFFF',
            borderRadius: radius.pill,
            paddingHorizontal: 18,
            paddingVertical: 8,
            borderWidth: 1.5,
            borderColor: colors.border,
          }}
        >
          <BrandLogo width={sz.logo} testID="welcome-logo" />
        </View>
      </View>

      {/* Bold geometric headline */}
      <View style={{ alignItems: 'center', marginTop: sz.gapB }}>
        <Text
          testID="welcome-title"
          style={{
            fontFamily: fontFamily.displayBold,
            fontSize: sz.headline,
            lineHeight: sz.headLine,
            color: colors.onSurface,
            textAlign: 'center',
            maxWidth: 340,
            letterSpacing: -0.6,
          }}
          maxFontSizeMultiplier={1.3}
        >
          {t('welcome.title')}
        </Text>
        <Text
          style={{
            fontFamily: fontFamily.regular,
            fontSize: sz.sub,
            lineHeight: sz.subLine,
            color: colors.muted,
            textAlign: 'center',
            marginTop: tiny ? 6 : 8,
            maxWidth: 318,
          }}
          maxFontSizeMultiplier={1.4}
        >
          {t('welcome.subtitle')}
        </Text>
      </View>

      {/* Discover · Recall · Master interactive concept pills */}
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'center',
          gap: 6,
          marginTop: tiny ? 10 : compact ? 12 : 16,
          flexWrap: 'wrap',
        }}
      >
        {pillars.map((p) => (
          <View
            key={p.label}
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: 5,
              paddingHorizontal: 10,
              paddingVertical: 5,
              borderRadius: radius.pill,
              backgroundColor: p.bg,
            }}
          >
            <Icon name={p.icon} size={14} color={p.ink} />
            <Text style={{ fontFamily: fontFamily.semibold, fontSize: 12, color: p.ink }} maxFontSizeMultiplier={1.3}>
              {p.label}
            </Text>
          </View>
        ))}
      </View>

      {/* Hero interactive-card visual: scales flexibly without pushing bottom actions off screen */}
      <View
        onLayout={onArtLayout}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
        style={{
          flex: 1,
          minHeight: 0,
          maxHeight: 280,
          marginTop: tiny ? 8 : compact ? 10 : 14,
          marginBottom: tiny ? 8 : compact ? 10 : 14,
          justifyContent: 'center',
          alignItems: 'center',
        }}
      >
        {art.height >= ART_MIN ? <WelcomeArtwork width={art.width} height={art.height} /> : null}
      </View>

      {/* Bottom action dock */}
      <View style={{ gap: 10, marginTop: 'auto' }}>
        {!connected && canChangeServer ? (
          <Pressable
            testID="server-not-set"
            onPress={() => router.push(SERVER_ROUTE)}
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: 8,
              padding: 12,
              borderRadius: 14,
              borderWidth: 1.5,
              borderColor: colors.border,
              backgroundColor: colors.surfaceSecondary,
            }}
            accessibilityRole="button"
            accessibilityLabel="Set the server address"
          >
            <Icon name="lan-disconnect" size={18} color={colors.error} />
            <AppText size={13.5} color={colors.onSurfaceTertiary} style={{ flex: 1 }}>
              Not connected to a server yet. Tap to set the server address.
            </AppText>
          </Pressable>
        ) : null}

        <Button
          testID="get-started-button"
          label={t('welcome.getStarted')}
          icon="arrow-right"
          onPress={() => router.push('/(auth)/get-started' as Href)}
        />
        {connected ? <GoogleSignInButton key={server} /> : null}
        <Button
          testID="go-to-login-button"
          variant="ghost"
          label={t('welcome.haveAccount')}
          onPress={() => router.push('/(auth)/login')}
        />
        {canChangeServer ? (
          <Pressable
            testID="server-settings-link"
            onPress={() => router.push(SERVER_ROUTE)}
            style={{ flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 6, paddingVertical: 4 }}
            accessibilityRole="button"
            accessibilityLabel="Server settings"
          >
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
