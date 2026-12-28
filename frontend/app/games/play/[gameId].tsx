import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, AppState, Pressable, View } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { InlineNotice } from '@/src/components/InlineNotice';
import { ScrollView } from '@/src/components/Scrollable';
import { api } from '@/src/api/client';
import {
  GAME_LABELS,
  type ActiveSession,
  type AttemptResult,
  type Difficulty,
  type GameId,
  type GameSessionSummary,
} from '@/src/utils/games';
import { GameCompletionView, GameHUD, GamePauseModal } from '@/src/components/games/GameChrome';
import { MatchCardsGame } from '@/src/components/games/MatchCardsGame';
import { MemoryCardsGame } from '@/src/components/games/MemoryCardsGame';
import { SpeedBlitzGame } from '@/src/components/games/SpeedBlitzGame';
import { WordBuilderGame } from '@/src/components/games/WordBuilderGame';
import { CrosswordGame } from '@/src/components/games/CrosswordGame';
import { GravityChallengeGame } from '@/src/components/games/GravityChallengeGame';
import { RapidFireGame } from '@/src/components/games/RapidFireGame';
import { GuessTheImageGame } from '@/src/components/games/GuessTheImageGame';
import { DailyTreasureHuntGame } from '@/src/components/games/DailyTreasureHuntGame';

export default function PlayGameScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const params = useLocalSearchParams<{ gameId: string; difficulty?: string; relaxed?: string; collection_id?: string }>();
  const gameId = String(params.gameId || 'match_cards') as GameId;
  const collectionId = params.collection_id ? String(params.collection_id) : '';
  const initialDiff = (['easy', 'medium', 'hard'].includes(String(params.difficulty)) ? params.difficulty : 'medium') as Difficulty;
  const [relaxed, setRelaxed] = useState(params.relaxed === '1');

  const [session, setSession] = useState<ActiveSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [score, setScore] = useState(0);
  const [streak, setStreak] = useState(0);
  const [resolved, setResolved] = useState(0);
  const [paused, setPaused] = useState(false);
  const [summary, setSummary] = useState<GameSessionSummary | null>(null);
  const sessionStartRef = useRef(0);
  const completingRef = useRef(false);

  const startNewSession = useCallback(async (diff: Difficulty = initialDiff, useRelaxed: boolean = relaxed) => {
    setLoading(true);
    setErrorMsg(null);
    setSummary(null);
    setPaused(false);
    setScore(0);
    setStreak(0);
    setResolved(0);
    completingRef.current = false;
    try {
      const endpoint = collectionId ? `/library/collections/${collectionId}/game` : '/games/sessions';
      const s = await api<ActiveSession>(endpoint, {
        method: 'POST',
        body: { game_id: gameId, difficulty: diff, relaxed: useRelaxed },
      });
      setSession(s);
      sessionStartRef.current = Date.now();
    } catch {
      setErrorMsg(
        collectionId
          ? 'This collection does not have enough eligible canonical words for this game yet.'
          : 'Could not start this game session. Please check your connection and retry.',
      );
    } finally {
      setLoading(false);
    }
  }, [gameId, initialDiff, relaxed, collectionId]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const endpoint = collectionId ? `/library/collections/${collectionId}/game` : '/games/sessions';
        const s = await api<ActiveSession>(endpoint, {
          method: 'POST',
          body: { game_id: gameId, difficulty: initialDiff, relaxed },
        });
        if (!active) return;
        setSession(s);
        sessionStartRef.current = Date.now();
      } catch {
        if (!active) return;
        setErrorMsg(
          collectionId
            ? 'This collection does not have enough eligible canonical words for this game yet.'
            : 'Could not start this game session. Please check your connection and retry.',
        );
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
    // Run once for initial mount / gameId switch; user toggles call startNewSession directly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId]);

  // Auto-pause when the app moves to background
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      if (state !== 'active' && session && !summary) {
        setPaused(true);
      }
    });
    return () => sub.remove();
  }, [session, summary]);

  const handleAttempt = async (itemId: string, answer: any, responseMs: number): Promise<AttemptResult> => {
    if (!session) throw new Error('No active session');
    const idemKey = `${session.id}:${itemId}:${String(answer)}`;
    const res = await api<AttemptResult>(`/games/sessions/${session.id}/attempt`, {
      method: 'POST',
      body: { item_id: itemId, answer, response_ms: responseMs, idempotency_key: idemKey },
    });
    setScore(res.score);
    setStreak(res.current_streak);
    setResolved(res.completed_item_ids.length);
    return res;
  };

  const handleHint = async (itemId: string): Promise<string> => {
    if (!session) return '';
    const res = await api<{ hint: string; score: number }>(`/games/sessions/${session.id}/hint`, {
      method: 'POST',
      body: { item_id: itemId },
    });
    setScore(res.score);
    return res.hint;
  };

  const handleComplete = async () => {
    if (!session || completingRef.current) return;
    completingRef.current = true;
    try {
      const durationMs = Math.max(0, Date.now() - sessionStartRef.current);
      const sum = await api<GameSessionSummary>(`/games/sessions/${session.id}/complete`, {
        method: 'POST',
        body: { duration_ms: durationMs },
      });
      setSummary(sum);
      qc.invalidateQueries({ queryKey: ['games', 'hub'] });
    } catch {
      completingRef.current = false;
      setErrorMsg('Could not save completion summary. Please try again.');
    }
  };

  const togglePause = async () => {
    const next = !paused;
    setPaused(next);
    if (session) {
      api(`/games/sessions/${session.id}/state`, {
        method: 'POST',
        body: { action: next ? 'pause' : 'resume' },
      }).catch(() => {});
    }
  };

  const exitToHub = () => {
    if (session && !summary) {
      api(`/games/sessions/${session.id}/state`, { method: 'POST', body: { action: 'abandon' } }).catch(() => {});
    }
    if (router.canGoBack()) router.back();
    else router.replace('/games' as Href);
  };

  const title = GAME_LABELS[gameId] ?? 'Vocabist Game';

  if (loading) {
    return (
      <View style={[styles.center, { paddingTop: insets.top }]} testID="game-loading">
        <ActivityIndicator color={colors.brand} size="large" />
        <AppText size={13} color={colors.muted} style={{ marginTop: 10 }}>{`Preparing ${title}…`}</AppText>
      </View>
    );
  }

  if (errorMsg && !session) {
    return (
      <View style={[styles.center, { paddingHorizontal: 24, paddingTop: insets.top }]} testID="game-error">
        <InlineNotice message={errorMsg} action={{ label: 'Retry', onPress: () => startNewSession() }} />
        <Button label="Back to Games Hub" variant="ghost" onPress={exitToHub} style={{ marginTop: 16 }} />
      </View>
    );
  }

  if (summary) {
    return (
      <View style={[styles.container, { paddingTop: insets.top + 12, paddingBottom: insets.bottom + 16 }]}>
        <GameCompletionView
          summary={summary}
          onReplay={() => startNewSession(summary.difficulty, relaxed)}
          onBackToHub={() => router.replace('/games' as Href)}
          onAskRaman={(wordId) => router.push((wordId ? `/raman?word_id=${encodeURIComponent(wordId)}&mode=revision` : '/raman') as Href)}
        />
      </View>
    );
  }

  const p = session?.payload ?? {};

  return (
    <View style={[styles.container, { paddingTop: insets.top + 6 }]} testID="game-play-screen">
      <GameHUD
        title={title}
        score={score}
        progressCurrent={resolved}
        progressTotal={session?.total_items ?? 0}
        streak={streak}
        paused={paused}
        onBack={() => setPaused(true)}
        onTogglePause={togglePause}
        extraRight={
          gameId === 'speed_blitz' ? (
            <Pressable
              onPress={() => {
                const next = !relaxed;
                setRelaxed(next);
                startNewSession(session?.difficulty ?? initialDiff, next);
              }}
              style={styles.relaxedBtn}
              testID="blitz-relaxed-toggle"
            >
              <AppText size={10} weight="medium" color={colors.brand}>{relaxed ? 'Relaxed' : 'Timed'}</AppText>
            </Pressable>
          ) : null
        }
      />

      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: insets.bottom + 24 }}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        {errorMsg ? <InlineNotice message={errorMsg} /> : null}

        {gameId === 'match_cards' ? (
          <MatchCardsGame
            words={p.words ?? []}
            definitions={p.definitions ?? []}
            paused={paused}
            onAttempt={handleAttempt}
            onHint={handleHint}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'memory_cards' ? (
          <MemoryCardsGame
            cards={p.cards ?? []}
            totalPairs={p.total_items ?? 0}
            paused={paused}
            onAttempt={handleAttempt}
            onHint={handleHint}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'speed_blitz' ? (
          <SpeedBlitzGame
            questions={p.questions ?? []}
            relaxed={Boolean(p.relaxed)}
            paused={paused}
            onAttempt={handleAttempt}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'word_builder' ? (
          <WordBuilderGame
            items={p.items ?? []}
            paused={paused}
            onAttempt={handleAttempt}
            onHint={handleHint}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'crossword' ? (
          <CrosswordGame
            rows={p.rows ?? 0}
            cols={p.cols ?? 0}
            activeCells={p.active_cells ?? []}
            entries={p.entries ?? []}
            paused={paused}
            onAttempt={handleAttempt}
            onHint={handleHint}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'rapid_fire' ? (
          <RapidFireGame
            rounds={p.rounds ?? []}
            paused={paused}
            onAttempt={handleAttempt}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'guess_the_image' ? (
          <GuessTheImageGame
            cards={p.cards ?? []}
            paused={paused}
            onAttempt={handleAttempt}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'daily_treasure_hunt' ? (
          <DailyTreasureHuntGame
            treasures={p.treasures ?? []}
            dailyKeyUtc={p.daily_key_utc}
            paused={paused}
            onAttempt={handleAttempt}
            onAllSolved={handleComplete}
          />
        ) : (
          <GravityChallengeGame
            waves={p.waves ?? []}
            initialLives={p.lives ?? 3}
            paused={paused}
            onAttempt={handleAttempt}
            onAllSolved={handleComplete}
          />
        )}
      </ScrollView>

      <GamePauseModal visible={paused} onResume={togglePause} onQuit={exitToHub} />
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  center: { flex: 1, backgroundColor: t.colors.surface, alignItems: 'center', justifyContent: 'center' },
  relaxedBtn: {
    paddingHorizontal: 8, paddingVertical: 4, borderRadius: 12,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
}));
