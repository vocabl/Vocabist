import React from 'react';
import { Pressable, StyleProp, ViewStyle } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { IconTile } from '../ListRow';
import { Icon } from '../Icon';
import { ProgressBar } from '../ProgressBar';

export type Collection = { slug: string; name: string; icon?: string; word_count: number; description?: string };

type Props = {
  item: Collection;
  onPress: () => void;
  /** Fixed width for horizontal rails; omit in grids and pass `style`. */
  width?: number;
  /** Words the student has practised in this collection (real progress only). */
  practised?: number;
  style?: StyleProp<ViewStyle>;
  testID?: string;
};

/** Preview of a vocabulary collection (topic): icon, name, short description, size and progress. */
export function CollectionTile({ item, onPress, width, practised, style, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const started = typeof practised === 'number' && practised > 0 && item.word_count > 0;
  const countLine = started
    ? `${Math.min(practised!, item.word_count)} of ${item.word_count} practised`
    : `${item.word_count} ${item.word_count === 1 ? 'word' : 'words'}`;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, ${countLine}`}
      style={({ pressed }) => [styles.tile, width ? { width } : null, style, pressed && styles.pressed]}
    >
      <IconTile name={(item.icon || 'book-open-variant') as React.ComponentProps<typeof Icon>['name']} size={40} />
      <AppText variant="bodyStrong" numberOfLines={2} style={{ marginTop: 12 }}>{item.name}</AppText>
      {item.description ? (
        <AppText variant="caption" color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>{item.description}</AppText>
      ) : null}
      <AppText variant="overline" color={colors.onSurfaceTertiary} style={{ marginTop: 'auto', paddingTop: 10 }}>
        {countLine}
      </AppText>
      {started ? <ProgressBar value={practised! / item.word_count} height={4} style={{ marginTop: 6 }} /> : null}
    </Pressable>
  );
}

const useStyles = makeStyles((t) => ({
  tile: {
    minHeight: 168,
    backgroundColor: t.colors.surfaceSecondary,
    borderRadius: t.radius.lg,
    borderWidth: 1,
    borderColor: t.colors.border,
    padding: t.spacing.lg,
  },
  pressed: { backgroundColor: t.colors.surfaceTertiary },
}));
