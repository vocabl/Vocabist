import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { View, TextInput, Platform, Keyboard, Pressable, ActivityIndicator } from 'react-native';
import { KeyboardStickyView } from 'react-native-keyboard-controller';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQueryClient } from '@tanstack/react-query';
import * as Haptics from 'expo-haptics';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { EmptyState } from '@/src/components/EmptyState';
import { Skeleton } from '@/src/components/Skeleton';
import { UseItPanel } from '@/src/components/UseItPanel';
import { AnswerFeedback } from '@/src/components/practice/AnswerFeedback';
import { ChoiceList } from '@/src/components/practice/ChoiceList';
import { LessonCard } from '@/src/components/practice/LessonCard';
import { ListenPrompt } from '@/src/components/practice/ListenPrompt';
import { SessionHeader } from '@/src/components/practice/SessionHeader';
import { SessionSummary, type NextAction } from '@/src/components/practice/SessionSummary';
import { api, ApiError } from '@/src/api/client';
import { answerLeak } from '@/src/utils/answerLeak';
import { useToast } from '@/src/components/Toast';
import { useAuth } from '@/src/auth/AuthContext';
import { tabHref } from '@/src/navigation';
import { clearResume, loadResume, saveResume } from '@/src/utils/resume';
import { afterSession, clientClock, clockBody, clockQuery, planPath, type DailyPlan } from '@/src/utils/dailyPlan';
import { homeSummaryKey, type GoalSummary } from '@/src/utils/dailyGoal';
import {
  answerFailure, newRequestId, nextIndexAfter, resultsFrom, resumeIndex, type ServerSession,
} from '@/src/utils/serverSession';
import {
  MODE_LABEL, isScored, sourceMeta,
  type AnswerResult, type Question, type ServerSummary, type SessionResult, type StartResponse,
} from '@/src/utils/practiceSession';
import { KeyboardAwareScrollView, ScrollView } from '@/src/components/Scrollable';
import { Icon } from '@/src/components/Icon';
import { RevealBlock } from '@/src/components/Motion';
import { IntroIllustration } from '@/src/components/learning/IntroIllustration';
import { highlightWord } from '@/src/utils/highlight';
import { playAllWords, playWordPronunciation, prepareWords, stopAudio } from '@/src/utils/audio';
import {
  introCoverage, introPreview, playingLabel, prepLine, sessionMinutes, type PrepState,
} from '@/src/utils/audioPrep';

type Phase = 'loading' | 'error' | 'intro' | 'teach' | 'question' | 'feedback' | 'finishing' | 'done';
type Feedback = { correct: boolean; correctAnswer: string; justMastered?: boolean; chosen: string | null };

function errorText(e: unknown, action: string): string {
  if (e instanceof ApiError) {
    if (e.network) return `You're offline. Check your connection and try again.`;
    if (e.status === 401) return 'Your sign-in has expired. Please sign in again.';
  }
  return `Couldn't ${action}. Please try again.`;
}

function localSummary(results: SessionResult[], questions: Question[]): ServerSummary {
  const by: Record<string, { correct: number; wrong: number; status?: string }> = {};
  const order: string[] = [];
  for (const r of results) {
    if (!by[r.word_id]) { by[r.word_id] = { correct: 0, wrong: 0 }; order.push(r.word_id); }
    by[r.word_id][r.correct ? 'correct' : 'wrong'] += 1;
    by[r.word_id].status = r.status;
  }
  const head = (id: string) => questions.find((q) => q.word_id === id);
  const words = order.map((id) => ({
    word_id: id, headword: head(id)?.headword ?? id, simple_definition: head(id)?.card.simple_definition,
    correct: by[id].correct, wrong: by[id].wrong, improved: false, needs_review: by[id].wrong > 0, status_after: by[id].status,
  }));
  const answered = results.length;
  const correct = results.filter((r) => r.correct).length;
  return {
    answered, correct, accuracy: answered ? Math.round((100 * correct) / answered) : null, words_practised: order.length,
    words, needs_review: words.filter((w) => w.needs_review).map((w) => w.word_id), improved: [], newly_mastered: [],
  };
}

export default function Session() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const { user } = useAuth();
  const toast = useToast();
  const params = useLocalSearchParams<{ source?: string; ref?: string; mode?: string; resume?: string; session?: string }>();
  const source = String(params.source ?? 'mission');
  const ref = params.ref ? String(params.ref) : undefined;
  const meta = sourceMeta(source, ref);

  const [phase, setPhase] = useState<Phase>('loading');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState('');
  const [questions, setQuestions] = useState<Question[]>([]);
  const [index, setIndex] = useState(0);
  const [results, setResults] = useState<SessionResult[]>([]);
  const [resumed, setResumed] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [typed, setTyped] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [summary, setSummary] = useState<{ data: ServerSummary; localOnly: boolean } | null>(null);
  // Plan sessions: today's plan after this session, and whether the day counted toward the streak.
  const [planAfter, setPlanAfter] = useState<DailyPlan | null>(null);
  // Today's totals after the session: the same response and calculation as Home (shared cache key).
  const [todayAfter, setTodayAfter] = useState<GoalSummary | null>(null);
  const [dayCounted, setDayCounted] = useState<boolean | null>(null);
  // The server left unseen words out because today's new-word limit is used.
  const [newLimitReached, setNewLimitReached] = useState(false);
  // Scored questions passed in this run without a recorded answer (shown in the summary).
  const [notCounted, setNotCounted] = useState(0);
  const shownAt = useRef(0);
  const startedAt = useRef(0);
  const finishingRef = useRef(false);
  // Stored on the server (migration 015): it decides the next item, and the session can be
  // continued on any device. One request id per screen, so a retried start returns the same session.
  const [storedSession, setStoredSession] = useState(false);
  const [requestId] = useState(() => newRequestId());
  const serverAfterAnswer = useRef<ServerSession | null>(null);

  const scoredTotal = useMemo(() => questions.filter(isScored).length, [questions]);
  // Intro: audio prepared for the previewed (new) words, and "Listen to all words"
  const intro = useMemo(() => introPreview(questions), [questions]);
  const [prep, setPrep] = useState<Record<string, PrepState>>({});
  const [playingAll, setPlayingAll] = useState(false);
  const [nowPlaying, setNowPlaying] = useState<{ index: number; label: string | null } | null>(null);
  const stopPlayAll = useRef(false);
  const preparedFor = useRef<string | null>(null);
  const q = questions[index];

  // ---- load: continue the stored session, else this device's copy, else start ----
  const aliveRef = useRef(true);
  const loadAbortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    aliveRef.current = true;
    return () => {
      aliveRef.current = false;
      loadAbortRef.current?.abort();
    };
  }, []);

  /** Opens a session stored on the server. 'missing': the server does not have it
   *  (an older server or session); 'gone': it was discarded. Network errors throw. */
  const openServerSession = useCallback(async (id: string): Promise<'ok' | 'missing' | 'gone'> => {
    const signal = loadAbortRef.current?.signal;
    let s: ServerSession;
    try {
      s = (await api<{ session: ServerSession }>(`/practice/sessions/${encodeURIComponent(id)}/resume`, { method: 'POST', signal })).session;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return 'missing';
      throw e;
    }
    const stale = () => !aliveRef.current || Boolean(signal?.aborted);
    if (stale()) return 'gone';
    if (s.status === 'completed') {
      // Finished (perhaps on another device): show its stored result, never reopen it.
      await clearResume();
      if (stale()) return 'gone';
      const qs = s.questions ?? [];
      const stored = s.completion?.summary as ServerSummary | undefined;
      setQuestions(qs);
      setSummary({ data: stored ?? localSummary(resultsFrom(s), qs), localOnly: !stored });
      setPhase('done');
      return 'ok';
    }
    if (s.status !== 'active' || !s.questions?.length) return 'gone';
    setSessionId(s.session_id);
    setQuestions(s.questions);
    setResults(resultsFrom(s));
    setIndex(Math.min(resumeIndex(s), s.questions.length));
    setStoredSession(true);
    setResumed(true);
    startedAt.current = Date.now();
    setPhase('intro');
    return 'ok';
  }, []);

  const load = useCallback(async () => {
    loadAbortRef.current?.abort();
    const ctrl = new AbortController();
    loadAbortRef.current = ctrl;
    const { signal } = ctrl;
    finishingRef.current = false;                  // a new or reloaded session can be finished again
    const serverId = params.session ? String(params.session) : null;
    const saved = params.resume === '1' || serverId ? await loadResume(user?.user_id) : null;
    if (!aliveRef.current || signal.aborted) return;
    const local = saved?.session && saved.source === source && (saved.ref ?? undefined) === ref && saved.session.questions.length
      ? saved.session : null;
    const id = serverId ?? local?.sessionId ?? null;
    if (id) {
      try {
        const opened = await openServerSession(id);
        if (!aliveRef.current || signal.aborted) return;
        if (opened === 'ok') return;
        if (opened === 'gone') await clearResume();
      } catch (e) {
        if (!aliveRef.current || signal.aborted) return;
        // Offline: continue from this device's copy (answers are re-sent with their
        // original attempt ids, so nothing is counted twice). Without one, offer Retry.
        if (!local) {
          setLoadError(errorText(e, 'load this session'));
          setPhase('error');
          return;
        }
      }
    }
    if (!aliveRef.current || signal.aborted) return;
    if (local && (!id || id === local.sessionId)) {
      setSessionId(local.sessionId);
      setQuestions(local.questions);
      setResults(local.results ?? []);
      setIndex(Math.min(local.index, local.questions.length));
      setResumed(true);
      startedAt.current = Date.now();
      setPhase('intro');
      return;
    }
    try {
      const sp = new URLSearchParams({ source, audio: '1' });
      const clock = clientClock();
      if (clock.tz) sp.set('tz', clock.tz);
      sp.set('tz_offset', String(clock.tz_offset));
      if (ref) sp.set('ref', ref);
      if (params.mode) sp.set('mode', String(params.mode));
      sp.set('request_id', requestId);
      sp.set('include_answers', '0');
      const res = await api<StartResponse>(`/practice/start?${sp.toString()}`, { method: 'POST', signal });
      if (!aliveRef.current || signal.aborted) return;
      if (res.already_started && (await openServerSession(res.session_id)) === 'ok') return;
      if (!aliveRef.current || signal.aborted) return;
      setStoredSession(res.revision != null);
      setSessionId(res.session_id);
      setNewLimitReached(!!res.new_limit_reached);
      setQuestions(res.questions);
      setResults([]);
      setIndex(0);
      startedAt.current = Date.now();
      setPhase('intro');
    } catch (e) {
      if (!aliveRef.current || signal.aborted) return;
      setLoadError(errorText(e, 'start this session'));
      setPhase('error');
    }
  }, [params.resume, params.session, params.mode, source, ref, user?.user_id, requestId, openServerSession]);

  // Deferred so a development double-mount clears the first timer and only one session is started.
  useEffect(() => {
    const t = setTimeout(load, 0);
    return () => {
      clearTimeout(t);
      loadAbortRef.current?.abort();
    };
  }, [load]);
  const retryLoad = () => { setPhase('loading'); setLoadError(null); load(); };
  const cancelPending = () => {
    loadAbortRef.current?.abort();
    finishingRef.current = false;
    leave();
  };

  const persist = (nextIndex: number, nextResults: SessionResult[]) => {
    if (!user) return;
    saveResume({
      userId: user.user_id, source, ref, answered: nextResults.length, total: scoredTotal, updatedAt: Date.now(),
      session: { sessionId, questions, index: nextIndex, results: nextResults },
    });
  };

  const show = (i: number) => {
    const next = questions[i];
    setSelected(null);
    setTyped('');
    setFeedback(null);
    setSubmitError(null);
    shownAt.current = Date.now();
    setPhase(next?.teach ? 'teach' : 'question');
  };

  const begin = () => {
    stopPlayAll.current = true;          // the quiz starts: nothing keeps playing over it
    stopAudio();
    if (index >= questions.length) { finish(results); return; }
    show(index);
  };

  // Warm up audio once per session: the previewed words first (shown as they become ready), then
  // every other word in the session quietly, so listening questions do not wait for a download.
  const prepare = useCallback(async (retry = false) => {
    const ids = intro.preview.map((w) => w.word_id);
    const rest = [...new Set(questions.map((x) => x.word_id))].filter((id) => id && !ids.includes(id));
    if (retry) setPrep((p) => Object.fromEntries(Object.entries(p).filter(([, v]) => v !== 'failed')));
    await prepareWords(retry ? ids.filter((id) => prep[id] === 'failed') : ids,
      (id, st) => setPrep((p) => ({ ...p, [id]: st })));
    if (!retry) prepareWords(rest).catch(() => {});
  }, [intro.preview, questions, prep]);

  useEffect(() => {
    if (phase !== 'intro' || !questions.length || preparedFor.current === sessionId) return;
    preparedFor.current = sessionId;
    prepare(false);
  }, [phase, questions.length, sessionId, prepare]);

  useEffect(() => () => { stopPlayAll.current = true; stopAudio(); }, []);

  const listenAll = async () => {
    if (playingAll) { stopPlayAll.current = true; stopAudio(); setPlayingAll(false); setNowPlaying(null); return; }
    stopPlayAll.current = false;
    setPlayingAll(true);
    try {
      await playAllWords(intro.preview, (i, r) => setNowPlaying({ index: i, label: r ? playingLabel(r.source, r.played) : null }),
        () => stopPlayAll.current);
    } finally {
      setPlayingAll(false);
      setNowPlaying(null);
    }
  };

  const listenOne = async (wordId: string, headword: string) => {
    if (playingAll) return;
    const i = intro.preview.findIndex((w) => w.word_id === wordId);
    setNowPlaying({ index: i, label: null });
    const r = await playWordPronunciation(wordId, headword, undefined, null);
    setNowPlaying({ index: i, label: playingLabel(r.source, r.played ?? null) });
  };

  // ---- answer ---------------------------------------------------------------
  const answerText = q ? (q.input === 'text' ? typed.trim() : selected) : null;

  const submit = async () => {
    if (!q || !answerText || submitting) return;
    Keyboard.dismiss();
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await api<AnswerResult>('/practice/answer', {
        method: 'POST',
        body: {
          word_id: q.word_id, mode: q.mode, answer: answerText, session_id: sessionId,
          // Event handler (Submit), not render: measures time since the question was shown.
          // eslint-disable-next-line react-hooks/purity
          attempt_id: q.attempt_key, response_time_ms: Date.now() - shownAt.current, ...clockBody(),
        },
      });
      if (Platform.OS !== 'web') {
        Haptics.notificationAsync(res.correct ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Warning).catch(() => {});
      }
      // A failed attempt was never added, so a successful retry (or a server-side
      // duplicate) is recorded exactly once here.
      const nextResults = [
        ...results,
        { word_id: q.word_id, headword: q.headword, mode: q.mode, correct: res.correct, status: res.status },
      ];
      setResults(nextResults);
      setFeedback({ correct: res.correct, correctAnswer: res.correct_answer || q.answer || '', justMastered: res.just_mastered, chosen: answerText });
      setPhase('feedback');
      serverAfterAnswer.current = res.session ?? null;
      persist(nextIndexAfter(index, res.session), nextResults);
    } catch (e) {
      const kind = e instanceof ApiError ? answerFailure(e.status, e.message) : 'retry';
      if (kind === 'closed') {
        // Finished on another device: show the stored result (nothing is counted again).
        finish(results);
        return;
      }
      if (kind === 'reload') {
        // This device's copy is out of date: the server's session wins.
        setPhase('loading');
        if ((await openServerSession(sessionId).catch(() => 'missing')) !== 'ok') load();
        return;
      }
      if (kind === 'skip') {
        // The server will not record this question (today's new-word limit, or it can no
        // longer be checked). Retrying cannot help: skip it. Nothing was recorded.
        toast.show((e as ApiError).message, 'info');
        advance();
        return;
      }
      // Not saved: keep the answer on screen so the student can retry. Nothing is recorded.
      setSubmitError(errorText(e, 'save your answer'));
    } finally {
      setSubmitting(false);
    }
  };

  const advance = async () => {
    let server = serverAfterAnswer.current;
    serverAfterAnswer.current = null;
    // skipped (answer refused, audio unavailable, withdrawn): not in the results, and the summary says so
    if (!feedback && q && isScored(q)) setNotCounted((n) => n + 1);
    if (!feedback && storedSession && q) {
      // Passed without an answer (skipped, or an unscored step): tell the server. Safe to
      // repeat; if it fails, the session simply offers this item again when continued.
      server = await api<{ session: ServerSession }>(`/practice/sessions/${encodeURIComponent(sessionId)}/skip`, {
        method: 'POST', body: { position: index },
      }).then((r) => r.session).catch(() => null);
    }
    // The server decides what comes next; this device's index is only a fallback.
    const nextIndex = nextIndexAfter(index, server);
    if (nextIndex >= questions.length) { finish(results); return; }
    setIndex(nextIndex);
    persist(nextIndex, results);
    show(nextIndex);
  };

  // ---- finish ---------------------------------------------------------------
  const finish = async (finalResults: SessionResult[]) => {
    if (finishingRef.current) return;              // a double tap on the last Next finishes once
    finishingRef.current = true;
    setPhase('finishing');
    let data: ServerSummary | null = null;
    let offline = false;
    try {
      const res = await api<{ summary?: ServerSummary | null; day_counted?: boolean }>('/practice/complete', {
        method: 'POST',
        body: {
          session_id: sessionId, source, answered: finalResults.length,
          correct: finalResults.filter((r) => r.correct).length, duration_ms: Date.now() - startedAt.current,
          ...clockBody(),
        },
      });
      data = res.summary ?? null;
      if (!aliveRef.current) return;
      setDayCounted(typeof res.day_counted === 'boolean' ? res.day_counted : null);
      // Only now is the session finished on the server: forget this device's copy.
      await clearResume();
    } catch (e) {
      // Not finished on the server: keep this device's copy so it can be continued later.
      data = null;
      offline = e instanceof ApiError && e.network;
    }
    if (!aliveRef.current) return;
    // Optional reads, after the answers are recorded so today's numbers include this session.
    // They run together, and not at all when the server could not be reached (each would wait
    // for its own timeout before the summary appears).
    const [plan, today] = offline ? [null, null] : await Promise.all([
      source === 'plan' ? api<DailyPlan>(planPath()).catch(() => null) : Promise.resolve(null),
      api<GoalSummary>(`/home/summary?${clockQuery()}`).catch(() => null),
    ]);
    if (!aliveRef.current) return;
    if (source === 'plan') setPlanAfter(plan);
    setTodayAfter(today);
    for (const key of ['plan-today', 'home-summary', 'home-next', 'mission', 'progress', 'slipping', 'discover-overview', 'practice-overview', 'words', 'saved', 'exams', 'active-session']) {
      qc.invalidateQueries({ queryKey: [key] });
    }
    if (today) qc.setQueryData(homeSummaryKey(clientClock()), today);
    setSummary({ data: data ?? localSummary(finalResults, questions), localOnly: !data });
    setPhase('done');
  };

  const leave = () => (router.canGoBack() ? router.back() : router.replace(tabHref('practice')));

  // ---- render ---------------------------------------------------------------
  const pad = { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 16 };

  if (phase === 'loading' || phase === 'finishing') {
    return (
      <View style={[styles.container, pad]}>
        <View style={styles.inner} accessibilityLabel={phase === 'loading' ? 'Preparing your session' : 'Saving your session'}>
          <Skeleton width={160} height={20} />
          <Skeleton height={28} style={{ marginTop: 16 }} />
          <Skeleton height={56} rounded={12} style={{ marginTop: 24 }} />
          <Skeleton height={56} rounded={12} style={{ marginTop: 10 }} />
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 16 }}>
            {phase === 'loading' ? 'Preparing your session…' : 'Saving your session…'}
          </AppText>
          <Button
            label="Cancel"
            variant="secondary"
            onPress={cancelPending}
            style={{ marginTop: 20, alignSelf: 'flex-start' }}
            testID="session-loading-cancel"
            accessibilityLabel="Cancel and go back"
          />
        </View>
      </View>
    );
  }

  if (phase === 'error') {
    return (
      <View style={[styles.container, pad]}>
        <EmptyState
          testID="session-error"
          icon="wifi-off"
          title="Couldn't start the session"
          description={loadError ?? undefined}
          action={{ label: 'Try again', onPress: retryLoad, testID: 'session-retry' }}
          secondaryAction={{ label: 'Back', onPress: leave }}
        />
      </View>
    );
  }

  if (phase === 'done' && summary) {
    const missed = summary.data.needs_review ?? [];
    const actions: NextAction[] = [];
    const planState = source === 'plan' ? afterSession(planAfter) : null;
    if (planState?.action?.href) {
      const href = planState.action.href;
      actions.push({ label: planState.action.label, testID: 'completion-plan-next', onPress: () => router.replace(href as Href) });
    }
    if (missed.length) {
      actions.push({ label: `Practise ${missed.length} missed ${missed.length === 1 ? 'word' : 'words'}`, testID: 'completion-practise-missed',
        onPress: () => router.replace(`/session?source=list&ref=${missed.slice(0, 15).join(',')}` as Href) });
    }
    if (source !== 'review' && source !== 'smart' && source !== 'plan') {
      actions.push({ label: 'Smart Review', testID: 'completion-open-review', onPress: () => router.replace('/session?source=smart' as Href) });
    }
    actions.push({ label: 'Back to Practice', testID: 'completion-practice', onPress: () => router.replace(tabHref('practice')) });
    return (
      <KeyboardAwareScrollView style={styles.container} contentContainerStyle={[styles.inner, pad]}>
        <SessionSummary
          title={meta.title}
          summary={summary.data}
          localOnly={summary.localOnly}
          actions={actions}
          onDone={() => router.replace(tabHref('home'))}
          onOpenWord={(id) => router.push(`/word/${id}` as Href)}
          today={todayAfter}
          notCounted={notCounted}
          extra={planState && planAfter ? (
            <View style={styles.planBox} testID="completion-plan">
              <AppText variant="bodyStrong">{planState.title}</AppText>
              {planAfter.completed ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>
                  {planAfter.accuracy != null ? `${planAfter.accuracy}% correct across today's plan. ` : ''}
                  {planAfter.streak.current > 0 ? `${planAfter.streak.current}-day streak.` : ''}
                </AppText>
              ) : null}
              {dayCounted === false ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>
                  Practise {planAfter.streak.min_words} different words today to count it toward your streak.
                </AppText>
              ) : null}
            </View>
          ) : null}
        />
      </KeyboardAwareScrollView>
    );
  }

  if (phase === 'intro') {
    if (!questions.length) {
      return (
        <View style={[styles.container, pad]}>
          <EmptyState
            testID="session-empty"
            icon="check-circle-outline"
            title={newLimitReached ? "Today's new words are done" : meta.emptyTitle}
            description={newLimitReached
              ? "You've reached today's new-word limit. These words will be waiting for you tomorrow. You can still review words you know."
              : meta.emptyText}
            action={{ label: 'Back to Practice', onPress: () => router.replace(tabHref('practice')), testID: 'session-empty-back' }}
          />
        </View>
      );
    }
    const remaining = questions.slice(index).filter(isScored).length;
    const words = new Set(questions.map((x) => x.word_id)).size;
    const newCount = questions.filter((x) => x.teach && !x.reinforce).length;
    const { preview, reviewCount } = intro;
    const cover = introCoverage(preview);
    const minutes = sessionMinutes(resumed ? remaining : scoredTotal, resumed ? 0 : newCount);
    const failedPrep = preview.some((w) => prep[w.word_id] === 'failed');
    return (
      <View style={[styles.container, pad]}>
        <View style={[styles.inner, styles.introBar]}>
          <Pressable onPress={leave} hitSlop={8} accessibilityRole="button" accessibilityLabel="Close" style={styles.introClose}>
            <AppText variant="label" color={colors.muted}>Close</AppText>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={[styles.inner, { paddingBottom: 24 }]} showsVerticalScrollIndicator={false}
          testID="session-intro">
          <View style={styles.introArt}><IntroIllustration height={104} /></View>
          <AppText variant="overline" color={colors.brand}>{resumed ? 'Continue where you left off' : 'Practice session'}</AppText>
          <AppText variant="display" accessibilityRole="header" style={{ marginTop: 6 }}>{meta.title}</AppText>
          <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 8, lineHeight: 22 }}>{meta.objective}</AppText>
          <View style={styles.introStats}>
            <IntroStat value={resumed ? remaining : scoredTotal} label={resumed ? 'questions left' : 'questions'} />
            <IntroStat value={words} label={words === 1 ? 'word' : 'words'} />
            {newCount ? <IntroStat value={newCount} label="new" /> : null}
            <IntroStat value={`~${minutes}`} label={minutes === 1 ? 'minute' : 'minutes'} />
          </View>
          {resumed && results.length ? (
            <AppText variant="caption" color={colors.muted}>{results.length} answers already saved.</AppText>
          ) : null}

          {preview.length ? (
            <View style={styles.preview} testID="intro-preview">
              <View style={styles.previewHead}>
                <AppText variant="bodyStrong" style={{ flex: 1 }}>New words in this session</AppText>
                <Pressable onPress={listenAll} accessibilityRole="button" style={styles.listenAll} testID="intro-listen-all"
                  accessibilityLabel={playingAll ? 'Stop listening' : 'Listen to all words'}>
                  <Icon name={playingAll ? 'stop-circle-outline' : 'play-circle-outline'} size={22} color={colors.brand} />
                  <AppText variant="label" color={colors.brand}>{playingAll ? 'Stop' : 'Listen to all words'}</AppText>
                </Pressable>
              </View>
              <View style={styles.indicators} testID="intro-indicators">
                <Indicator icon="book-open-variant" label={`${cover.meanings} meanings`} />
                <Indicator icon="volume-high" label={`${cover.pronunciations} pronunciations`} />
                <Indicator icon="format-quote-open" label={`${cover.examples} examples`} />
              </View>
              <View style={styles.prepRow} accessibilityLiveRegion="polite">
                <AppText variant="caption" color={colors.muted} style={{ flex: 1 }} testID="intro-audio-state">
                  {prepLine(Object.fromEntries(preview.map((w) => [w.word_id, prep[w.word_id] ?? 'loading'])), preview.length)}
                </AppText>
                {failedPrep && !playingAll ? (
                  <Pressable onPress={() => prepare(true)} accessibilityRole="button" hitSlop={8} testID="intro-audio-retry">
                    <AppText variant="label" color={colors.brand}>Retry</AppText>
                  </Pressable>
                ) : null}
              </View>
              {preview.map((w, i) => {
                const st = prep[w.word_id];
                const active = nowPlaying?.index === i;
                return (
                  <View key={w.word_id} style={[styles.wordCard, active && { borderColor: colors.accent }]} testID={`intro-word-${w.word_id}`}>
                    <View style={styles.wordHead}>
                      <View style={{ flex: 1 }}>
                        <AppText variant="title">{w.headword}</AppText>
                        <AppText variant="caption" color={colors.muted}>
                          {[w.part_of_speech, w.cefr].filter(Boolean).join(' · ')}
                        </AppText>
                      </View>
                      <Pressable onPress={() => listenOne(w.word_id, w.headword)} disabled={playingAll} hitSlop={8}
                        accessibilityRole="button" accessibilityLabel={`Listen to ${w.headword}`} style={styles.wordPlay}
                        testID={`intro-play-${w.word_id}`}>
                        {st === 'loading' || st === undefined ? <ActivityIndicator size="small" color={colors.brand} />
                          : <Icon name="volume-high" size={22} color={st === 'failed' ? colors.muted : colors.brand} />}
                      </Pressable>
                    </View>
                    {w.phonetic ? <IconLine icon="volume-high" text={w.phonetic} /> : null}
                    {w.meaning ? <IconLine icon="book-open-variant" text={w.meaning} /> : null}
                    {w.example ? <IconLine icon="format-quote-open" text={w.example} italic /> : null}
                    {active && nowPlaying?.label ? (
                      <AppText variant="caption" color={colors.muted} testID="intro-playing-source">{nowPlaying.label}</AppText>
                    ) : null}
                  </View>
                );
              })}
            </View>
          ) : null}
          {reviewCount ? (
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 12 }} testID="intro-review-note">
              {preview.length
                ? `Also ${reviewCount} ${reviewCount === 1 ? 'word' : 'words'} to review. They are not shown here, so the questions still test you.`
                : `This session reviews ${reviewCount} ${reviewCount === 1 ? 'word' : 'words'} you have met before. They are not shown here, so the questions still test you.`}
            </AppText>
          ) : null}
        </ScrollView>
        <View style={[styles.inner, styles.introFooter]}>
          <Button label={resumed ? 'Continue' : 'Start'} icon="play" onPress={begin} testID="session-start" />
        </View>
      </View>
    );
  }

  if (!q) return null;
  const scored = isScored(q);
  const isText = q.input === 'text';
  // an item stored before the server's answer-leak rule: withdrawn, never shown (server check in answer_leak.py)
  const leaked = phase === 'question' && scored && !q.result ? answerLeak(q) : null;
  const canCheck = !!answerText && !submitting;
  const progressIndex = questions.slice(0, index).filter(isScored).length;

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <View style={styles.inner}>
        <SessionHeader
          title={meta.title}
          index={scored ? progressIndex : Math.max(0, scoredTotal - 1)}
          total={scoredTotal}
          modeLabel={phase === 'teach' ? (q.reinforce ? 'Quick recap' : 'New word') : MODE_LABEL[q.mode]}
          onClose={leave}
        />
      </View>
      <KeyboardAwareScrollView
        resetKey={`${index}:${phase}`}
        bottomOffset={120}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={[styles.inner, { paddingBottom: 168 }]}
        showsVerticalScrollIndicator={false}
      >
        {phase === 'teach' ? (
          <LessonCard card={q.card} reinforce={q.reinforce} />
        ) : !scored ? (
          <View testID="question-sentence">
            <AppText variant="title" accessibilityRole="header" style={styles.prompt}>{q.prompt}</AppText>
            <AppText variant="caption" color={colors.muted} style={{ marginBottom: 14 }}>
              Optional. Feedback helps you improve; it does not change your progress.
            </AppText>
            <UseItPanel wordId={q.word_id} headword={q.headword} />
          </View>
        ) : (
          leaked ? (
          <View testID="question-withdrawn" accessibilityLiveRegion="polite">
            <AppText variant="title" style={styles.prompt}>This question was removed</AppText>
            <AppText variant="body" color={colors.muted}>
              It showed its own answer, so it would not test you. Nothing is recorded; continue with the next one.
            </AppText>
          </View>
          ) : (
          <View testID={`question-${q.mode}`}>
            <QuestionPrompt q={q} />
            {q.audio ? (
              <ListenPrompt key={q.attempt_key} wordId={q.word_id} headword={q.headword} onUnavailable={advance}
                sentence={q.audio_kind === 'sentence' ? q.sentence : null} exampleIndex={q.example_index} />
            ) : null}
            {isText ? (
              <View>
                <TextInput
                  testID="spelling-input"
                  value={typed}
                  onChangeText={setTyped}
                  editable={phase === 'question' && !submitting}
                  autoCapitalize="none"
                  autoCorrect={false}
                  spellCheck={false}
                  autoComplete="off"
                  returnKeyType="done"
                  onSubmitEditing={submit}
                  placeholder="Type the word"
                  placeholderTextColor={colors.muted}
                  style={[styles.input, phase === 'feedback' && (feedback?.correct ? styles.inputRight : styles.inputWrong)]}
                  accessibilityLabel="Your answer"
                  maxFontSizeMultiplier={1.5}
                />
                {q.hint ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>Hint: {q.hint}</AppText> : null}
              </View>
            ) : (
              <ChoiceList
                options={q.options}
                selected={selected}
                onSelect={setSelected}
                disabled={submitting}
                reveal={phase === 'feedback' && feedback ? { correct: feedback.correctAnswer, chosenCorrect: feedback.correct } : null}
              />
            )}
            {phase === 'feedback' && feedback ? (
              <View style={{ marginTop: 20 }}>
                <AnswerFeedback question={q} correct={feedback.correct} chosen={feedback.chosen} correctAnswer={feedback.correctAnswer} justMastered={feedback.justMastered} />
              </View>
            ) : null}
            {submitError ? (
              <View style={styles.error} accessibilityLiveRegion="polite" testID="answer-error">
                <AppText variant="caption" color={colors.onErrorSoft}>{submitError} Your answer has not been saved yet.</AppText>
              </View>
            ) : null}
          </View>
          )
        )}
      </KeyboardAwareScrollView>

      <KeyboardStickyView offset={{ closed: 0, opened: insets.bottom }} style={styles.footerWrap}>
        <View style={[styles.footer, { paddingBottom: insets.bottom + 12 }]}>
          <View style={styles.footerInner}>
            {phase === 'teach' ? (
              <Button label="I've got it, test me" onPress={() => { shownAt.current = Date.now(); setPhase('question'); }} testID="teach-continue" />
            ) : !scored ? (
              <Button label={index + 1 >= questions.length ? 'Finish' : 'Continue'} onPress={advance} testID="sentence-continue" />
            ) : phase === 'feedback' ? (
              <Button label={index + 1 >= questions.length ? 'See results' : 'Continue'} onPress={advance} testID="next-button" />
            ) : leaked ? (
              <Button label={index + 1 >= questions.length ? 'Finish' : 'Next question'} onPress={advance} testID="withdrawn-continue" />
            ) : (
              <View style={{ gap: 6 }}>
                <Button
                  label={submitError ? 'Try again' : 'Check'}
                  onPress={submit}
                  disabled={!canCheck}
                  loading={submitting}
                  testID="check-button"
                  accessibilityLabel={submitError ? 'Try saving your answer again' : 'Check your answer'}
                />
                {submitError ? (
                  <Pressable onPress={advance} accessibilityRole="button" style={styles.skip} testID="skip-question">
                    <AppText variant="label" color={colors.muted}>Skip this question</AppText>
                  </Pressable>
                ) : null}
              </View>
            )}
          </View>
        </View>
      </KeyboardStickyView>
    </View>
  );
}

function QuestionPrompt({ q }: { q: Question }) {
  const styles = useStyles();
  const { colors, stage } = useTheme();
  const [first, ...rest] = q.prompt.split('\n');
  const sentence = rest.join('\n').trim();
  const canHighlightHeadword = q.mode !== 'spelling' && !first.includes('____');
  const canHighlightSentence = !!sentence && q.mode !== 'spelling' && !sentence.includes('____');
  return (
    <RevealBlock key={q.attempt_key} step={0} style={{ marginBottom: 20 }}>
      <AppText variant="title" accessibilityRole="header" style={styles.prompt}>
        {canHighlightHeadword
          ? highlightWord(first, q.headword).map((seg, i) =>
              seg.match ? (
                <AppText
                  key={i}
                  variant="title"
                  color={stage.highlightInk}
                  style={{ backgroundColor: stage.highlightBg }}
                >
                  {seg.text}
                </AppText>
              ) : (
                seg.text
              ),
            )
          : first}
      </AppText>
      {sentence ? (
        <View style={styles.sentence}>
          <View style={styles.sentenceBar} />
          <AppText size={18} style={{ flex: 1, lineHeight: 27 }}>
            {canHighlightSentence
              ? highlightWord(sentence, q.headword).map((seg, i) =>
                  seg.match ? (
                    <AppText
                      key={i}
                      size={18}
                      weight="semibold"
                      color={stage.highlightInk}
                      style={{ backgroundColor: stage.highlightBg }}
                    >
                      {seg.text}
                    </AppText>
                  ) : (
                    seg.text
                  ),
                )
              : sentence}
          </AppText>
        </View>
      ) : null}
      {q.mode === 'spelling' ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>Capital letters and spaces don't matter.</AppText> : null}
      {q.why ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }} testID="question-why">{q.why}</AppText> : null}
    </RevealBlock>
  );
}

function Indicator({ icon, label }: { icon: React.ComponentProps<typeof Icon>['name']; label: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
      <Icon name={icon} size={16} color={colors.accent} />
      <AppText variant="caption" color={colors.onSurfaceTertiary}>{label}</AppText>
    </View>
  );
}

function IconLine({ icon, text, italic }: { icon: React.ComponentProps<typeof Icon>['name']; text: string; italic?: boolean }) {
  const { colors } = useTheme();
  return (
    <View style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start', marginTop: 4 }}>
      <Icon name={icon} size={16} color={colors.accent} />
      <AppText variant="body" color={colors.onSurfaceTertiary} style={[{ flex: 1 }, italic ? { fontStyle: 'italic' } : null]}>{text}</AppText>
    </View>
  );
}

function IntroStat({ value, label }: { value: number | string; label: string }) {
  const { colors } = useTheme();
  return (
    <View style={{ minWidth: 72 }}>
      <AppText variant="title">{value}</AppText>
      <AppText variant="caption" color={colors.muted}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  planBox: {
    marginTop: t.spacing.lg, padding: t.spacing.md, borderRadius: t.radius.md,
    borderLeftWidth: 4, borderLeftColor: t.colors.accent,
    backgroundColor: t.colors.surfaceTertiary,
  },
  container: { flex: 1, backgroundColor: t.colors.surface },
  inner: { paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
  introBar: { alignItems: 'flex-end' },
  introClose: { alignSelf: 'flex-end', minHeight: t.layout.minTouch, justifyContent: 'center' },
  introArt: { alignItems: 'center', marginTop: t.spacing.sm, marginBottom: t.spacing.lg },
  introStats: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.xl, marginTop: t.spacing.lg, marginBottom: t.spacing.sm },
  introFooter: { paddingTop: t.spacing.md, borderTopWidth: 1, borderTopColor: t.colors.divider },
  preview: { marginTop: t.spacing.lg, gap: t.spacing.sm },
  previewHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  listenAll: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: t.layout.minTouch },
  indicators: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.lg },
  prepRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 28 },
  wordCard: {
    backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.lg,
    borderLeftWidth: 4, borderLeftColor: t.colors.brand,
    padding: t.spacing.lg, gap: 3,
  },
  wordHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  wordPlay: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  prompt: { lineHeight: 32 },
  sentence: {
    marginTop: 14, padding: t.spacing.lg, borderRadius: t.radius.lg,
    flexDirection: 'row', gap: t.spacing.md, backgroundColor: t.colors.surfaceTertiary,
  },
  sentenceBar: {
    width: 3.5, alignSelf: 'stretch', borderRadius: 2, backgroundColor: t.colors.accent,
  },
  input: {
    height: 58, borderWidth: 1.5, borderColor: t.colors.borderStrong, borderRadius: t.radius.lg, paddingHorizontal: t.spacing.lg,
    fontSize: 20, fontFamily: t.fontFamily.medium, color: t.colors.onSurface, backgroundColor: t.colors.surfaceSecondary,
  },
  inputRight: { borderColor: t.colors.success, borderWidth: 2, backgroundColor: t.colors.successSoft },
  inputWrong: { borderColor: t.colors.error, borderWidth: 2, backgroundColor: t.colors.errorSoft },
  error: { marginTop: 16, padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.errorSoft },
  footerWrap: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  footer: { backgroundColor: t.colors.surface, borderTopWidth: 1, borderTopColor: t.colors.divider, paddingTop: t.spacing.md },
  footerInner: { paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
  skip: { minHeight: 40, alignItems: 'center', justifyContent: 'center' },
}));
