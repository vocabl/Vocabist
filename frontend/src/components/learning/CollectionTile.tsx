import React from 'react';
import { Pressable } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '../AppText';
import { IconTile } from '../ListRow';
import { Icon } from '../Icon';

export type Collection = { slug: string; name: string; icon?: string; word_count: number; description?: string };

type Props = { item: Collection; onPress: () => void; width?: number; testID?: string };

/** Preview of a vocabulary collection (topic) for horizontal rails. */
export function CollectionTile({ item, onPress, width = 164, testID }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, ${item.word_count} words`}
      style={({ pressed }) => [styles.tile, { width }, pressed && styles.pressed]}
    >
      <IconTile name={(item.icon || 'book-open-variant') as React.ComponentProps<typeof Icon>['name']} size={40} />
      <AppText variant="bodyStrong" numberOfLines={2} style={{ marginTop: 12 }}>{item.name}</AppText>
      {item.description ? (
        <AppText variant="caption" color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>{item.description}</AppText>
      ) : null}
      <AppText variant="overline" color={colors.onSurfaceTertiary} style={{ marginTop: 'auto', paddingTop: 10 }}>
        {item.word_count} {item.word_count === 1 ? 'word' : 'words'}
      </AppText>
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
