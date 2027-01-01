import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, AppState, Pressable, View } from 'react-native';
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

const KNOWN_GAME_IDS = new Set<string>(Object.keys(GAME_LABELS));

function isSessionExpiredError(err: unknown): boolean {
  const msg = String((err as { message?: string } | null)?.message ?? '');
  return msg.toLowerCase().includes('session_expired');
}

export default function PlayGameScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const params = useLocalSearchParams<{ gameId: string; difficulty?: string; relaxed?: string; collection_id?: string }>();
  const rawGameId = String(params.gameId || 'match_cards');
  const isKnownGame = KNOWN_GAME_IDS.has(rawGameId);
  const gameId = rawGameId as GameId;
  const collectionId = params.collection_id ? String(params.collection_id) : '';
  const initialDiff = (['easy', 'medium', 'hard'].includes(String(params.difficulty)) ? params.difficulty : 'medium') as Difficulty;
  const [relaxed, setRelaxed] = useState(params.relaxed === '1');

  const [session, setSession] = useState<ActiveSession | null>(null);
  const [loading, setLoading] = useState(isKnownGame);
  const [errorMsg, setErrorMsg] = useState<string | null>(
    isKnownGame ? null : `Unknown game "${rawGameId}". Please return to Games Hub and pick an available game.`,
  );
  const [completionError, setCompletionError] = useState(false);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [score, setScore] = useState(0);
  const [streak, setStreak] = useState(0);
  const [resolved, setResolved] = useState(0);
  const [paused, setPaused] = useState(false);
  const [summary, setSummary] = useState<GameSessionSummary | null>(null);
  const sessionStartRef = useRef(0);
  const pausedAtRef = useRef<number | null>(null);
  const pausedTotalMsRef = useRef(0);
  const completingRef = useRef(false);
  const attemptSeqRef = useRef(0);
  const pausedRef = useRef(false);
  const sessionRef = useRef<ActiveSession | null>(null);
  const summaryRef = useRef<GameSessionSummary | null>(null);

  useEffect(() => { pausedRef.current = paused; }, [paused]);
  useEffect(() => { sessionRef.current = session; }, [session]);
  useEffect(() => { summaryRef.current = summary; }, [summary]);

  const sendServerState = useCallback((sid: string, action: 'pause' | 'resume' | 'abandon') => {
    api(`/games/sessions/${sid}/state`, {
      method: 'POST',
      body: { action },
    }).catch(() => {});
  }, []);

  const enterPause = useCallback(() => {
    if (pausedRef.current || !sessionRef.current || summaryRef.current) return;
    pausedRef.current = true;
    pausedAtRef.current = Date.now();
    setPaused(true);
    sendServerState(sessionRef.current.id, 'pause');
  }, [sendServerState]);

  const exitPause = useCallback(() => {
    if (!pausedRef.current) return;
    pausedRef.current = false;
    if (pausedAtRef.current !== null) {
      pausedTotalMsRef.current += Math.max(0, Date.now() - pausedAtRef.current);
      pausedAtRef.current = null;
    }
    setPaused(false);
    if (sessionRef.current && !summaryRef.current) {
      sendServerState(sessionRef.current.id, 'resume');
    }
  }, [sendServerState]);

  const startNewSession = useCallback(async (diff: Difficulty = initialDiff, useRelaxed: boolean = relaxed) => {
    if (!isKnownGame) return;
    setLoading(true);
    setErrorMsg(null);
    setCompletionError(false);
    setSessionExpired(false);
    setSummary(null);
    setPaused(false);
    pausedRef.current = false;
    pausedAtRef.current = null;
    pausedTotalMsRef.current = 0;
    attemptSeqRef.current = 0;
    setScore(0);
    setStreak(0);
    setResolved(0);
    completingRef.current = false;
    try {
      const endpoint = collectionId
        ? `/library/collections/${encodeURIComponent(collectionId)}/game`
        : '/games/sessions';
      const s = await api<ActiveSession>(endpoint, {
        method: 'POST',
        body: { game_id: gameId, difficulty: diff, relaxed: useRelaxed },
      });
      setRelaxed(useRelaxed);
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
  }, [gameId, initialDiff, relaxed, collectionId, isKnownGame]);

  useEffect(() => {
    if (!isKnownGame) return;
    let active = true;
    (async () => {
      try {
        const endpoint = collectionId
          ? `/library/collections/${encodeURIComponent(collectionId)}/game`
          : '/games/sessions';
        const s = await api<ActiveSession>(endpoint, {
          method: 'POST',
          body: { game_id: gameId, difficulty: initialDiff, relaxed },
        });
        if (!active) return;
        setSession(s);
        sessionStartRef.current = Date.now();
        pausedAtRef.current = null;
        pausedTotalMsRef.current = 0;
        attemptSeqRef.current = 0;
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

  // Auto-pause (and sync paused state server-side) when the app moves to background
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      if (state !== 'active' && sessionRef.current && !summaryRef.current) {
        enterPause();
      }
    });
    return () => sub.remove();
  }, [enterPause]);

  const handleAttempt = async (itemId: string, answer: any, responseMs: number): Promise<AttemptResult> => {
    if (!session) throw new Error('No active session');
    // Include monotonic attempt sequence so retrying the same wrong pair in Match/Memory Cards
    // never collides with an earlier idempotency key.
    attemptSeqRef.current += 1;
    const idemKey = `${session.id}:${itemId}:${String(answer)}:${attemptSeqRef.current}`;
    try {
      const res = await api<AttemptResult>(`/games/sessions/${session.id}/attempt`, {
        method: 'POST',
        body: { item_id: itemId, answer, response_ms: responseMs, idempotency_key: idemKey },
      });
      setScore(res.score);
      setStreak(res.current_streak);
      setResolved(res.completed_item_ids.length);
      return res;
    } catch (err) {
      if (isSessionExpiredError(err)) {
        setSessionExpired(true);
        setErrorMsg('This session expired. Start a fresh session to keep playing.');
      }
      throw err;
    }
  };

  const handleHint = async (itemId: string): Promise<string> => {
    if (!session) return '';
    try {
      const res = await api<{ hint: string; score: number }>(`/games/sessions/${session.id}/hint`, {
        method: 'POST',
        body: { item_id: itemId },
      });
      setScore(res.score);
      return res.hint;
    } catch (err) {
      if (isSessionExpiredError(err)) {
        setSessionExpired(true);
        setErrorMsg('This session expired. Start a fresh session to keep playing.');
      }
      return '';
    }
  };

  const handleComplete = async () => {
    if (!session || completingRef.current) return;
    completingRef.current = true;
    setCompletionError(false);
    setErrorMsg(null);
    try {
      const livePaused = pausedAtRef.current !== null ? Math.max(0, Date.now() - pausedAtRef.current) : 0;
      const durationMs = Math.max(0, Date.now() - sessionStartRef.current - pausedTotalMsRef.current - livePaused);
      const sum = await api<GameSessionSummary>(`/games/sessions/${session.id}/complete`, {
        method: 'POST',
        body: { duration_ms: durationMs },
      });
      setSummary(sum);
      qc.invalidateQueries({ queryKey: ['games', 'hub'] });
    } catch (err) {
      completingRef.current = false;
      if (isSessionExpiredError(err)) {
        setSessionExpired(true);
        setErrorMsg('This session expired before it could be saved.');
      } else {
        setCompletionError(true);
        setErrorMsg('Could not save completion summary. Please try again.');
      }
    }
  };

  const togglePause = () => {
    if (paused) exitPause();
    else enterPause();
  };

  const performExit = () => {
    if (session && !summary) {
      sendServerState(session.id, 'abandon');
    }
    if (router.canGoBack()) router.back();
    else router.replace('/games' as Href);
  };

  const confirmExitToHub = () => {
    if (session && !summary && !sessionExpired) {
      Alert.alert(
        'Leave this session?',
        'Your current progress will be marked abandoned and won’t count as completed.',
        [
          { text: 'Keep playing', style: 'cancel' },
          { text: 'Leave game', style: 'destructive', onPress: performExit },
        ],
      );
      return;
    }
    performExit();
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

  if (!isKnownGame || (errorMsg && !session)) {
    return (
      <View style={[styles.center, { paddingHorizontal: 24, paddingTop: insets.top }]} testID="game-error">
        <InlineNotice
          message={errorMsg ?? 'Could not start this game session.'}
          action={isKnownGame ? { label: 'Retry', onPress: () => startNewSession() } : undefined}
        />
        <Button label="Back to Games Hub" variant="ghost" onPress={performExit} style={{ marginTop: 16 }} />
      </View>
    );
  }

  if (summary) {
    return (
      <ScrollView
        style={styles.container}
        contentContainerStyle={{ paddingTop: insets.top + 12, paddingBottom: insets.bottom + 24, paddingHorizontal: 16 }}
        showsVerticalScrollIndicator={false}
      >
        <GameCompletionView
          summary={summary}
          onReplay={() => startNewSession(summary.difficulty, relaxed)}
          onBackToHub={() => router.replace('/games' as Href)}
          onAskRaman={(wordId) => router.push((wordId ? `/raman?word_id=${encodeURIComponent(wordId)}&mode=revision` : '/raman') as Href)}
        />
      </ScrollView>
    );
  }

  const p = session?.payload ?? {};
  const supportsRelaxed = gameId === 'speed_blitz' || gameId === 'rapid_fire';

  return (
    <View style={[styles.container, { paddingTop: insets.top + 6 }]} testID="game-play-screen">
      <GameHUD
        title={title}
        score={score}
        progressCurrent={resolved}
        progressTotal={session?.total_items ?? 0}
        streak={streak}
        paused={paused}
        onBack={enterPause}
        onTogglePause={togglePause}
        extraRight={
          supportsRelaxed ? (
            <Pressable
              onPress={() => {
                const next = !relaxed;
                startNewSession(session?.difficulty ?? initialDiff, next);
              }}
              style={styles.relaxedBtn}
              testID="blitz-relaxed-toggle"
              accessibilityRole="button"
              accessibilityLabel={`Switch to ${relaxed ? 'timed' : 'relaxed untimed'} mode`}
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
        {errorMsg ? (
          <InlineNotice
            message={errorMsg}
            action={
              sessionExpired
                ? { label: 'Start fresh', onPress: () => startNewSession(session?.difficulty ?? initialDiff, relaxed) }
                : completionError
                  ? { label: 'Retry', onPress: handleComplete }
                  : undefined
            }
          />
        ) : null}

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
            onHint={handleHint}
            onAllSolved={handleComplete}
          />
        ) : gameId === 'daily_treasure_hunt' ? (
          <DailyTreasureHuntGame
            treasures={p.treasures ?? []}
            dailyKeyUtc={p.daily_key_utc}
            resetAtUtc={p.reset_at_utc}
            paused={paused}
            onAttempt={handleAttempt}
            onHint={handleHint}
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

      <GamePauseModal visible={paused} onResume={exitPause} onQuit={confirmExitToHub} />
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
