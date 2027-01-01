import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { playContentText, stopAudio, type PlaySource } from '@/src/utils/audio';
import {
  LISTENING_RATES, allAnswered, audioSourceNote, listeningMeta, scoreLine,
  type ListeningDetail, type ListeningResult, type TranscriptTurn,
} from '@/src/utils/contentV2';

const TURN_GAP_MS = 400;

/**
 * One listening exercise. Listen (all turns in order, or one turn again), answer, then check.
 * The transcript is hidden until the learner reveals it or checks their answers; it is fetched
 * earlier only so the phone's own voice can read it when generated audio is not available.
 * Answers, explanations and evidence come from the server after checking. No XP.
 */
export default function ListeningExerciseScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <ListeningContent key={String(id ?? '')} id={String(id ?? '')} />;
}

function ListeningContent({ id }: { id: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['listening', id], queryFn: () => api<{ exercise: ListeningDetail }>(`/listening/${id}`), enabled: Boolean(id) });
  const x = q.data?.exercise;
  const [turns, setTurns] = useState<TranscriptTurn[] | null>(null);
  const [showTranscript, setShowTranscript] = useState(false);
  const [slow, setSlow] = useState(false);
  const [playing, setPlaying] = useState<number | null>(null);
  const [loadingTurns, setLoadingTurns] = useState(false);
  const [source, setSource] = useState<PlaySource | null>(null);
  const [picked, setPicked] = useState<Record<number, number>>({});
  const [result, setResult] = useState<ListeningResult | null>(null);
  const [checking, setChecking] = useState(false);
  const stop = useRef(false);
  const playSeqRef = useRef(0);
  const slowRef = useRef(slow);
  useEffect(() => { slowRef.current = slow; }, [slow]);

  useEffect(() => () => {
    playSeqRef.current += 1;
    stop.current = true;
    stopAudio();
  }, []);

  const answers = (x?.questions ?? []).map((_, i) => picked[i] ?? null);

  const loadTurns = async (): Promise<TranscriptTurn[] | null> => {
    if (turns) return turns;
    try {
      const r = await api<{ transcript: TranscriptTurn[] }>(`/listening/${id}/transcript`);
      setTurns(r.transcript);
      return r.transcript;
    } catch {
      toast.show('The audio could not load. Check your connection and try again.', 'error');
      return null;
    }
  };

  const play = async (from = 0, only = false) => {
    if (!x || playing !== null || loadingTurns) return;
    const seq = ++playSeqRef.current;
    stop.current = false;
    setLoadingTurns(true);
    const tr = await loadTurns();
    setLoadingTurns(false);
    if (seq !== playSeqRef.current || stop.current) return;
    if (!tr?.length) {
      toast.show('No audio transcript is available for this exercise.', 'error');
      return;
    }
    const end = only ? from + 1 : tr.length;
    for (let i = from; i < end && !stop.current && seq === playSeqRef.current; i += 1) {
      setPlaying(i);
      const s = await playContentText(`/listening/${id}/audio?turn=${i}`, tr[i].text, x.audio.available, slowRef.current, true);
      if (seq !== playSeqRef.current) return;
      setSource(s);
      if (s === 'none') { toast.show('Audio could not play on this phone. You can read the transcript instead.', 'error'); break; }
      if (!stop.current && seq === playSeqRef.current && i + 1 < end) await new Promise((ok) => setTimeout(ok, TURN_GAP_MS));
    }
    if (seq === playSeqRef.current) setPlaying(null);
  };

  const halt = () => {
    playSeqRef.current += 1;
    stop.current = true;
    stopAudio();
    setLoadingTurns(false);
    setPlaying(null);
  };

  const check = async () => {
    if (!x || checking || !allAnswered(answers, x.questions.length)) return;
    setChecking(true);
    try {
      const r = await api<ListeningResult>(`/listening/${id}/check`, { method: 'POST', body: { answers } });
      setResult(r);
      setTurns(r.transcript);
      setShowTranscript(true);
      qc.invalidateQueries({ queryKey: ['listening'] });
    } catch { toast.show('Could not check your answers. Please try again.', 'error'); }
    finally { setChecking(false); }
  };

  const back = (
    <Pressable onPress={() => { halt(); if (router.canGoBack()) router.back(); else router.replace('/listening' as Href); }} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="listening-detail-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  if (q.isLoading) return <Screen testID="listening-detail">{back}<Skeleton height={200} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="listening-detail">{back}
        <EmptyState icon="cloud-off-outline" title="Could not load this exercise"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="listening-detail-error" />
      </Screen>
    );
  }
  if (!x) {
    return (
      <Screen testID="listening-detail">{back}
        <EmptyState icon="alert-circle-outline" title="This listening exercise isn't available"
          action={{ label: 'All listening', onPress: () => router.replace('/listening' as Href) }} testID="listening-detail-error" />
      </Screen>
    );
  }

  return (
    <Screen testID="listening-detail">
      {back}
      <View style={styles.meta}>
        <CefrBadge level={x.level} small />
        <AppText variant="caption" color={colors.muted}>{x.genre_label ?? x.genre}</AppText>
      </View>
      <AppText variant="display" accessibilityRole="header" style={{ marginTop: 6 }}>{x.title}</AppText>
      {x.context ? <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 6 }}>{x.context}</AppText> : null}
      <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>{listeningMeta(x)}</AppText>
      {x.speakers.length ? (
        <AppText variant="caption" color={colors.muted} testID="listening-speakers">
          {`Speakers: ${x.speakers.map((s) => (s.role ? `${s.name} (${s.role})` : s.name)).join(', ')}`}
        </AppText>
      ) : null}

      <View style={styles.player} testID="listening-player">
        <View style={styles.row}>
          {playing !== null ? (
            <Button label="Stop" icon="stop" onPress={halt} style={{ flex: 1 }} testID="listening-stop" />
          ) : (
            <Button label={source ? 'Play again' : 'Play'} icon="play" onPress={() => play(0)} style={{ flex: 1 }} testID="listening-play" />
          )}
        </View>
        <View style={styles.row}>
          {LISTENING_RATES.map((r) => (
            <Chip key={r.label} label={r.label} selected={slow === r.slow} onPress={() => setSlow(r.slow)}
              testID={`listening-rate-${r.slow ? 'slow' : 'normal'}`} />
          ))}
        </View>
        {playing !== null ? (
          <AppText variant="caption" color={colors.muted} accessibilityLiveRegion="polite" testID="listening-progress">
            {`Part ${playing + 1} of ${x.turns}`}
          </AppText>
        ) : null}
        <AppText variant="caption" color={colors.muted} testID="listening-audio-note">
          {source === 'device' ? 'Playing with your phone’s own voice.' : audioSourceNote(x.audio)}
        </AppText>
      </View>

      <View style={styles.section} testID="listening-questions">
        <SectionHeader title="Questions" subtitle="Answer from what you heard." />
        {x.questions.map((qq, qi) => {
          const r = result?.results[qi];
          return (
            <View key={qi} style={{ gap: 6, marginTop: 8 }} testID={`listening-q-${qi}`}>
              {qq.type_label ? <AppText variant="overline" color={colors.onSurfaceTertiary}>{qq.type_label}</AppText> : null}
              <AppText variant="bodyStrong">{qq.prompt}</AppText>
              {qq.options.map((opt, oi) => {
                const sel = answers[qi] === oi;
                const right = r && r.answer === oi;
                const wrong = r && sel && !r.correct;
                return (
                  <Pressable key={oi} disabled={!!result} onPress={() => setPicked((p) => ({ ...p, [qi]: oi }))}
                    accessibilityRole="radio" accessibilityState={{ selected: sel, disabled: !!result }}
                    style={[styles.option, sel && { borderColor: colors.brand },
                      right && { borderColor: colors.success, backgroundColor: colors.successSoft },
                      wrong && { borderColor: colors.warning, backgroundColor: colors.warningSoft }]}
                    testID={`listening-q-${qi}-${oi}`}>
                    <AppText variant="body" style={{ flex: 1 }}>{opt}</AppText>
                    {right ? <Icon name="check" size={18} color={colors.success} /> : null}
                    {wrong ? <Icon name="close" size={18} color={colors.warning} /> : null}
                  </Pressable>
                );
              })}
              {r?.explanation ? <AppText variant="caption" color={colors.muted}>{r.explanation}</AppText> : null}
              {r?.evidence ? <AppText variant="caption" color={colors.muted} style={{ fontStyle: 'italic' }}>{`In the audio: “${r.evidence}”`}</AppText> : null}
            </View>
          );
        })}
        {result ? (
          <View style={{ gap: 8, marginTop: 12 }} accessibilityLiveRegion="polite">
            <AppText variant="bodyStrong" testID="listening-score">{scoreLine(result)}</AppText>
            <Button label="Try again" variant="secondary" size="md" testID="listening-retry"
              onPress={() => { setResult(null); setPicked({}); setShowTranscript(false); }} />
          </View>
        ) : (
          <Button label="Check answers" size="md" style={{ marginTop: 12 }} disabled={!allAnswered(answers, x.questions.length)}
            loading={checking} onPress={check} testID="listening-check" />
        )}
      </View>

      <View style={styles.section} testID="listening-transcript">
        <SectionHeader title="Transcript" subtitle={showTranscript ? undefined : 'Try answering before you read it.'} />
        {!showTranscript ? (
          <Button label="Show transcript" variant="secondary" size="md" testID="listening-show-transcript"
            onPress={async () => { if (await loadTurns()) setShowTranscript(true); }} />
        ) : (
          (turns ?? []).map((t, i) => (
            <View key={i} style={[styles.line, playing === i && { borderColor: colors.brand }]} testID={`listening-turn-${i}`}>
              <View style={styles.row}>
                <AppText variant="caption" weight="medium" color={colors.muted} style={{ flex: 1 }}>{t.speaker}</AppText>
                <Pressable onPress={() => play(i, true)} disabled={playing !== null} hitSlop={8} accessibilityRole="button"
                  accessibilityLabel={`Replay what ${t.speaker} says`} testID={`listening-replay-${i}`}>
                  <Icon name="replay" size={18} color={colors.brand} />
                </Pressable>
              </View>
              <AppText variant="body" style={{ lineHeight: 22 }}>{t.text}</AppText>
            </View>
          ))
        )}
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  meta: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  player: { marginTop: t.spacing.lg, padding: t.spacing.lg, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceTertiary, gap: 10 },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  section: { marginTop: t.spacing.xl, gap: 8 },
  line: { padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, gap: 2 },
  option: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 44, paddingHorizontal: t.spacing.md,
    borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border },
}));
