import React from 'react';
import { View, Pressable, Linking } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from './AppText';
import { Icon } from './Icon';
import { Screen } from './Screen';
import { legal, legalStatus, listText, type LegalPageKind } from '@/src/legal';

export type LegalSection = { title: string; body: string[] };

/**
 * Plain, readable legal text. Until the operator has supplied every required detail and
 * approved the text (src/legal.ts), the page says once, at the top, that it is a draft and what
 * is missing; it never shows placeholder values.
 */
export function LegalPage({ kind, title, intro, sections, webUrl }: {
  kind: LegalPageKind; title: string; intro: string; sections: LegalSection[]; webUrl: string | null;
}) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const status = legalStatus(legal, kind);
  const contact = [
    legal.operator ? `Operator: ${legal.operator}` : null,
    legal.address ? `Address: ${legal.address}` : null,
  ].filter(Boolean) as string[];
  return (
    <Screen testID={`legal-${title}`}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/profile' as Href))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back}>
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText variant="display" accessibilityRole="header">{title}</AppText>
      {status.final ? (
        <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>Last reviewed {legal.updated}</AppText>
      ) : (
        <View style={styles.notice} testID="legal-draft-notice">
          <AppText variant="bodyStrong" color={colors.onWarningSoft}>Draft, not a final policy</AppText>
          <AppText variant="caption" color={colors.onWarningSoft} style={{ marginTop: 4 }}>
            This page describes what this version of the app does. It has not been published as a final policy: the
            operator has not yet provided {listText(status.missing)}.
          </AppText>
        </View>
      )}
      <AppText variant="body" style={styles.p}>{intro}</AppText>
      {sections.map((s) => (
        <View key={s.title} style={styles.section}>
          <AppText variant="heading" accessibilityRole="header">{s.title}</AppText>
          {s.body.map((p, i) => <AppText key={i} variant="body" style={styles.p}>{p}</AppText>)}
        </View>
      ))}
      {contact.length || legal.supportEmail || webUrl ? (
        <View style={styles.section} testID="legal-contact">
          <AppText variant="heading" accessibilityRole="header">Who runs Vocabist and how to contact us</AppText>
          {contact.map((c) => <AppText key={c} variant="body" style={styles.p}>{c}</AppText>)}
          {legal.supportEmail ? (
            <Pressable onPress={() => Linking.openURL(`mailto:${legal.supportEmail}`)} accessibilityRole="link" style={styles.link}>
              <AppText variant="body" color={colors.brand}>Email: {legal.supportEmail}</AppText>
            </Pressable>
          ) : null}
          {webUrl ? (
            <Pressable onPress={() => Linking.openURL(webUrl)} accessibilityRole="link" style={styles.link}>
              <AppText variant="body" color={colors.brand}>Read this page on the web</AppText>
            </Pressable>
          ) : null}
        </View>
      ) : null}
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
