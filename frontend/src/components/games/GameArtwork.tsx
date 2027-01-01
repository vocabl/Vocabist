import React from 'react';
import { View } from 'react-native';
import { makeStyles, useTheme } from '@/src/theme';
import { Icon } from '@/src/components/Icon';
import type { GameId } from '@/src/utils/games';

/**
 * Custom per-game artwork tiles for the Games Hub: a distinctive icon composition on the
 * approved Warm Chalk / Deep Lagoon background with a per-game accent well. No stock imagery.
 */

const ART: Record<GameId, { bg: 'brand' | 'accent'; icons: string[]; secondary: string }> = {
  match_cards: { bg: 'brand', icons: ['cards-outline', 'link-variant'], secondary: 'shuffle-variant' },
  memory_cards: { bg: 'accent', icons: ['grid', 'brain'], secondary: 'eye-outline' },
  speed_blitz: { bg: 'accent', icons: ['lightning-bolt', 'timer-outline'], secondary: 'gauge' },
  word_builder: { bg: 'brand', icons: ['format-letter-case', 'puzzle-outline'], secondary: 'hammer-wrench' },
  crossword: { bg: 'brand', icons: ['grid-large', 'pencil-outline'], secondary: 'format-text' },
  gravity_challenge: { bg: 'accent', icons: ['arrow-down-bold-hexagon-outline', 'basket-outline'], secondary: 'meteor' },
  rapid_fire: { bg: 'accent', icons: ['target', 'flash-outline'], secondary: 'bullseye-arrow' },
  guess_the_image: { bg: 'brand', icons: ['image-outline', 'magnify'], secondary: 'camera-outline' },
  daily_treasure_hunt: { bg: 'accent', icons: ['treasure-chest', 'map-marker-path'], secondary: 'compass-outline' },
};

export function GameArtwork({ gameId, size = 56 }: { gameId: GameId; size?: number }) {
  const styles = useStyles(size);
  const { colors, stage } = useTheme();
  const art = ART[gameId] ?? ART.match_cards;
  const well = art.bg === 'accent' ? stage.highlightBg : colors.brandTertiary;
  const ink = art.bg === 'accent' ? colors.accent : colors.brand;
  return (
    <View style={styles.tile} testID={`game-artwork-${gameId}`} accessibilityElementsHidden importantForAccessibility="no">
      <View style={[styles.well, { backgroundColor: well }]}>
        <Icon name={art.icons[0] as any} size={size * 0.42} color={ink} />
      </View>
      <View style={[styles.badge, { backgroundColor: art.bg === 'accent' ? colors.brandTertiary : stage.highlightBg }]}>
        <Icon name={art.icons[1] as any} size={size * 0.2} color={art.bg === 'accent' ? colors.brand : colors.accent} />
      </View>
    </View>
  );
}

const useStyles = (size: number) =>
  makeStyles(() => ({
    tile: { width: size, height: size },
    well: {
      width: size, height: size, borderRadius: size * 0.28,
      alignItems: 'center', justifyContent: 'center',
    },
    badge: {
      position: 'absolute', right: -4, bottom: -4,
      width: size * 0.36, height: size * 0.36, borderRadius: size * 0.18,
      alignItems: 'center', justifyContent: 'center',
    },
  }))();
