import React, { useEffect, useRef, useState } from 'react';
import { View, Pressable, Linking, AppState, Platform } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import {
  AudioQuality, IOSOutputFormat, getRecordingPermissionsAsync, requestRecordingPermissionsAsync, setAudioModeAsync,
  useAudioRecorder, type RecordingOptions,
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
import {
  getPreferredAccent, playAudioUrl, playContentText, playExampleSentence, playWordPronunciation, speakOnDevice, stopAudio,
  type PlaySource,
} from '@/src/utils/audio';
import { newRequestId } from '@/src/utils/serverSession';
import {
  audioDataUrl, canAssess, canRetrySend, clock, flaggedWords, languageLabel, metricRows, pickerPath, recordingStep,
  resultSummary, sentenceIndex, speakingChoices, speakingError,
  type PickWord, type RecordState, type SpeakingResult, type SpeakingStatus,
} from '@/src/utils/speaking';

type Kind = 'word' | 'sentence' | 'reply' | 'drill';
type WordDetail = { word: { id: string; headword: string; example?: string | null; easy_example?: string | null } };
type ProfileLevel = { profile?: { level?: string | null } };

// 16 kHz mono. iOS records WAV PCM directly; Android records AAC, which the server converts.
const RECORDING: RecordingOptions = {
  extension: '.m4a', sampleRate: 16000, numberOfChannels: 1, bitRate: 64000,
  android: { extension: '.m4a', outputFormat: 'mpeg4', audioEncoder: 'aac', maxFileSize: 1_400_000 },
  ios: { extension: '.wav', outputFormat: IOSOutputFormat.LINEARPCM, audioQuality: AudioQuality.HIGH,
    linearPCMBitDepth: 16, linearPCMIsBigEndian: false, linearPCMIsFloat: false },
  web: { mimeType: 'audio/webm' },
};
// Android's AAC needs converting on the server (ffmpeg); iOS sends WAV, which never does.
const COMPRESSED_RECORDING = Platform.OS === 'android';

function discard(uri: string | null) {
  if (!uri) return;
  try { new File(uri).delete(); } catch { /* already gone */ }
}

/**
 * Listen & Repeat / speaking studio. Listen (normal or slower), record yourself, play your
 * recording back and compare with the model. Recording is local: it starts only when the learner
 * taps Record, stops at Stop or at the time limit, and stays on this phone only until they
 * record again, delete it, choose another word or leave this screen. It is sent for
 * pronunciation feedback only when the learner taps Send, and Send exists only when the server
 * reports a configured assessment provider (canAssess); without one the screen says that
 * scoring is unavailable and never shows a score. A recording is sent at most once (one request
 * id; a retry reuses it). Leaving the app while recording discards that recording. Speaking
 * never changes progress or the daily goal.
 */
export default function SpeakingScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const params = useLocalSearchParams<{ word?: string; kind?: string; scenario?: string; task?: string; text?: string; drill?: string; part?: string }>();
  // a Listen and Repeat drill part: the text is shown here; the server compares with its own stored text
  const drillId = params.drill ? String(params.drill) : '';
  const drillPart = Number(params.part ?? 0) || 0;
  const wordId = params.word ? String(params.word) : undefined;
  const replyText = params.text ? String(params.text) : '';
  const [kind, setKind] = useState<Kind>(params.kind === 'drill' && drillId ? 'drill' : params.kind === 'reply' ? 'reply' : params.kind === 'sentence' ? 'sentence' : 'word');
  const statusQ = useQuery({ queryKey: ['speaking-status'], queryFn: () => api<SpeakingStatus>('/speaking/status') });
  const wordQ = useQuery({ queryKey: ['word', wordId], enabled: !!wordId, queryFn: () => api<WordDetail>(`/words/${wordId}`) });
  // Opened from the Practice tab without a word: offer saved words, then published words at
  // the learner's level (all levels when the level is not set or nothing is at that level).
  const pickNeeded = !wordId && params.kind !== 'reply' && params.kind !== 'drill';
  const profileQ = useQuery({ queryKey: ['profile'], enabled: pickNeeded, queryFn: () => api<ProfileLevel>('/profile') });
  const level = profileQ.data?.profile?.level ?? null;
  const savedQ = useQuery({ queryKey: ['saved'], enabled: pickNeeded, queryFn: () => api<{ words: PickWord[] }>('/saved') });
  const othersQ = useQuery({ queryKey: ['speaking-words', level], enabled: pickNeeded && !profileQ.isLoading,
    queryFn: async () => {
      const atLevel = await api<{ words: PickWord[] }>(pickerPath(level));
      if (atLevel.words?.length || pickerPath(level) === pickerPath(null)) return { ...atLevel, level: pickerPath(level) !== pickerPath(null) };
      return { ...(await api<{ words: PickWord[] }>(pickerPath(null))), level: false };
    } });
  const pickedLevel = othersQ.data?.level && level ? String(level).toUpperCase() : null;
  const choices = speakingChoices(savedQ.data?.words, othersQ.data?.words);
  const recorder = useAudioRecorder(RECORDING);
  const [state, setState] = useState<RecordState>('idle');
  const [result, setResult] = useState<SpeakingResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const requestId = useRef<string | null>(null);
  // kept only while a retry is possible; state (not a ref) because the retry button depends on it
  const [pendingAudio, setPendingAudio] = useState<string | null>(null);
  // the learner's own recording, on this phone only, for "Play my recording"
  const [myRecording, setMyRecording] = useState<string | null>(null);
  const myRecordingRef = useRef<string | null>(null);
  const elapsed = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  // one recording at a time: set synchronously so a double tap cannot start a second one
  const busy = useRef(false);
  const recording = useRef(false);
  const finishing = useRef(false);
  const finishRef = useRef<() => void>(() => {});
  const cancelRef = useRef<(why?: string) => void>(() => {});
  const deniedRef = useRef(false);
  const status = statusQ.data;
  const assessable = canAssess(status, COMPRESSED_RECORDING);
  // the current recording has been sent (or is being sent): never send it twice
  const [sent, setSent] = useState(false);
  const sentRef = useRef(false);
  const [recordedSeconds, setRecordedSeconds] = useState(0);
  const maxSeconds = status?.max_seconds ?? 30;

  const w = wordQ.data?.word;
  const sentence = (w?.easy_example || w?.example || '').trim();
  const target = kind === 'reply' || kind === 'drill' ? replyText : kind === 'sentence' ? sentence : w?.headword ?? '';
  const canListen = kind === 'drill' ? !!target : kind !== 'reply' && !!w;
  const busyNow = state === 'asking' || state === 'recording' || state === 'checking';
  const step = recordingStep(state, !!myRecording, assessable, sent);

  const keepRecording = (uri: string | null) => {
    if (myRecordingRef.current && myRecordingRef.current !== uri) discard(myRecordingRef.current);
    myRecordingRef.current = uri;
    setMyRecording(uri);
    sentRef.current = false;
    setSent(false);
  };

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
    stopAudio();
    recorder.stop().then(() => discard(recorder.uri)).catch(() => {});
    discard(myRecordingRef.current);
    setAudioModeAsync({ allowsRecording: false }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Leaving the app while recording discards that recording (nothing half-finished is sent).
  // Coming back after allowing the microphone in Settings makes Record usable again.
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active' && recording.current) cancelRef.current('Recording stopped because you left the app. Nothing was sent.');
      if (next === 'active' && deniedRef.current) {
        getRecordingPermissionsAsync().then((p) => {
          if (p.granted) { deniedRef.current = false; setState('idle'); }
        }).catch(() => {});
      }
    });
    return () => sub.remove();
  }, []);

  const listen = async (slow = false) => {
    setError(null);
    let src: PlaySource = 'none';
    if (kind === 'drill') {
      src = await playContentText(`/drills/${drillId}/audio?part=${drillPart}`, target, false, slow);
    } else if (!w) {
      return;
    } else if (kind === 'sentence' && sentence) {
      src = await playExampleSentence(w.id, sentence, sentenceIndex(w.example, w.easy_example), slow);
    } else {
      src = (await playWordPronunciation(w.id, w.headword, undefined, null, slow)).source;
    }
    if (mountedRef.current && src === 'none') {
      setError('Audio could not play on this phone right now.');
    }
  };

  const playMine = async () => {
    if (!myRecording) return;
    setError(null);
    stopAudio();
    try { await playAudioUrl(myRecording); } catch { if (mountedRef.current) setError('Your recording could not be played.'); }
  };

  const hearWord = async (word: string) => { await speakOnDevice(word, await getPreferredAccent(), true); };

  const send = async (dataUrl: string) => {
    sentRef.current = true;
    setSent(true);
    setState('checking');
    setError(null);
    requestId.current = requestId.current ?? newRequestId();
    try {
      const body = kind === 'reply'
        ? { kind, scenario_id: String(params.scenario), task: Number(params.task), text: replyText, audio: dataUrl, request_id: requestId.current }
        : kind === 'drill'
          ? { kind, drill_id: drillId, part: drillPart, audio: dataUrl, request_id: requestId.current }
          : { kind, word_id: wordId, audio: dataUrl, request_id: requestId.current };
      const r = await api<SpeakingResult>('/speaking/assess', { method: 'POST', body, timeoutMs: 45000 });
      setResult(r);
      setState('done');
      setPendingAudio(null);
      requestId.current = null;
    } catch (e) {
      const code = e instanceof ApiError && e.network ? null : e instanceof ApiError ? e.status : 0;
      // the same recording and request id can be sent again (never charged twice) only when it
      // did not reach the service or the service failed; otherwise it is dropped
      if (!canRetrySend(code)) { setPendingAudio(null); requestId.current = null; }
      else { sentRef.current = false; setSent(false); }      // not received: the same recording may be sent again
      setError(speakingError(code, e instanceof Error ? e.message : undefined));
      setState('error');
    } finally {
      busy.current = false;
    }
  };

  const start = async () => {
    if (busy.current) return;                           // already asking, recording or checking
    busy.current = true;
    stopAudio();
    keepRecording(null);                                // a new recording replaces the last one
    setPendingAudio(null);
    requestId.current = null;
    setError(null);
    setResult(null);
    setState('asking');
    const perm = await requestRecordingPermissionsAsync().catch(() => null);
    if (!mountedRef.current) { busy.current = false; return; }
    if (!perm?.granted) { deniedRef.current = true; busy.current = false; setState('denied'); return; }
    deniedRef.current = false;
    try {
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      if (!mountedRef.current) {
        await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
        busy.current = false;
        return;
      }
      await recorder.prepareToRecordAsync();
      if (!mountedRef.current) {
        await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
        busy.current = false;
        return;
      }
      recorder.record();
    } catch {
      await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
      busy.current = false;
      if (mountedRef.current) {
        setError('The microphone could not start. Please try again.');
        setState('error');
      }
      return;
    }
    recording.current = true;
    finishing.current = false;
    elapsed.current = 0;
    setSeconds(0);
    setState('recording');
    timer.current = setInterval(() => {
      elapsed.current += 1;
      setSeconds(elapsed.current);
      if (elapsed.current >= maxSeconds) finishRef.current();     // the provider's limit (30 s)
    }, 1000);
  };

  const stopRecorder = async (): Promise<string | null> => {
    recording.current = false;
    if (timer.current) { clearInterval(timer.current); timer.current = null; }
    try { await recorder.stop(); } catch { /* not recording */ }
    await setAudioModeAsync({ allowsRecording: false }).catch(() => {});
    return recorder.uri;
  };

  const finish = async () => {
    if (finishing.current || !recording.current) return;   // Stop tapped twice, or the 30 s limit at the same time
    finishing.current = true;
    const took = elapsed.current;
    const uri = await stopRecorder();
    busy.current = false;
    if (!uri) { setState('error'); setError('Nothing was recorded. Please try again.'); return; }
    keepRecording(uri);   // stays on this phone; it leaves it only if the learner taps Send. Deleted on the next recording, Delete or leaving
    setRecordedSeconds(took);
    setState('recorded');
  };

  /** Explicit, once per recording, and only with a configured provider. */
  const sendMine = async () => {
    const uri = myRecordingRef.current;
    if (busy.current || !uri || !assessable || sentRef.current) return;
    busy.current = true;
    let dataUrl = pendingAudio;
    if (!dataUrl) {
      try {
        dataUrl = audioDataUrl(await new File(uri).base64(), uri);
        setPendingAudio(dataUrl);
      } catch {
        busy.current = false;
        setState('error');
        setError('The recording could not be read. Please record again.');
        return;
      }
    }
    await send(dataUrl);
  };

  const deleteMine = () => {
    if (busyNow) return;
    stopAudio();
    keepRecording(null);
    setPendingAudio(null);
    requestId.current = null;
    setResult(null);
    setError(null);
    setState('idle');
  };

  const cancel = async (why?: string) => {
    if (!recording.current) return;
    discard(await stopRecorder());
    busy.current = false;
    setError(why ?? null);
    setState(why ? 'error' : 'idle');
  };

  useEffect(() => {
    finishRef.current = () => { finish(); };
    cancelRef.current = (why?: string) => { cancel(why); };
  });

  const resetForNewTarget = () => {
    keepRecording(null);
    setPendingAudio(null);
    requestId.current = null;
    setResult(null);
    setError(null);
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
          <Chip label="The word" selected={kind === 'word'}
            onPress={() => { if (kind !== 'word' && !busyNow) { resetForNewTarget(); setKind('word'); } }} testID="speak-kind-word" />
          {sentence ? (
            <Chip label="A sentence" selected={kind === 'sentence'}
              onPress={() => { if (kind !== 'sentence' && !busyNow) { resetForNewTarget(); setKind('sentence'); } }} testID="speak-kind-sentence" />
          ) : null}
        </View>
      ) : null}

      {!target && pickNeeded ? (
        <View style={styles.section} testID="speaking-pick">
          <SectionHeader title="Choose a word" subtitle={pickedLevel ? `Your saved words come first, then words at ${pickedLevel}` : 'Your saved words come first'} />
          {savedQ.isLoading || othersQ.isLoading ? <Skeleton height={64} /> : choices.length ? (
            <View style={styles.pickWrap}>
              {choices.map((c) => (
                <Chip key={c.id} label={c.cefr ? `${c.headword} · ${c.cefr}` : c.headword}
                  onPress={() => { resetForNewTarget(); setKind('word'); router.setParams({ word: c.id }); }}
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
          {canListen ? (
            <View style={styles.listenRow}>
              <Pressable onPress={() => listen()} disabled={state === 'recording'} accessibilityRole="button" style={styles.listen}
                testID="speaking-listen">
                <Icon name="volume-high" size={20} color={colors.brand} />
                <AppText variant="label" color={colors.brand}>Listen first</AppText>
              </Pressable>
              <Pressable onPress={() => listen(true)} disabled={state === 'recording'} accessibilityRole="button" style={styles.listen}
                accessibilityLabel="Listen slowly" testID="speaking-listen-slow">
                <AppText variant="label" color={colors.brand}>Slower</AppText>
              </Pressable>
            </View>
          ) : null}
        </View>
      )}

      {target ? (
        <View style={styles.section} testID="speaking-recorder">
          <SectionHeader title="Record yourself" subtitle={assessable ? 'Record, listen back, then send it for feedback if you like.'
            : 'Record, then play it back and compare with the model.'} />
          {state === 'recording' ? (
            <View style={{ gap: 8 }} accessibilityLiveRegion="polite">
              <View style={styles.recRow}>
                <View style={[styles.recDot, { backgroundColor: colors.error }]} />
                <AppText variant="bodyStrong" testID="speaking-recording">{`Recording  ${clock(seconds)} / ${clock(maxSeconds)}`}</AppText>
              </View>
              <ProgressBar value={seconds / maxSeconds} accessibilityLabel={`${seconds} seconds recorded`} />
              <View style={{ flexDirection: 'row', gap: 12 }}>
                <Button label="Stop" icon="stop" onPress={() => finish()} style={{ flex: 1 }} disabled={!step.canStop} testID="speaking-stop" />
                <Button label="Cancel" variant="secondary" onPress={() => cancel()} testID="speaking-cancel" />
              </View>
            </View>
          ) : (
            <Button label={myRecording ? 'Record again' : 'Record'} icon="microphone" loading={state === 'asking'}
              variant={myRecording ? 'secondary' : 'primary'} disabled={!step.canStart} onPress={() => start()} testID="speaking-record" />
          )}
          {myRecording && state !== 'recording' ? (
            <View style={styles.mine} testID="speaking-my-recording">
              <AppText variant="caption" color={colors.muted}>{`Your recording · ${clock(recordedSeconds)} · on this phone only`}</AppText>
              <View style={styles.listenRow}>
                <Pressable onPress={playMine} disabled={!step.canPlay} accessibilityRole="button" style={styles.listen} testID="speaking-play-mine">
                  <Icon name="play" size={20} color={colors.brand} />
                  <AppText variant="label" color={colors.brand}>Play my recording</AppText>
                </Pressable>
                {canListen ? (
                  <Pressable onPress={() => listen()} disabled={!step.canPlay} accessibilityRole="button" style={styles.listen} testID="speaking-compare">
                    <Icon name="volume-high" size={20} color={colors.brand} />
                    <AppText variant="label" color={colors.brand}>Compare with the model</AppText>
                  </Pressable>
                ) : null}
                <Pressable onPress={deleteMine} disabled={!step.canDelete} accessibilityRole="button" style={styles.listen} testID="speaking-delete">
                  <Icon name="delete-outline" size={20} color={colors.muted} />
                  <AppText variant="label" color={colors.muted}>Delete</AppText>
                </Pressable>
              </View>
              {assessable ? (
                <Button label={state === 'done' ? 'Feedback received' : 'Send for pronunciation feedback'} icon="send"
                  loading={state === 'checking'} disabled={!step.canSend} onPress={() => sendMine()} testID="speaking-send" />
              ) : null}
            </View>
          ) : null}
          {state === 'denied' ? (
            <View style={{ gap: 6, marginTop: 8 }} testID="speaking-denied">
              <AppText variant="body">Vocabist needs microphone access to record you. You can still listen and repeat aloud.</AppText>
              <View style={{ flexDirection: 'row', gap: 16, flexWrap: 'wrap' }}>
                <Pressable onPress={() => Linking.openSettings()} accessibilityRole="button" style={{ minHeight: 40, justifyContent: 'center' }}
                  testID="speaking-open-settings">
                  <AppText variant="label" color={colors.brand}>Open settings</AppText>
                </Pressable>
                <Pressable onPress={() => start()} accessibilityRole="button" style={{ minHeight: 40, justifyContent: 'center' }}
                  testID="speaking-permission-retry">
                  <AppText variant="label" color={colors.brand}>Try again</AppText>
                </Pressable>
              </View>
            </View>
          ) : null}
          {error ? (
            <View style={{ gap: 6, marginTop: 8 }}>
              <AppText variant="caption" color={colors.onErrorSoft} accessibilityLiveRegion="polite" testID="speaking-error">{error}</AppText>
              {pendingAudio && state === 'error' && step.canSend ? (
                <Button label="Try sending again" variant="secondary" size="md" onPress={() => sendMine()} testID="speaking-retry" />
              ) : null}
            </View>
          ) : null}
          {assessable ? null : (
            <View style={styles.notice} testID="speaking-unavailable">
              <AppText variant="body">Listen, say it aloud, then play your recording and compare. Try the slower version first if it is new to you.</AppText>
              {canListen ? (
                <View style={{ flexDirection: 'row', gap: 12, marginTop: 8 }}>
                  <Button label="Listen" icon="volume-high" variant="secondary" onPress={() => listen()} style={{ flex: 1 }}
                    disabled={state === 'recording'} testID="speaking-listen-again" />
                  <Button label="Slower" variant="secondary" onPress={() => listen(true)} disabled={state === 'recording'}
                    testID="speaking-listen-again-slow" />
                </View>
              ) : null}
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }} testID="speaking-no-scoring">
                Recording and playback work on this phone. Automatic pronunciation scoring is not available yet, so no score is shown and your recording is not sent anywhere.
              </AppText>
            </View>
          )}
          <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
            Recording starts only when you tap Record and stops after {maxSeconds} seconds. {assessable ? `${status?.note ?? ''} It is sent only when you tap Send.` : ''} The recording stays on
            this phone only until you record again, delete it or leave this screen. Speaking practice does not change your progress or daily goal.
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
          {flaggedWords(result.words).map((f, i) => (
            <View key={`${f.word}-${i}`} style={styles.flag} testID={`speaking-flag-${i}`}>
              <View style={{ flex: 1 }}>
                <AppText variant="body">{f.text}</AppText>
                {f.accuracy != null ? <AppText variant="caption" color={colors.muted}>{`Accuracy for this word: ${f.accuracy} / 100`}</AppText> : null}
              </View>
              <Pressable onPress={() => hearWord(f.word)} accessibilityRole="button" accessibilityLabel={`Hear ${f.word} slowly`}
                style={styles.hear} testID={`speaking-hear-${i}`}>
                <Icon name="volume-high" size={18} color={colors.brand} />
                <AppText variant="label" color={colors.brand}>Hear it</AppText>
              </Pressable>
            </View>
          ))}
          {result.recognized_text ? (
            <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>{`We heard: “${result.recognized_text}”`}</AppText>
          ) : null}
        </View>
      ) : null}

      {kind === 'reply' || kind === 'drill' ? (
        <Pressable onPress={() => router.back()} style={{ marginTop: 16, minHeight: 40 }} accessibilityRole="button">
          <AppText variant="label" color={colors.brand}>{kind === 'drill' ? 'Back to the drill' : 'Back to the conversation'}</AppText>
        </Pressable>
      ) : w ? (
        <View style={{ marginTop: 16, flexDirection: 'row', gap: 16, flexWrap: 'wrap' }}>
          <Pressable onPress={() => router.push(`/word/${w.id}` as Href)} style={{ minHeight: 40, justifyContent: 'center' }} accessibilityRole="button">
            <AppText variant="label" color={colors.brand}>{`Open “${w.headword}”`}</AppText>
          </Pressable>
          {state === 'recording' || state === 'checking' ? null : (
            <Pressable onPress={() => { resetForNewTarget(); router.setParams({ word: '' }); }}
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
  listenRow: { flexDirection: 'row', alignItems: 'center', gap: 20, flexWrap: 'wrap' },
  flag: { flexDirection: 'row', alignItems: 'center', gap: 12, marginTop: 8 },
  hear: { flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: 44, paddingHorizontal: 4 },
  section: { marginTop: t.spacing.xl, gap: 4 },
  pickWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8 },
  recRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  recDot: { width: 10, height: 10, borderRadius: 5 },
  mine: { marginTop: t.spacing.md, padding: t.spacing.md, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, gap: 4 },
  notice: { marginTop: t.spacing.md, gap: 4 },
}));
