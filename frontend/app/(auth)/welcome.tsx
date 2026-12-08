import React from 'react';
import { View, Pressable, Text, ScrollView, useWindowDimensions, type LayoutChangeEvent } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFonts } from 'expo-font';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { GoogleSignInButton } from '@/src/auth/GoogleSignInButton';
import { apiConfigured, currentServer, serverOverrideEnabled } from '@/src/api/client';
import { useFocusEffect, type Href } from 'expo-router';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import {
  DiscoverIcon, MasterIcon, RecallIcon, SunriseIllustration, VocabistMark, WELCOME_COLORS as C,
} from '@/src/components/welcome/WelcomeArt';

const SERVER_ROUTE = '/(auth)/server' as Href;

// Lora (serif) for the brand and headline, DM Sans for the interface. Both SIL OFL 1.1
// (assets/fonts/*-OFL.txt). Loaded here because only this screen uses them; until they are
// ready (a few milliseconds from the bundle) the system serif / sans stands in.
const WELCOME_FONTS = {
  'Lora-Regular': require('../../assets/fonts/Lora-Regular.ttf'),
  'Lora-SemiBold': require('../../assets/fonts/Lora-SemiBold.ttf'),
  'DMSans-Regular': require('../../assets/fonts/DMSans-Regular.ttf'),
  'DMSans-Medium': require('../../assets/fonts/DMSans-Medium.ttf'),
  'DMSans-SemiBold': require('../../assets/fonts/DMSans-SemiBold.ttf'),
};

const CONCEPTS = [
  { label: 'Discover', Art: DiscoverIcon },
  { label: 'Recall', Art: RecallIcon },
  { label: 'Master', Art: MasterIcon },
] as const;

export default function Welcome() {
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { t } = usePreferences();
  const { height } = useWindowDimensions();
  const [fontsLoaded] = useFonts(WELCOME_FONTS);
  const [server, setServer] = React.useState(currentServer());
  useFocusEffect(React.useCallback(() => { setServer(currentServer()); }, []));
  const connected = apiConfigured() && !!server;
  // Release builds always use the built-in server; the Server screen is for development builds.
  const canChangeServer = serverOverrideEnabled();

  const compact = height < 720;
  const serif = (w: 'Regular' | 'SemiBold') => (fontsLoaded ? `Lora-${w}` : 'serif');
  const sans = (w: 'Regular' | 'Medium' | 'SemiBold') => (fontsLoaded ? `DMSans-${w}` : undefined);

  const [art, setArt] = React.useState({ width: 0, height: 0 });
  const onArtLayout = (e: LayoutChangeEvent) => {
    const { width, height: h } = e.nativeEvent.layout;
    if (Math.abs(width - art.width) > 1 || Math.abs(h - art.height) > 1) setArt({ width, height: h });
  };

  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: C.ivory }}
      contentContainerStyle={{
        flexGrow: 1, paddingHorizontal: 24,
        paddingTop: insets.top + (compact ? 16 : 28), paddingBottom: insets.bottom + (compact ? 16 : 24),
      }}
      bounces={false}
      showsVerticalScrollIndicator={false}
    >
      {/* Brand */}
      <View style={{ alignItems: 'center' }}>
        <View accessible accessibilityRole="image" accessibilityLabel="Vocabist"
              style={{ borderRadius: 17, shadowColor: C.navy, shadowOpacity: 0.18, shadowRadius: 10,
                       shadowOffset: { width: 0, height: 4 }, elevation: 4, backgroundColor: C.navy }}>
          <VocabistMark size={compact ? 52 : 60} />
        </View>
        <Text style={{ fontFamily: serif('SemiBold'), fontSize: compact ? 30 : 34, color: C.navy,
                       marginTop: compact ? 10 : 14, letterSpacing: 0.3 }}
              maxFontSizeMultiplier={1.3}>
          Vocabist
        </Text>
        <View style={{ width: 36, height: 2, borderRadius: 1, backgroundColor: C.gold, marginTop: 8 }} />
      </View>

      {/* Headline */}
      <View style={{ alignItems: 'center', marginTop: compact ? 18 : 28 }}>
        <Text testID="welcome-title"
              style={{ fontFamily: serif('SemiBold'), fontSize: compact ? 24 : 28, lineHeight: compact ? 31 : 36,
                       color: C.navy, textAlign: 'center', maxWidth: 340 }}
              maxFontSizeMultiplier={1.3}>
          {t('welcome.title')}
        </Text>
        <Text style={{ fontFamily: sans('Regular'), fontSize: compact ? 15 : 16, lineHeight: compact ? 22 : 24,
                       color: C.navySoft, textAlign: 'center', marginTop: 10, maxWidth: 320 }}
              maxFontSizeMultiplier={1.4}>
          {t('welcome.subtitle')}
        </Text>
      </View>

      {/* Discover · Recall · Master */}
      <View style={{ marginTop: compact ? 20 : 28 }}>
        <View style={{ position: 'absolute', left: '17%', right: '17%', top: compact ? 21 : 24, height: 1,
                       backgroundColor: C.gold, opacity: 0.45 }} />
        <View style={{ flexDirection: 'row' }}>
          {CONCEPTS.map(({ label, Art }) => (
            <View key={label} style={{ flex: 1, alignItems: 'center' }}>
              <View style={{ width: compact ? 42 : 48, height: compact ? 42 : 48, borderRadius: 24,
                             backgroundColor: C.blueGrey, borderWidth: 1, borderColor: C.ivory,
                             alignItems: 'center', justifyContent: 'center' }}>
                <Art size={compact ? 20 : 22} />
              </View>
              <Text style={{ fontFamily: sans('Medium'), fontSize: 13, color: C.navy, marginTop: 8, letterSpacing: 0.4 }}
                    maxFontSizeMultiplier={1.3}>
                {label}
              </Text>
            </View>
          ))}
        </View>
      </View>

      {/* Mountains at sunrise: takes the space that is left, never less than its minimum */}
      <View onLayout={onArtLayout}
            accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
            style={{ flex: 1, minHeight: compact ? 120 : 170, maxHeight: 340, marginTop: compact ? 18 : 26,
                     marginBottom: compact ? 16 : 22, borderRadius: 24, overflow: 'hidden',
                     backgroundColor: C.blueGrey, borderWidth: 1, borderColor: C.blueGrey }}>
        {art.width > 0 && art.height > 0 ? <SunriseIllustration width={art.width} height={art.height} /> : null}
      </View>

      {/* Actions (pinned to the bottom when the illustration reaches its maximum height) */}
      <View style={{ gap: 12, marginTop: 'auto' }}>
        {!connected && canChangeServer ? (
          <Pressable testID="server-not-set" onPress={() => router.push(SERVER_ROUTE)}
                     style={{ flexDirection: 'row', alignItems: 'center', gap: 8, padding: 12, borderRadius: 14,
                              borderWidth: 1, borderColor: C.greyDeep, backgroundColor: C.blueGrey }}
                     accessibilityRole="button" accessibilityLabel="Set the server address">
            <Icon name="lan-disconnect" size={18} color={colors.error} />
            <AppText size={14} color={C.navySoft} style={{ flex: 1 }}>
              Not connected to a server yet. Tap to set the server address.
            </AppText>
          </Pressable>
        ) : null}
        {/* Onboarding works offline; the account is created at the end. */}
        <Pressable testID="get-started-button" accessibilityRole="button" accessibilityLabel={t('welcome.getStarted')}
                   onPress={() => router.push('/(auth)/get-started' as Href)}
                   style={({ pressed }) => ({
                     minHeight: 54, borderRadius: 14, backgroundColor: C.navy, alignItems: 'center',
                     justifyContent: 'center', paddingHorizontal: 20, opacity: pressed ? 0.88 : 1,
                     shadowColor: C.navy, shadowOpacity: 0.22, shadowRadius: 12, shadowOffset: { width: 0, height: 6 },
                     elevation: pressed ? 2 : 5,
                   })}>
          <Text style={{ fontFamily: sans('SemiBold'), fontSize: 16, color: C.ivory, letterSpacing: 0.3 }}
                maxFontSizeMultiplier={1.3}>
            {t('welcome.getStarted')}
          </Text>
        </Pressable>
        {connected ? <GoogleSignInButton key={server} /> : null}
        <Pressable testID="go-to-login-button" accessibilityRole="button" accessibilityLabel={t('welcome.haveAccount')}
                   onPress={() => router.push('/(auth)/login')}
                   style={({ pressed }) => ({
                     minHeight: 52, borderRadius: 14, borderWidth: 1.5, borderColor: C.greyDeep,
                     backgroundColor: pressed ? C.blueGrey : 'transparent', alignItems: 'center',
                     justifyContent: 'center', paddingHorizontal: 20,
                   })}>
          <Text style={{ fontFamily: sans('Medium'), fontSize: 15, color: C.navy }} maxFontSizeMultiplier={1.3}>
            {t('welcome.haveAccount')}
          </Text>
        </Pressable>
        {canChangeServer ? (
        <Pressable testID="server-settings-link" onPress={() => router.push(SERVER_ROUTE)}
                   style={{ flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 6, paddingVertical: 4 }}
                   accessibilityRole="button" accessibilityLabel="Server settings">
          <Icon name="server-network" size={14} color={C.navyMist} />
          <AppText size={12} color={C.navyMist} numberOfLines={1}>
            {connected ? server.replace(/^https?:\/\//, '') : 'Server settings'}
          </AppText>
        </Pressable>
        ) : null}
      </View>
    </ScrollView>
  );
}
