import React, { useState } from 'react';
import { Pressable, ScrollView as RNScrollView, View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { BackHeader } from '@/src/components/BackHeader';
import { Button } from '@/src/components/Button';
import { Card } from '@/src/components/Card';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { api } from '@/src/api/client';
import {
  difficultyLabel,
  filterGamesByCategory,
  GAME_LABELS,
  type Difficulty,
  type GamesHubData,
} from '@/src/utils/games';

export default function GamesHub() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const [category, setCategory] = useState('All');
  const [difficulty, setDifficulty] = useState<Difficulty>('medium');

  const hubQ = useQuery({
    queryKey: ['games', 'hub'],
    queryFn: () => api<GamesHubData>('/games/hub'),
  });

  const go = (href: string) => router.push(href as Href);
  const startGame = (gameId: string, diff?: Difficulty, relaxed = false) => {
    const d = diff ?? difficulty;
    go(`/games/play/${gameId}?difficulty=${d}${relaxed ? '&relaxed=1' : ''}`);
  };

  const d = hubQ.data;
  const visibleGames = d ? filterGamesByCategory(d.games, category) : [];

  return (
    <Screen testID="games-hub-screen" refreshing={hubQ.isRefetching} onRefresh={() => hubQ.refetch()}>
      <BackHeader
        title="Games"
        subtitle="Playful vocabulary reinforcement grounded in Word DNA."
        fallback="/(tabs)/practice"
        testID="games-hub-title"
      />

      {hubQ.isLoading ? (
        <View style={{ gap: 12 }}>
          <Skeleton height={150} rounded={20} />
          <Skeleton height={110} rounded={16} />
          <Skeleton height={110} rounded={16} />
        </View>
      ) : hubQ.isError || !d ? (
        <InlineNotice
          message="Couldn't load Games Hub. Check your connection and try again."
          action={{ label: 'Retry', onPress: () => hubQ.refetch() }}
        />
      ) : (
        <View style={{ gap: 20 }}>
          {/* Featured Game of the Day */}
          <Card style={styles.featuredCard} testID="games-featured-card">
            <View style={styles.featuredTop}>
              <View style={styles.featuredBadge}>
                <Icon name="star-four-points" size={12} color={colors.onAccent} />
                <AppText size={10} weight="semibold" color={colors.onAccent}>FEATURED TODAY</AppText>
              </View>
              <AppText size={11} color={colors.onSurfaceInverse} style={{ opacity: 0.78 }}>
                {`${d.featured_game.estimated_minutes} min · ${d.featured_game.category}`}
              </AppText>
            </View>
            <AppText variant="display" color={colors.onSurfaceInverse} style={{ marginTop: 8 }}>
              {d.featured_game.name}
            </AppText>
            <AppText size={13} color={colors.onSurfaceInverse} style={{ opacity: 0.86, marginTop: 4, lineHeight: 19 }}>
              {d.featured_game.description}
            </AppText>
            <View style={{ marginTop: 14 }}>
              <Button
                label={`Play ${d.featured_game.name}`}
                icon="play"
                variant="secondary"
                onPress={() => startGame(d.featured_game.id, d.stats.recommended_difficulty)}
                testID="games-featured-play"
              />
            </View>
          </Card>

          {/* Daily Learning Challenge */}
          <Card style={styles.challengeCard} testID="games-daily-challenge">
            <View style={styles.rowBetween}>
              <View style={{ flex: 1, gap: 2 }}>
                <AppText variant="overline" color={colors.accent}>Daily Challenge</AppText>
                <AppText weight="semibold" size={15}>{d.daily_challenge.game_name}</AppText>
                <AppText size={12} color={colors.muted}>{d.daily_challenge.target}</AppText>
              </View>
              <Pressable
                onPress={() => startGame(d.daily_challenge.game_id, d.daily_challenge.difficulty)}
                style={[styles.challengeBtn, d.daily_challenge.completed && styles.challengeDone]}
                testID="games-daily-play"
              >
                <Icon
                  name={d.daily_challenge.completed ? 'check' : 'play'}
                  size={16}
                  color={d.daily_challenge.completed ? colors.success : colors.onBrand}
                />
                <AppText size={12} weight="semibold" color={d.daily_challenge.completed ? colors.success : colors.onBrand}>
                  {d.daily_challenge.completed ? 'Done' : 'Start'}
                </AppText>
              </Pressable>
            </View>
          </Card>

          {/* Personal Game Statistics */}
          <View testID="games-stats-section">
            <SectionHeader title="Your progress" />
            <View style={styles.statsGrid}>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.brand}>{String(d.stats.completed_sessions)}</AppText>
                <AppText size={11} color={colors.muted}>Completed</AppText>
              </View>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.success}>{`${d.stats.avg_accuracy}%`}</AppText>
                <AppText size={11} color={colors.muted}>Avg accuracy</AppText>
              </View>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.accent}>{String(d.stats.best_score)}</AppText>
                <AppText size={11} color={colors.muted}>Best score</AppText>
              </View>
            </View>
            <AppText size={11} color={colors.muted} style={{ marginTop: 6 }}>
              Games build practice signals only; FSRS-6 remains the sole authority for review scheduling and mastery.
            </AppText>
          </View>

          {/* Difficulty Selector */}
          <View style={{ gap: 8 }}>
            <AppText variant="overline" color={colors.muted}>Default difficulty</AppText>
            <View style={styles.diffRow}>
              {(['easy', 'medium', 'hard'] as Difficulty[]).map((lv) => {
                const active = difficulty === lv;
                return (
                  <Pressable
                    key={lv}
                    onPress={() => setDifficulty(lv)}
                    style={[styles.diffChip, active && styles.diffChipActive]}
                    testID={`games-difficulty-${lv}`}
                  >
                    <AppText size={12} weight="medium" color={active ? colors.onBrand : colors.onSurfaceTertiary}>
                      {difficultyLabel(lv)}
                    </AppText>
                  </Pressable>
                );
              })}
            </View>
          </View>

          {/* Categories */}
          <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {d.categories.map((cat) => {
              const active = category === cat;
              return (
                <Pressable
                  key={cat}
                  onPress={() => setCategory(cat)}
                  style={[styles.catChip, active && styles.catChipActive]}
                  testID={`games-cat-${cat}`}
                >
                  <AppText size={12} weight="medium" color={active ? colors.onBrand : colors.onSurfaceTertiary}>
                    {cat}
                  </AppText>
                </Pressable>
              );
            })}
          </RNScrollView>

          {/* Six Playable Games */}
          <View style={{ gap: 12 }} testID="games-catalog">
            <SectionHeader title={`Available games (${visibleGames.length})`} />
            {visibleGames.map((g) => {
              const pg = d.stats.per_game.find((p) => p.game_id === g.id);
              return (
                <Card
                  key={g.id}
                  onPress={() => startGame(g.id)}
                  style={styles.gameCard}
                  testID={`game-card-${g.id}`}
                  accessibilityLabel={`Play ${g.name}, ${g.tagline}`}
                >
                  <View style={styles.gameRow}>
                    <View style={[styles.gameIcon, g.accent_token === 'accent' && styles.gameIconAccent]}>
                      <Icon
                        name={g.icon as any}
                        size={24}
                        color={g.accent_token === 'accent' ? colors.accent : colors.brand}
                      />
                    </View>
                    <View style={{ flex: 1, gap: 2 }}>
                      <View style={styles.nameLine}>
                        <AppText weight="semibold" size={16}>{g.name}</AppText>
                        <AppText size={11} color={colors.muted}>{`~${g.estimated_minutes}m`}</AppText>
                      </View>
                      <AppText size={13} color={colors.muted} numberOfLines={2}>{g.tagline}</AppText>
                      <AppText size={11} color={colors.onSurfaceTertiary} style={{ marginTop: 2 }}>
                        {pg && pg.completed > 0
                          ? `Best ${pg.best_score} · Avg ${pg.avg_accuracy}% · ${pg.completed} played`
                          : `${g.category} · ${g.difficulty_levels.map(difficultyLabel).join(' / ')}`}
                      </AppText>
                    </View>
                    <Icon name="chevron-right" size={20} color={colors.muted} />
                  </View>
                </Card>
              );
            })}
          </View>

          {/* Recently Played & Session History */}
          <View style={{ gap: 8 }} testID="games-history-section">
            <SectionHeader title="Recent sessions" />
            {d.recent_sessions.length === 0 ? (
              <Card>
                <AppText size={13} color={colors.muted}>No sessions played yet. Pick any game above to begin.</AppText>
              </Card>
            ) : (
              d.recent_sessions.slice(0, 6).map((s) => (
                <Card
                  key={s.id}
                  onPress={() => startGame(s.game_id, s.difficulty)}
                  style={styles.histRow}
                  testID={`game-history-${s.id}`}
                >
                  <View style={{ flex: 1 }}>
                    <AppText weight="medium" size={14}>{GAME_LABELS[s.game_id] ?? s.game_id}</AppText>
                    <AppText size={11} color={colors.muted}>
                      {`${s.difficulty} · ${s.status} · ${s.accuracy}% accuracy`}
                    </AppText>
                  </View>
                  <AppText weight="semibold" size={14} color={colors.brand}>{String(s.score)}</AppText>
                  <Icon name="replay" size={16} color={colors.muted} />
                </Card>
              ))
            )}
          </View>

          {/* Preserved Future Roadmap (transparently non-playable) */}
          <View style={{ gap: 6 }} testID="games-roadmap-section">
            <SectionHeader title="Coming later" />
            <Card>
              <AppText size={12} color={colors.muted} style={{ lineHeight: 18 }}>
                {d.future_backlog.map((b) => b.name).join(' · ')}
              </AppText>
            </Card>
          </View>
        </View>
      )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  featuredCard: { backgroundColor: t.colors.surfaceInverse, borderColor: t.colors.brand, padding: t.spacing.xl },
  featuredTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  featuredBadge: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    backgroundColor: t.colors.accent, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 10,
  },
  challengeCard: { borderColor: t.colors.accent, backgroundColor: t.colors.surfaceSecondary },
  rowBetween: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  challengeBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 5,
    backgroundColor: t.colors.brand, paddingHorizontal: 14, paddingVertical: 9, borderRadius: 16,
  },
  challengeDone: { backgroundColor: t.colors.successSoft, borderWidth: 1, borderColor: t.colors.success },
  statsGrid: { flexDirection: 'row', gap: 10 },
  statTile: {
    flex: 1, alignItems: 'center', backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md,
    paddingVertical: 14, gap: 2,
  },
  diffRow: { flexDirection: 'row', gap: 8 },
  diffChip: {
    flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: 14,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  diffChipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  catChip: {
    paddingHorizontal: 12, paddingVertical: 7, borderRadius: 16,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  catChipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  gameCard: { padding: t.spacing.md },
  gameRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  gameIcon: {
    width: 48, height: 48, borderRadius: t.radius.md,
    backgroundColor: t.colors.brandTertiary, alignItems: 'center', justifyContent: 'center',
  },
  gameIconAccent: { backgroundColor: t.colors.warningSoft },
  nameLine: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 6 },
  histRow: { flexDirection: 'row', alignItems: 'center', gap: 10, padding: t.spacing.md },
}));
