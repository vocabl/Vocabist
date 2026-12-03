import React from 'react';
import { View, Pressable, Linking } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';
import { Screen } from './Screen';
import { legal, NOT_PROVIDED } from '@/src/legal';

export type LegalSection = { title: string; body: string[] };

/** Plain, readable legal text with the owner's details (or a "not provided" marker). */
export function LegalPage({ title, intro, sections, webUrl }: { title: string; intro: string; sections: LegalSection[]; webUrl: string | null }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const missing = !legal.operator || !legal.supportEmail;
  return (
    <Screen testID={`legal-${title}`}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/profile' as Href))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back}>
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText variant="display" accessibilityRole="header">{title}</AppText>
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>
        {legal.updated ? `Last reviewed ${legal.updated}` : 'Draft: not yet reviewed by the operator'}
      </AppText>
      {missing ? (
        <View style={styles.notice} testID="legal-placeholder-notice">
          <AppText variant="caption" color={colors.onWarningSoft}>
            Some details below have not been provided by the operator yet and are marked “{NOT_PROVIDED}”.
          </AppText>
        </View>
      ) : null}
      <AppText variant="body" style={styles.p}>{intro}</AppText>
      {sections.map((s) => (
        <View key={s.title} style={styles.section}>
          <AppText variant="heading" accessibilityRole="header">{s.title}</AppText>
          {s.body.map((p, i) => <AppText key={i} variant="body" style={styles.p}>{p}</AppText>)}
        </View>
      ))}
      <View style={styles.section}>
        <AppText variant="heading" accessibilityRole="header">Who runs Vocabist and how to contact us</AppText>
        <AppText variant="body" style={styles.p}>Operator: {legal.operator ?? NOT_PROVIDED}</AppText>
        <AppText variant="body" style={styles.p}>Address: {legal.address ?? NOT_PROVIDED}</AppText>
        {legal.supportEmail ? (
          <Pressable onPress={() => Linking.openURL(`mailto:${legal.supportEmail}`)} accessibilityRole="link" style={styles.link}>
            <AppText variant="body" color={colors.brand}>Email: {legal.supportEmail}</AppText>
          </Pressable>
        ) : (
          <AppText variant="body" style={styles.p}>Email: {NOT_PROVIDED}</AppText>
        )}
        {webUrl ? (
          <Pressable onPress={() => Linking.openURL(webUrl)} accessibilityRole="link" style={styles.link}>
            <AppText variant="body" color={colors.brand}>Read this page on the web</AppText>
          </Pressable>
        ) : null}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: t.layout.minTouch, height: t.layout.minTouch, marginLeft: -12, justifyContent: 'center', alignItems: 'center' },
  notice: { marginTop: 16, padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.warningSoft },
  section: { marginTop: t.spacing.xl },
  p: { marginTop: 8, lineHeight: 22 },
  link: { minHeight: t.layout.minTouch, justifyContent: 'center' },
}));
