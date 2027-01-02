import React from 'react';
import { Pressable, View } from 'react-native';
import { useRouter } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { api } from '@/src/api/client';
import { makeStyles, useTheme } from '@/src/theme';

export type RamanQuickAction = {
  key: string;
  label: string;
  description: string;
  kind: 'navigate' | 'ask';
  href: string | null;
  intent: string | null;
  message?: string;
  disabled?: boolean;
};

/** Icons stay a client decision, keyed by action. The API sends data, not presentation. */
const ACTION_ICONS = {
  todays_plan: 'calendar-check',
  review_due: 'refresh',
  syllabus: 'format-list-checks',
  quiz_me: 'help-circle-outline',
  learn_new: 'plus-circle-outline',
  my_progress: 'chart-line',
  mistakes: 'alert-circle-outline',
  explain_word: 'book-open-variant',
  exam_catalogue: 'school-outline',
} as const satisfies Record<string, React.ComponentProps<typeof Icon>['name']>;

const iconFor = (key: string): React.ComponentProps<typeof Icon>['name'] =>
  (ACTION_ICONS as Record<string, React.ComponentProps<typeof Icon>['name']>)[key] ?? 'lightbulb-on-outline';

export type RamanQuickActionsPayload = {
  target_exam_slug: string | null;
  target_exam_name: string | null;
  has_verified_syllabus: boolean;
  syllabus_statement: string | null;
  quick_actions: RamanQuickAction[];
};

/**
 * Tappable Raman quick actions. Everything a Vocabist screen already does is a deep link into
 * that screen; only what no screen answers falls back to the chat composer (`kind: 'ask'`).
 * Counts come from the learner's own FSRS-6 review state via `/raman/quick-actions` — the UI
 * never computes or estimates a number of its own.
 */
export function RamanQuickActions({ onAsk }: { onAsk: (message: string) => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();

  const q = useQuery({
    queryKey: ['raman', 'quick-actions'],
    queryFn: () => api<RamanQuickActionsPayload>('/raman/quick-actions'),
    staleTime: 60_000,
  });

  if (q.isLoading) {
    return (
      <View style={styles.wrap} testID="raman-quick-actions-loading">
        <AppText size={12} color={colors.muted}>Loading your quick actions…</AppText>
      </View>
    );
  }
  if (q.isError) {
    return (
      <Pressable style={styles.wrap} onPress={() => q.refetch()} accessibilityRole="button" testID="raman-quick-actions-retry">
        <AppText size={12} color={colors.error}>Couldn&apos;t load your quick actions. Tap to retry.</AppText>
      </Pressable>
    );
  }

  const actions = q.data?.quick_actions ?? [];
  const examName = q.data?.target_exam_name;

  return (
    <View style={styles.wrap} testID="raman-quick-actions">
      <AppText size={11} weight="semibold" color={colors.onSurfaceTertiary}>
        {examName ? `QUICK ACTIONS · ${examName.toUpperCase()}` : 'QUICK ACTIONS'}
      </AppText>
      <View style={styles.grid}>
        {actions.map((a) => (
          <Pressable
            key={a.key}
            disabled={a.disabled}
            onPress={() => {
              if (a.kind === 'navigate' && a.href) router.push(a.href as never);
              else onAsk(a.message || a.label);
            }}
            accessibilityRole="button"
            accessibilityLabel={`${a.label}. ${a.description}`}
            accessibilityState={{ disabled: Boolean(a.disabled) }}
            style={[styles.card, a.disabled && styles.cardDisabled]}
            testID={`raman-action-${a.key}`}
          >
            <View style={styles.cardHead}>
              <Icon name={iconFor(a.key)} size={18} color={a.disabled ? colors.muted : colors.brand} />
              <AppText size={13} weight="semibold" color={a.disabled ? colors.muted : colors.onSurface} numberOfLines={1} style={{ flex: 1 }}>
                {a.label}
              </AppText>
              {a.kind === 'navigate' ? (
                <Icon name="chevron-right" size={16} color={colors.muted} />
              ) : (
                <Icon name="message-outline" size={14} color={colors.muted} />
              )}
            </View>
            <AppText size={11} color={colors.onSurfaceTertiary} numberOfLines={2}>{a.description}</AppText>
          </Pressable>
        ))}
      </View>
      {q.data?.syllabus_statement ? (
        <AppText size={11} color={colors.muted} style={{ marginTop: 2 }} testID="raman-quick-actions-statement">
          {q.data.syllabus_statement}
        </AppText>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { width: '100%', gap: 8 },
  grid: { gap: 8 },
  card: {
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg,
    padding: t.spacing.md,
    gap: 4,
  },
  cardDisabled: { opacity: 0.55 },
  cardHead: { flexDirection: 'row', alignItems: 'center', gap: 8 },
}));
