import React, { useState } from 'react';
import { Pressable, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { AppText } from '@/src/components/AppText';
import { RamanMascot } from '@/src/components/raman/RamanMascot';
import { makeStyles, useTheme } from '@/src/theme';

export type CompanionFacts = {
  reviewsDue: number | null;
  wordsToday: number | null;
  continueLabel: string | null;
  continueHref: string | null;
};

type Action = { label: string; href: string; testID: string };

/** Floating Raman on Home. Suggestions use only the numbers and links the caller already loaded. */
export function RamanCompanion({ facts, tabBarHeight }: { facts: CompanionFacts; tabBarHeight: number }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const reduced = useReducedMotion();
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(false);

  if (hidden) {
    return (
      <Pressable
        onPress={() => setHidden(false)}
        accessibilityRole="button"
        accessibilityLabel="Show Raman"
        testID="raman-companion-restore"
        style={[styles.restore, { bottom: tabBarHeight + insets.bottom + 12 }]}
      >
        <AppText size={12} weight="semibold" color={colors.onBrand}>Raman</AppText>
      </Pressable>
    );
  }

  const actions: Action[] = [{ label: 'Open Raman', href: '/(tabs)/raman', testID: 'raman-companion-open' }];
  if (facts.continueHref && facts.continueLabel) {
    actions.push({ label: facts.continueLabel, href: facts.continueHref, testID: 'raman-companion-continue' });
  }
  if (facts.reviewsDue && facts.reviewsDue > 0) {
    actions.push({ label: `Review ${facts.reviewsDue} due`, href: '/review', testID: 'raman-companion-review' });
  }
  actions.push({ label: 'Exam catalogue', href: '/exam', testID: 'raman-companion-exams' });

  const line = facts.reviewsDue && facts.reviewsDue > 0
    ? `${facts.reviewsDue} word${facts.reviewsDue === 1 ? '' : 's'} waiting for review.`
    : facts.wordsToday && facts.wordsToday > 0
      ? `You have practised ${facts.wordsToday} word${facts.wordsToday === 1 ? '' : 's'} today.`
      : 'I can help you practise, review, or look at an exam.';

  return (
    <View pointerEvents="box-none" style={[styles.wrap, { bottom: tabBarHeight + Math.max(insets.bottom, 8) + 8 }]}>
      {open ? (
        <View style={styles.card} accessibilityRole="summary" testID="raman-companion-card">
          <AppText weight="semibold" size={15}>Raman</AppText>
          <AppText size={13} color={colors.onSurfaceTertiary} style={{ marginTop: 4 }}>{line}</AppText>
          <View style={styles.actions}>
            {actions.slice(0, 4).map((a) => (
              <Pressable key={a.testID} onPress={() => { setOpen(false); router.push(a.href as never); }}
                accessibilityRole="button" testID={a.testID} style={styles.chip}>
                <AppText size={12} weight="semibold" color={colors.brand}>{a.label}</AppText>
              </Pressable>
            ))}
          </View>
          <Pressable onPress={() => { setOpen(false); setHidden(true); }} accessibilityRole="button" testID="raman-companion-hide">
            <AppText size={12} color={colors.muted}>Hide for now</AppText>
          </Pressable>
        </View>
      ) : null}
      <Pressable
        onPress={() => setOpen((v) => !v)}
        accessibilityRole="button"
        accessibilityLabel={open ? 'Close Raman suggestions' : 'Open Raman suggestions'}
        accessibilityState={{ expanded: open }}
        testID="raman-companion-bubble"
        style={styles.bubble}
      >
        <RamanMascot size={52} state={open ? 'greeting' : 'idle'} accessibilityLabel="Raman" />
      </Pressable>
      {reduced ? null : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { position: 'absolute', right: 16, alignItems: 'flex-end', zIndex: 20, maxWidth: 280 },
  bubble: {
    width: 64, height: 64, borderRadius: 32, alignItems: 'center', justifyContent: 'center',
    backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.divider,
    shadowColor: '#0E1A2C', shadowOpacity: 0.16, shadowRadius: 10, shadowOffset: { width: 0, height: 4 }, elevation: 4,
  },
  card: {
    marginBottom: 8, padding: 14, borderRadius: 16, backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.divider, gap: 8,
  },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 999, backgroundColor: t.colors.brandTertiary },
  restore: {
    position: 'absolute', right: 16, paddingHorizontal: 12, paddingVertical: 8, borderRadius: 999,
    backgroundColor: t.colors.brand,
  },
}));
