import React from 'react';
import { View, Pressable, Text, useWindowDimensions, type LayoutChangeEvent } from 'react-native';
import { useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { fontFamily, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { GoogleSignInButton } from '@/src/auth/GoogleSignInButton';
import { apiConfigured, currentServer, serverOverrideEnabled } from '@/src/api/client';
import { useFocusEffect, type Href } from 'expo-router';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import {
  DiscoverIcon, LexiconArtwork, MasterIcon, RecallIcon, WELCOME_COLORS as C,
} from '@/src/components/welcome/WelcomeArt';
import { BrandLogo } from '@/src/components/BrandLogo';

const SERVER_ROUTE = '/(auth)/server' as Href;

// The brand is the approved logo artwork (BrandLogo), never text. Fonts come from the shared
// tokens (src/theme.ts): Cormorant Garamond for the headline, DM Sans for the rest. The root layout loads them before any screen is shown.
const serif = (w: 'Regular' | 'SemiBold') => (w === 'Regular' ? fontFamily.serif : fontFamily.serifSemibold);
const sans = (w: 'Regular' | 'Medium' | 'SemiBold') =>
  (w === 'Regular' ? fontFamily.regular : w === 'Medium' ? fontFamily.medium : fontFamily.semibold);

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
  const [server, setServer] = React.useState(currentServer());
  useFocusEffect(React.useCallback(() => { setServer(currentServer()); }, []));
  const connected = apiConfigured() && !!server;
  // Release builds always use the built-in server; the Server screen is for development builds.
  const canChangeServer = serverOverrideEnabled();

  // Size tiers by window height (dp). The buttons must always be on screen: the illustration
  // only takes the height that is left (and is left out below ART_MIN).
  const tiny = height < 680;
  const compact = height < 760;
  const sz = tiny
    ? { logo: 172, headline: 26, headLine: 30, sub: 14, subLine: 20, dot: 40, gapB: 12, gapC: 14, specimen: 46 }
    : compact
      ? { logo: 196, headline: 30, headLine: 34, sub: 15, subLine: 22, dot: 44, gapB: 16, gapC: 18, specimen: 54 }
      : { logo: 224, headline: 34, headLine: 39, sub: 15.5, subLine: 23, dot: 48, gapB: 22, gapC: 24, specimen: 60 };
  const ART_MIN = 88;
  const showPlateLabels = (artHeightCheck: number) => artHeightCheck >= 190;

  const [art, setArt] = React.useState({ width: 0, height: 0 });
  const onArtLayout = (e: LayoutChangeEvent) => {
    const { width, height: h } = e.nativeEvent.layout;
    if (Math.abs(width - art.width) > 1 || Math.abs(h - art.height) > 1) setArt({ width, height: h });
  };

  return (
    <View style={{ flex: 1, backgroundColor: C.ivory, paddingHorizontal: 24,
                   paddingTop: insets.top + (tiny ? 12 : compact ? 16 : 26),
                   paddingBottom: insets.bottom + (tiny ? 12 : compact ? 16 : 24) }}>
      {/* The welcome screen keeps its ivory brand treatment in every appearance: the approved logo
          artwork (navy lettering cut from an ivory background) is shown unchanged on the colour it
          was made for. Dark status-bar icons to match. */}
      <StatusBar style="dark" />
      {/* Brand */}
      <View style={{ alignItems: 'center' }}>
        <BrandLogo width={sz.logo} testID="welcome-logo" />
        <View style={{ width: 32, height: 1, backgroundColor: C.gold, opacity: 0.65, marginTop: tiny ? 8 : 12 }} />
      </View>

      {/* Headline */}
      <View style={{ alignItems: 'center', marginTop: sz.gapB }}>
        <Text testID="welcome-title"
              style={{ fontFamily: serif('SemiBold'), fontSize: sz.headline, lineHeight: sz.headLine,
                       color: C.navy, textAlign: 'center', maxWidth: 340, letterSpacing: -0.2 }}
              maxFontSizeMultiplier={1.3}>
          {t('welcome.title')}
        </Text>
        <Text style={{ fontFamily: sans('Regular'), fontSize: sz.sub, lineHeight: sz.subLine,
                       color: C.navySoft, textAlign: 'center', marginTop: tiny ? 6 : 9, maxWidth: 312 }}
              maxFontSizeMultiplier={1.4}>
          {t('welcome.subtitle')}
        </Text>
      </View>

      {/* Discover · Recall · Master */}
      <View style={{ marginTop: sz.gapC }}>
        <View style={{ position: 'absolute', left: '17%', right: '17%', top: sz.dot / 2, height: 1,
                       backgroundColor: C.gold, opacity: 0.45 }} />
        <View style={{ flexDirection: 'row' }}>
          {CONCEPTS.map(({ label, Art }) => (
            <View key={label} style={{ flex: 1, alignItems: 'center' }}>
              <View style={{ width: sz.dot, height: sz.dot, borderRadius: sz.dot / 2,
                             backgroundColor: C.blueGrey, borderWidth: 1, borderColor: C.greyDeep,
                             alignItems: 'center', justifyContent: 'center' }}>
                <Art size={tiny ? 19 : compact ? 20 : 22} />
              </View>
              <Text style={{ fontFamily: sans('Medium'), fontSize: 12.5, color: C.navy, marginTop: tiny ? 5 : 7, letterSpacing: 0.5 }}
                    maxFontSizeMultiplier={1.3}>
                {label}
              </Text>
            </View>
          ))}
        </View>
      </View>

      {/* Editorial lexicon plate: only the height that is left (flex, minHeight 0), at most 340 */}
      <View onLayout={onArtLayout}
            accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
            style={{ flex: 1, minHeight: 0, maxHeight: 340, marginTop: tiny ? 14 : compact ? 18 : 24,
                     marginBottom: tiny ? 14 : compact ? 16 : 22 }}>
        {art.height >= ART_MIN ? (
          <View style={{ flex: 1, borderRadius: 24, overflow: 'hidden', backgroundColor: C.navy,
                         borderWidth: 1, borderColor: C.navySoft,
                         shadowColor: C.navy, shadowOpacity: 0.18, shadowRadius: 18,
                         shadowOffset: { width: 0, height: 8 }, elevation: 4 }}>
            <LexiconArtwork width={art.width} height={art.height} showSpecimenRules={showPlateLabels(art.height)} />
            {showPlateLabels(art.height) ? (
              <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>
                {/* Satellite linguistic concept tags */}
                <Text style={{ position: 'absolute', left: '8%', top: '15.5%', fontFamily: sans('Medium'),
                               fontSize: 10.5, letterSpacing: 0.9, color: C.gold, textTransform: 'uppercase' }}
                      allowFontScaling={false}>
                  Meaning
                </Text>
                <Text style={{ position: 'absolute', right: '8%', top: '15.5%', fontFamily: sans('Medium'),
                               fontSize: 10.5, letterSpacing: 0.9, color: C.blueGrey, opacity: 0.9, textTransform: 'uppercase' }}
                      allowFontScaling={false}>
                  Origin
                </Text>
                <Text style={{ position: 'absolute', left: '6%', top: '53.5%', fontFamily: sans('Medium'),
                               fontSize: 10.5, letterSpacing: 0.85, color: C.blueGrey, opacity: 0.9, textTransform: 'uppercase' }}
                      allowFontScaling={false}>
                  Context
                </Text>
                <Text style={{ position: 'absolute', right: '7%', top: '53.5%', fontFamily: sans('Medium'),
                               fontSize: 10.5, letterSpacing: 0.85, color: C.gold, textTransform: 'uppercase' }}
                      allowFontScaling={false}>
                  Recall
                </Text>
                {/* Central serif typographic specimen */}
                <View style={{ position: 'absolute', left: 0, right: 0, top: '29%', alignItems: 'center' }}>
                  <Text style={{ fontFamily: sans('Medium'), fontSize: 9.5, letterSpacing: 1.6,
                                 color: C.navySoft, textTransform: 'uppercase', marginBottom: 2 }}
                        allowFontScaling={false}>
                    Lexicon
                  </Text>
                  <Text style={{ fontFamily: serif('SemiBold'), fontSize: sz.specimen, lineHeight: sz.specimen * 0.98,
                                 color: C.navy, letterSpacing: -1 }}
                        allowFontScaling={false}>
                    Aa
                  </Text>
                </View>
                {/* Cadence caption along base */}
                <View style={{ position: 'absolute', left: 0, right: 0, bottom: '6.5%', alignItems: 'center' }}>
                  <Text style={{ fontFamily: sans('Regular'), fontSize: 10, letterSpacing: 1.1,
                                 color: C.greyDeep, opacity: 0.82, textTransform: 'uppercase' }}
                        allowFontScaling={false}>
                    Spaced mastery rhythm
                  </Text>
                </View>
              </View>
            ) : (
              <View pointerEvents="none" style={{ position: 'absolute', left: 0, right: 0, top: '25%',
                                                  alignItems: 'center' }}>
                <Text style={{ fontFamily: serif('SemiBold'), fontSize: 38, lineHeight: 38, color: C.navy }}
                      allowFontScaling={false}>
                  Aa
                </Text>
              </View>
            )}
          </View>
        ) : null}
      </View>

      {/* Actions (pinned to the bottom when the illustration reaches its maximum height) */}
      <View style={{ gap: 11, marginTop: 'auto' }}>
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
                     justifyContent: 'center', paddingHorizontal: 20, opacity: pressed ? 0.9 : 1,
                     flexDirection: 'row', gap: 8,
                     shadowColor: C.navy, shadowOpacity: 0.2, shadowRadius: 12, shadowOffset: { width: 0, height: 6 },
                     elevation: pressed ? 2 : 5,
                   })}>
          <Text style={{ fontFamily: sans('SemiBold'), fontSize: 16, color: C.ivory, letterSpacing: 0.2 }}
                maxFontSizeMultiplier={1.3}>
            {t('welcome.getStarted')}
          </Text>
          <Icon name="arrow-right" size={19} color={C.gold} />
        </Pressable>
        {connected ? <GoogleSignInButton key={server} /> : null}
        <Pressable testID="go-to-login-button" accessibilityRole="button" accessibilityLabel={t('welcome.haveAccount')}
                   onPress={() => router.push('/(auth)/login')}
                   style={({ pressed }) => ({
                     minHeight: 52, borderRadius: 14, borderWidth: 1.5, borderColor: C.greyDeep,
                     backgroundColor: pressed ? C.blueGrey : C.ivory, alignItems: 'center',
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
    </View>
  );
}
