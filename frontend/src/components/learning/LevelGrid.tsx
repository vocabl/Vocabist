import React from 'react';
import { View, Pressable } from 'react-native';
import { cefrTones, makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';

/** `word_count` is null when counts could not be loaded (the card still opens the list). */
export type LevelInfo = { cefr: string; name: string; word_count: number | null; is_student_level?: boolean };

type Props = {
  levels: LevelInfo[];
  selected?: string;
  onSelect: (cefr: string) => void;
  testID?: string;
};

/** Six CEFR level cards in a 3-column grid with real published word counts. */
export function LevelGrid({ levels, selected, onSelect, testID }: Props) {
  const styles = useStyles();
  const { colors, scheme } = useTheme();
  return (
    <View style={styles.grid} testID={testID}>
      {levels.map((l) => {
        const isSel = selected === l.cefr;
        const empty = l.word_count === 0;
        const band = l.cefr.toUpperCase()[0];
        const tone = band === 'A' ? cefrTones[scheme].A : band === 'C' ? cefrTones[scheme].C : cefrTones[scheme].B;
        return (
          <Pressable
            key={l.cefr}
            testID={`level-card-${l.cefr}`}
            onPress={() => onSelect(l.cefr)}
            disabled={empty}
            accessibilityRole="button"
            accessibilityState={{ selected: isSel, disabled: empty }}
            accessibilityLabel={`${l.cefr}, ${l.name}${l.word_count == null ? '' : `, ${l.word_count} words`}${l.is_student_level ? ', your level' : ''}`}
            style={({ pressed }) => [
              styles.card,
              isSel && styles.selected,
              empty && styles.empty,
              pressed && !isSel && styles.pressed,
            ]}
          >
            <View style={styles.top}>
              <View style={[styles.badge, { backgroundColor: isSel ? 'rgba(255,255,255,0.2)' : tone.bg }]}>
                <AppText variant="label" color={isSel ? colors.onBrand : tone.ink}>{l.cefr}</AppText>
              </View>
              {l.is_student_level ? (
                <View style={[styles.mine, isSel && { backgroundColor: 'rgba(255,255,255,0.22)' }]}>
                  <AppText size={10} weight="semibold" color={isSel ? colors.onBrand : colors.onBrandTertiary}>YOU</AppText>
                </View>
              ) : null}
            </View>
            <AppText variant="caption" weight="medium" numberOfLines={2} color={isSel ? colors.onBrand : colors.onSurface} style={{ marginTop: 8 }}>
              {l.name}
            </AppText>
            <AppText variant="overline" color={isSel ? colors.onBrand : colors.muted} style={{ marginTop: 6 }}>
              {l.word_count == null ? 'Browse words' : empty ? 'Coming soon' : `${l.word_count} words`}
            </AppText>
          </Pressable>
        );
      })}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  card: {
    flexBasis: '31%',
    flexGrow: 1,
    minHeight: 96,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.md,
    borderWidth: 1.5,
    borderBottomWidth: 3,
    borderColor: t.colors.border,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.md,
  },
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 4 },
  badge: { paddingHorizontal: 8, paddingVertical: 2, borderRadius: t.radius.sm },
  mine: { paddingHorizontal: 6, paddingVertical: 2, borderRadius: t.radius.sm, backgroundColor: t.colors.brandTertiary },
  selected: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  empty: { opacity: 0.55 },
  pressed: { backgroundColor: t.colors.surfaceTertiary, transform: [{ scale: 0.985 }] },
}));
