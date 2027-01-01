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
import { GameArtwork } from '@/src/components/games/GameArtwork';
import { RevealBlock } from '@/src/components/Motion';

export default function GamesHub() {
  const styles = useStyles();
  const { colors, stage } = useTheme();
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
          <RevealBlock step={0}>
            <Card style={styles.featuredCard} testID="games-featured-card">
              <View style={styles.featuredTop}>
                <View style={styles.featuredBadge}>
                  <Icon name="star-four-points" size={12} color="#14181F" />
                  <AppText size={10} weight="semibold" color="#14181F">FEATURED TODAY</AppText>
                </View>
                <AppText size={11} color={stage.arcadeInk} style={{ opacity: 0.86 }}>
                  {`${d.featured_game.estimated_minutes} min · ${difficultyLabel(d.stats.recommended_difficulty)}`}
                </AppText>
              </View>
              <View style={styles.featuredMain}>
                <View style={{ flex: 1 }}>
                  <AppText variant="display" color={stage.arcadeInk} style={{ marginTop: 8 }}>
                    {d.featured_game.name}
                  </AppText>
                  <AppText size={13} color={stage.arcadeInk} style={{ opacity: 0.9, marginTop: 4, lineHeight: 19 }}>
                    {d.featured_game.description}
                  </AppText>
                </View>
                <View style={styles.featuredArt}>
                  <GameArtwork gameId={d.featured_game.id} size={72} />
                </View>
              </View>
              <View style={{ marginTop: 14 }}>
                <Button
                  label={`Play ${d.featured_game.name}`}
                  icon="play"
                  variant="inverse"
                  onPress={() => startGame(d.featured_game.id, d.stats.recommended_difficulty)}
                  testID="games-featured-play"
                />
              </View>
            </Card>
          </RevealBlock>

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
            <View style={styles.statsGrid} testID="games-stats-grid">
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.brand}>{String(d.stats.completed_sessions)}</AppText>
                <AppText size={11} color={colors.muted}>Completed</AppText>
              </View>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.success}>{`${d.stats.question_accuracy ?? d.stats.avg_accuracy}%`}</AppText>
                <AppText size={11} color={colors.muted}>Accuracy</AppText>
              </View>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.accent}>{String(d.stats.best_score)}</AppText>
                <AppText size={11} color={colors.muted}>Best score</AppText>
              </View>
              <View style={styles.statTile}>
                <AppText weight="semibold" size={22} color={colors.onSurface}>{String(d.stats.current_streak_days ?? 0)}</AppText>
                <AppText size={11} color={colors.muted}>Day streak</AppText>
              </View>
            </View>
            {(d.stats.active_sessions ?? 0) > 0 || (d.stats.abandoned_sessions ?? 0) > 0 || (d.stats.answered_questions ?? 0) > 0 ? (
              <AppText size={11} color={colors.muted} style={{ marginTop: 6 }} testID="games-stats-detail">
                {`${d.stats.active_sessions ?? 0} in progress · ${d.stats.abandoned_sessions ?? 0} abandoned · ${d.stats.answered_questions ?? 0} questions answered`}
              </AppText>
            ) : null}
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
                    accessibilityRole="button"
                    accessibilityState={{ selected: active }}
                    accessibilityLabel={`${difficultyLabel(lv)} difficulty`}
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
                  accessibilityRole="button"
                  accessibilityState={{ selected: active }}
                  accessibilityLabel={`${cat} category`}
                >
                  <AppText size={12} weight="medium" color={active ? colors.onBrand : colors.onSurfaceTertiary}>
                    {cat}
                  </AppText>
                </Pressable>
              );
            })}
          </RNScrollView>

          {/* Nine Playable Games */}
          <View style={{ gap: 12 }} testID="games-catalog">
            <SectionHeader title={`Available games (${visibleGames.length})`} />
            {visibleGames.map((g) => {
              const pg = d.stats.per_game.find((p) => p.game_id === g.id);
              const unfinished = pg ? pg.played - pg.completed : 0;
              return (
                <Card
                  key={g.id}
                  onPress={() => startGame(g.id)}
                  style={styles.gameCard}
                  testID={`game-card-${g.id}`}
                  accessibilityLabel={`Play ${g.name}, ${g.tagline}`}
                >
                  <View style={styles.gameRow}>
                    <GameArtwork gameId={g.id} size={52} />
                    <View style={{ flex: 1, gap: 2 }}>
                      <View style={styles.nameLine}>
                        <AppText weight="semibold" size={16}>{g.name}</AppText>
                        <AppText size={11} color={colors.muted}>{`~${g.estimated_minutes}m`}</AppText>
                      </View>
                      <AppText size={13} color={colors.muted} numberOfLines={2}>{g.tagline}</AppText>
                      <AppText size={11} color={colors.onSurfaceTertiary} style={{ marginTop: 2 }}>
                        {pg && pg.completed > 0
                          ? `Best ${pg.best_score} · Avg ${pg.avg_accuracy}% · ${pg.completed} completed`
                          : `${g.category} · ${g.difficulty_levels.map(difficultyLabel).join(' / ')}`}
                      </AppText>
                      {unfinished > 0 ? (
                        <AppText size={10} color={colors.accent} testID={`game-in-progress-${g.id}`}>
                          {`${unfinished} session${unfinished === 1 ? '' : 's'} incomplete (in progress or abandoned)`}
                        </AppText>
                      ) : null}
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
                  accessibilityLabel={`Replay ${GAME_LABELS[s.game_id] ?? s.game_id}, ${difficultyLabel(s.difficulty)}, ${s.status}, ${s.accuracy}% accuracy`}
                >
                  <View style={{ flex: 1 }}>
                    <AppText weight="medium" size={14}>{GAME_LABELS[s.game_id] ?? s.game_id}</AppText>
                    <AppText size={11} color={colors.muted}>
                      {`${difficultyLabel(s.difficulty)} · ${s.status === 'active' ? 'In progress' : s.status === 'paused' ? 'Paused' : s.status === 'abandoned' ? 'Abandoned' : 'Completed'} · ${s.accuracy}% accuracy`}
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
  featuredCard: { backgroundColor: t.stage.arcadeBg, borderWidth: 0, borderRadius: t.radius.lg, padding: t.spacing.xl },
  featuredTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  featuredBadge: {
    flexDirection: 'row', alignItems: 'center', gap: 4,
    backgroundColor: t.stage.heroProgress, paddingHorizontal: 10, paddingVertical: 4, borderRadius: t.radius.pill,
  },
  challengeCard: { borderWidth: 0, backgroundColor: t.colors.surfaceTertiary },
  rowBetween: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  challengeBtn: {
    flexDirection: 'row', alignItems: 'center', gap: 5,
    backgroundColor: t.colors.accent, paddingHorizontal: 14, paddingVertical: 9, borderRadius: t.radius.pill,
  },
  challengeDone: { backgroundColor: t.colors.successSoft },
  statsGrid: { flexDirection: 'row', gap: 10 },
  statTile: {
    flex: 1, alignItems: 'center', backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg, paddingVertical: 14, gap: 2,
  },
  diffRow: { flexDirection: 'row', gap: 8 },
  diffChip: {
    flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  diffChipActive: { backgroundColor: t.colors.brand },
  catChip: {
    paddingHorizontal: 14, paddingVertical: 7, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  catChipActive: { backgroundColor: t.colors.brand },
  gameCard: { padding: t.spacing.md },
  gameCardPressed: { opacity: 0.85, transform: [{ scale: 0.99 }] },
  gameRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  featuredMain: { flexDirection: 'row', alignItems: 'flex-start', gap: 12, marginTop: 4 },
  featuredArt: { opacity: 0.95 },
  nameLine: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 6 },
  histRow: { flexDirection: 'row', alignItems: 'center', gap: 10, padding: t.spacing.md },
}));
