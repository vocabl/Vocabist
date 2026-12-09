import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable, Linking } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import {
  AudioQuality, IOSOutputFormat, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder,
  type RecordingOptions,
} from 'expo-audio';
import { File } from 'expo-file-system';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { api, ApiError } from '@/src/api/client';
import { playExampleSentence, playWordPronunciation } from '@/src/utils/audio';
import { newRequestId } from '@/src/utils/serverSession';
import {
  audioDataUrl, canRecord, languageLabel, metricRows, resultSummary, speakingChoices, speakingError, wordIssues,
  type PickWord, type RecordState, type SpeakingResult, type SpeakingStatus,
} from '@/src/utils/speaking';

type Kind = 'word' | 'sentence' | 'reply';
type WordDetail = { word: { id: string; headword: string; example?: string | null; easy_example?: string | null } };

// 16 kHz mono. iOS records WAV PCM directly; Android records AAC, which the server converts.
const RECORDING: RecordingOptions = {
  extension: '.m4a', sampleRate: 16000, numberOfChannels: 1, bitRate: 64000,
  android: { extension: '.m4a', outputFormat: 'mpeg4', audioEncoder: 'aac', maxFileSize: 1_400_000 },
  ios: { extension: '.wav', outputFormat: IOSOutputFormat.LINEARPCM, audioQuality: AudioQuality.HIGH,
    linearPCMBitDepth: 16, linearPCMIsBigEndian: false, linearPCMIsFloat: false },
  web: { mimeType: 'audio/webm' },
};

function discard(uri: string | null) {
  if (!uri) return;
  try { new File(uri).delete(); } catch { /* already gone */ }
}

/**
 * Speaking studio. Listen, then say it. Pronunciation feedback appears only when the server
 * has a pronunciation-assessment provider; otherwise this is a listen-and-repeat practice and
 * the microphone is never used. Recording starts only when the learner taps Record, stops at
 * 30 seconds, and the file is deleted from the phone as soon as it has been sent.
 */
export default function SpeakingScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ word?: string; kind?: string; scenario?: string; task?: string; text?: string }>();
  const wordId = params.word ? String(params.word) : undefined;
  const replyText = params.text ? String(params.text) : '';
  const [kind, setKind] = useState<Kind>(params.kind === 'reply' ? 'reply' : params.kind === 'sentence' ? 'sentence' : 'word');
  const statusQ = useQuery({ queryKey: ['speaking-status'], queryFn: () => api<SpeakingStatus>('/speaking/status') });
  const wordQ = useQuery({ queryKey: ['word', wordId], enabled: !!wordId, queryFn: () => api<WordDetail>(`/words/${wordId}`) });
  // Opened from the Practice tab without a word: offer saved words, then other published words.
  const pickNeeded = !wordId && params.kind !== 'reply';
  const savedQ = useQuery({ queryKey: ['saved'], enabled: pickNeeded, queryFn: () => api<{ words: PickWord[] }>('/saved') });
  const othersQ = useQuery({ queryKey: ['speaking-words'], enabled: pickNeeded,
    queryFn: () => api<{ words: PickWord[] }>('/words?limit=12') });
  const choices = speakingChoices(savedQ.data?.words, othersQ.data?.words);
  const recorder = useAudioRecorder(RECORDING);
  const [state, setState] = useState<RecordState>('idle');
  const [result, setResult] = useState<SpeakingResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const requestId = useRef<string | null>(null);
  // kept only while an offline retry is possible; state (not a ref) because the retry button depends on it
  const [pendingAudio, setPendingAudio] = useState<string | null>(null);
  const elapsed = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const status = statusQ.data;
  const recordable = canRecord(status);
  const maxSeconds = status?.max_seconds ?? 30;

  const w = wordQ.data?.word;
  const sentence = (w?.easy_example || w?.example || '').trim();
  const target = kind === 'reply' ? replyText : kind === 'sentence' ? sentence : w?.headword ?? '';

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
    recorder.stop().then(() => discard(recorder.uri)).catch(() => {});
    setAudioModeAsync({ allowsRecording: false }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const listen = async () => {
    if (!w) return;
    if (kind === 'sentence' && sentence) await playExampleSentence(w.id, sentence);
    else await playWordPronunciation(w.id, w.headword, undefined, null);
  };

  const send = async (dataUrl: string) => {
    setState('checking');
    setError(null);
    requestId.current = requestId.current ?? newRequestId();
    try {
      const body = kind === 'reply'
        ? { kind, scenario_id: String(params.scenario), task: Number(params.task), text: replyText, audio: dataUrl, request_id: requestId.current }
        : { kind, word_id: wordId, audio: dataUrl, request_id: requestId.current };
      const r = await api<SpeakingResult>('/speaking/assess', { method: 'POST', body, timeoutMs: 45000 });
      setResult(r);
      setState('done');
      setPendingAudio(null);
      requestId.current = null;
    } catch (e) {
      const offline = e instanceof ApiError && e.network;
      if (!offline) { setPendingAudio(null); requestId.current = null; }   // keep only for an offline retry
      setError(speakingError(offline ? null : e instanceof ApiError ? e.status : 0, e instanceof Error ? e.message : undefined));
      setState('error');
    }
  };

  const start = async () => {
    setError(null);
    setResult(null);
    setState('asking');
    const perm = await requestRecordingPermissionsAsync().catch(() => null);
    if (!perm?.granted) { setState('denied'); return; }
    try {
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
    } catch {
      setError('The microphone could not start. Please try again.');
      setState('error');
      return;
    }
    elapsed.current = 0;
    setSeconds(0);
    setState('recording');
    timer.current = setInterval(() => {
      elapsed.current += 1;
      setSeconds(elapsed.current);
      if (elapsed.current >= maxSeconds) finish();     // the provider's limit (30 s)
    }, 1000);
  };

  const stopRecorder = async (): Promise<string | null> => {
    if (timer.current) { clearInterval(timer.current); timer.current = null; }
    try { await recorder.stop(); } catch { /* not recording */ }
    await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
    return recorder.uri;
  };

  const finish = async () => {
    const uri = await stopRecorder();
    if (!uri) { setState('error'); setError('Nothing was recorded. Please try again.'); return; }
    let dataUrl: string;
    try {
      const b64 = await new File(uri).base64();
      discard(uri);                                      // the recording leaves the phone only as this request
      dataUrl = audioDataUrl(b64, uri);
      setPendingAudio(dataUrl);
    } catch {
      discard(uri);
      setState('error');
      setError('The recording could not be read. Please try again.');
      return;
    }
    await send(dataUrl);
  };

  const cancel = async () => {
    discard(await stopRecorder());
    setState('idle');
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="speaking-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );

  if (statusQ.isLoading || (wordId && wordQ.isLoading)) return <Screen testID="speaking-screen">{back}<Skeleton height={180} /></Screen>;

  return (
    <Screen testID="speaking-screen">
      {back}
      <ScreenHeader title={status?.available ? 'Speaking practice' : 'Listen & Repeat'} subtitle={status?.available ? languageLabel(status) : 'Listen, then say it aloud.'} />

      {kind !== 'reply' && w ? (
        <View style={styles.chips}>
          <Chip label="The word" selected={kind === 'word'} onPress={() => { setKind('word'); setResult(null); }} testID="speak-kind-word" />
          {sentence ? <Chip label="A sentence" selected={kind === 'sentence'} onPress={() => { setKind('sentence'); setResult(null); }} testID="speak-kind-sentence" /> : null}
        </View>
      ) : null}

      {!target && pickNeeded ? (
        <View style={styles.section} testID="speaking-pick">
          <SectionHeader title="Choose a word" subtitle="Your saved words come first" />
          {savedQ.isLoading || othersQ.isLoading ? <Skeleton height={64} /> : choices.length ? (
            <View style={styles.pickWrap}>
              {choices.map((c) => (
                <Chip key={c.id} label={c.cefr ? `${c.headword} · ${c.cefr}` : c.headword}
                  onPress={() => { setResult(null); setKind('word'); router.setParams({ word: c.id }); }}
                  accessibilityLabel={`Practise saying ${c.headword}`} testID={`speaking-choice-${c.id}`} />
              ))}
            </View>
          ) : (
            <AppText variant="body" color={colors.muted} testID="speaking-pick-empty">
              {savedQ.isError || othersQ.isError ? 'Words could not be loaded. Check your connection and try again.'
                : 'No words yet. Open any word and choose “Practise saying it”.'}
            </AppText>
          )}
          <Pressable onPress={() => router.push('/expressions' as Href)} style={{ minHeight: 44, justifyContent: 'center' }}
            accessibilityRole="button" testID="speaking-pick-expressions">
            <AppText variant="label" color={colors.brand}>Practise phrasal verbs and expressions</AppText>
          </Pressable>
        </View>
      ) : !target ? (
        <AppText variant="body" color={colors.muted} style={{ marginTop: 16 }} testID="speaking-no-target">
          There is nothing to say yet. Go back and write your reply first.
        </AppText>
      ) : (
        <View style={styles.card} testID="speaking-target">
          <AppText variant="overline" color={colors.onSurfaceTertiary}>{kind === 'reply' ? 'Your reply' : 'Say this'}</AppText>
          <AppText variant={kind === 'word' ? 'display' : 'title'} style={{ marginTop: 4 }}>{target}</AppText>
          {kind !== 'reply' && w ? (
            <Pressable onPress={listen} accessibilityRole="button" style={styles.listen} testID="speaking-listen">
              <Icon name="volume-high" size={20} color={colors.brand} />
              <AppText variant="label" color={colors.brand}>Listen first</AppText>
            </Pressable>
          ) : null}
        </View>
      )}

      {target && recordable ? (
        <View style={styles.section}>
          {state === 'recording' ? (
            <View style={{ gap: 8 }} accessibilityLiveRegion="polite">
              <AppText variant="bodyStrong" testID="speaking-recording">{`Recording… ${seconds}s of ${maxSeconds}s`}</AppText>
              <ProgressBar value={seconds / maxSeconds} accessibilityLabel={`${seconds} seconds recorded`} />
              <View style={{ flexDirection: 'row', gap: 12 }}>
                <Button label="Stop and check" icon="stop" onPress={finish} style={{ flex: 1 }} testID="speaking-stop" />
                <Button label="Cancel" variant="secondary" onPress={cancel} testID="speaking-cancel" />
              </View>
            </View>
          ) : (
            <Button label={state === 'done' ? 'Record again' : 'Record'} icon="microphone" loading={state === 'checking' || state === 'asking'}
              onPress={start} testID="speaking-record" />
          )}
          {state === 'denied' ? (
            <View style={{ gap: 6, marginTop: 8 }} testID="speaking-denied">
              <AppText variant="body">Vocabist needs microphone access to check your pronunciation. You can still listen and repeat.</AppText>
              <Pressable onPress={() => Linking.openSettings()} accessibilityRole="button" style={{ minHeight: 40, justifyContent: 'center' }}>
                <AppText variant="label" color={colors.brand}>Open settings</AppText>
              </Pressable>
            </View>
          ) : null}
          {error ? (
            <View style={{ gap: 6, marginTop: 8 }}>
              <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite" testID="speaking-error">{error}</AppText>
              {pendingAudio ? (
                <Button label="Try sending again" variant="secondary" size="md" onPress={() => send(pendingAudio)} testID="speaking-retry" />
              ) : null}
            </View>
          ) : null}
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
            Recording starts only when you tap Record and stops after {maxSeconds} seconds. {status?.note}
          </AppText>
        </View>
      ) : target ? (
        <View style={styles.section} testID="speaking-unavailable">
          <AppText variant="body">Listen, say it aloud, then listen again and compare.</AppText>
          {kind !== 'reply' && w ? (
            <Button label="Listen" icon="volume-high" variant="secondary" onPress={listen} style={{ marginTop: 8 }} testID="speaking-listen-again" />
          ) : null}
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
            Automatic pronunciation feedback is not available yet, so nothing is recorded and no score is shown.
          </AppText>
        </View>
      ) : null}

      {result ? (
        <View style={styles.section} testID="speaking-result">
          <SectionHeader title="Feedback" subtitle={result.note} />
          <AppText variant="bodyStrong">{resultSummary(result)}</AppText>
          {metricRows(result.scores).map((m) => (
            <View key={m.key} style={{ gap: 4, marginTop: 8 }} testID={`metric-${m.key}`}>
              <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
                <AppText variant="body">{m.label}</AppText>
                <AppText variant="label">{`${m.value} / 100`}</AppText>
              </View>
              <ProgressBar value={m.value / 100} accessibilityLabel={`${m.label} ${m.value} out of 100`} />
              <AppText variant="caption" color={colors.muted}>{m.help}</AppText>
            </View>
          ))}
          {wordIssues(result.words).map((t) => <AppText key={t} variant="body" style={{ marginTop: 6 }}>{`• ${t}`}</AppText>)}
          {result.recognized_text ? (
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>{`We heard: “${result.recognized_text}”`}</AppText>
          ) : null}
        </View>
      ) : null}

      {kind === 'reply' ? (
        <Pressable onPress={() => router.back()} style={{ marginTop: 16, minHeight: 40 }} accessibilityRole="button">
          <AppText variant="label" color={colors.brand}>Back to the conversation</AppText>
        </Pressable>
      ) : w ? (
        <View style={{ marginTop: 16, flexDirection: 'row', gap: 16, flexWrap: 'wrap' }}>
          <Pressable onPress={() => router.push(`/word/${w.id}` as Href)} style={{ minHeight: 40, justifyContent: 'center' }} accessibilityRole="button">
            <AppText variant="label" color={colors.brand}>{`Open “${w.headword}”`}</AppText>
          </Pressable>
          {state === 'recording' || state === 'checking' ? null : (
            <Pressable onPress={() => { setResult(null); setError(null); setState('idle'); router.setParams({ word: '' }); }}
              style={{ minHeight: 40, justifyContent: 'center' }} accessibilityRole="button" testID="speaking-choose-another">
              <AppText variant="label" color={colors.brand}>Choose another word</AppText>
            </Pressable>
          )}
        </View>
      ) : null}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  chips: { flexDirection: 'row', gap: 8, marginTop: 8 },
  card: { marginTop: t.spacing.lg, padding: t.spacing.lg, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.border, gap: 4 },
  listen: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, marginTop: 8 },
  section: { marginTop: t.spacing.xl, gap: 4 },
  pickWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8 },
}));
