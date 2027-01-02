import React, { useRef, useState } from 'react';
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView as RNScrollView,
  TextInput,
  View,
} from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { useToast } from '@/src/components/Toast';
import { MarkdownMessage } from '@/src/components/raman/MarkdownMessage';
import { RamanMascot } from '@/src/components/raman/RamanMascot';
import { RamanQuickActions } from '@/src/components/raman/RamanQuickActions';
import { SyllabusNavigator } from '@/src/components/raman/SyllabusNavigator';
import { api } from '@/src/api/client';
import { tabHref } from '@/src/navigation';
import { ScrollView } from '@/src/components/Scrollable';

type RamanMode = { key: string; label: string; description: string; task: string };
type Exercise = {
  exercise_id: string;
  kind: string;
  word_id?: string;
  prompt: string;
  options: string[];
  answer_index: number;
  answer_indices?: number[];
  selection_hint?: string;
  explanation: string;
  source_type?: string;
  is_official_pyq?: boolean;
};
type ExerciseResult = {
  correct: boolean;
  kind?: string;
  selected_index: number;
  selected_indices?: number[];
  correct_index: number;
  correct_indices?: number[];
  correct_text: string;
  explanation: string;
  coaching_note: string;
};
type ChatMessage = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  provenance_label?: string;
  source?: string;
  exercise?: Exercise | null;
  follow_ups?: string[];
  feedback?: 'helpful' | 'not_helpful';
  streaming?: boolean;
};
type ConvSummary = {
  id: string;
  title: string;
  mode: string;
  word_id?: string | null;
  exam_slug?: string | null;
  message_count: number;
  updated_at: string;
};

const QUICK_STARTERS = [
  { label: 'Affect vs Effect', message: 'Compare affect vs effect with examples', mode: 'learning' },
  { label: 'Elicit vs Illicit', message: 'Explain the difference between elicit and illicit', mode: 'learning' },
  { label: 'Imply vs Infer', message: 'How do I stop confusing imply and infer?', mode: 'practice' },
  { label: 'SSC CGL Exam Prep', message: 'What verified English syllabus topics does SSC CGL test?', mode: 'exam_prep', exam_slug: 'ssc_cgl' },
];


export default function RamanScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const params = useLocalSearchParams<{
    word_id?: string;
    word?: string;
    mode?: string;
    exam_slug?: string;
    entry_id?: string;
    collection_id?: string;
  }>();

  const [mode, setMode] = useState<string>(params.mode || 'conversation');
  const [convId, setConvId] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [showSyllabus, setShowSyllabus] = useState(false);
  const [input, setInput] = useState(
    () => (params.word ? `Explain the word "${params.word}" with examples and common mistakes.` : ''),
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [exerciseState, setExerciseState] = useState<Record<string, ExerciseResult>>({});
  const [multiPicked, setMultiPicked] = useState<Record<string, number[]>>({});
  const [answeringId, setAnsweringId] = useState<string | null>(null);
  const tmpSeqRef = useRef(0);
  const inFlightRef = useRef(false);
  const scrollRef = useRef<any>(null);

  const modesQ = useQuery({
    queryKey: ['raman', 'modes'],
    queryFn: () => api<{ modes: RamanMode[] }>('/raman/modes'),
    staleTime: 10 * 60_000,
  });

  const convsQ = useQuery({
    queryKey: ['raman', 'conversations'],
    queryFn: () => api<{ total: number; conversations: ConvSummary[] }>('/raman/conversations'),
  });

  const scrollToEnd = () => {
    requestAnimationFrame(() => scrollRef.current?.scrollToEnd?.({ animated: true }));
  };

  const sendMessage = async (textOverride?: string, modeOverride?: string, examOverride?: string) => {
    const text = (textOverride ?? input).trim();
    if (!text || sending || inFlightRef.current) return;
    inFlightRef.current = true;
    const activeMode = modeOverride ?? mode;
    setErrorMsg(null);
    setSending(true);
    setInput('');
    tmpSeqRef.current += 1;
    const optimisticId = `tmp_${tmpSeqRef.current}`;
    const assistantFallbackId = `asst_${tmpSeqRef.current}`;
    setMessages((prev) => [...prev, { id: optimisticId, role: 'user', content: text }]);
    scrollToEnd();
    try {
      const res = await api<any>('/raman/chat', {
        method: 'POST',
        body: {
          conversation_id: convId,
          message: text,
          mode: activeMode,
          word_id: params.word_id || undefined,
          exam_slug: examOverride ?? (params.exam_slug || undefined),
          entry_id: params.entry_id || undefined,
          collection_id: params.collection_id || undefined,
        },
      });
      setConvId(res.conversation_id);
      const realUserId = res.user_message?.id || optimisticId;
      const realAsstId = res.assistant_message?.id || assistantFallbackId;
      setMessages((prev) => {
        const withoutTmp = prev.filter((m) => m.id !== optimisticId && m.id !== realUserId && m.id !== realAsstId);
        return [
          ...withoutTmp,
          { id: realUserId, role: 'user', content: text },
          {
            id: realAsstId,
            role: 'assistant',
            content: res.reply,
            provenance_label: res.provenance_label,
            source: res.source,
            exercise: res.exercise || null,
            follow_ups: res.follow_ups || [],
          },
        ];
      });
      scrollToEnd();
      qc.invalidateQueries({ queryKey: ['raman', 'conversations'] });
    } catch {
      setErrorMsg('Could not reach Raman. Please try again.');
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setInput(text);
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  };

  const openConversation = async (id: string) => {
    try {
      const res = await api<{ conversation: ConvSummary; messages: any[] }>(`/raman/conversations/${id}`);
      setConvId(res.conversation.id);
      setMode(res.conversation.mode);
      setExerciseState({});
      setMultiPicked({});
      setMessages(
        res.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          provenance_label: m.metadata?.provenance_label,
          source: m.metadata?.source,
          exercise: m.metadata?.exercise || null,
          follow_ups: Array.isArray(m.metadata?.follow_ups) ? m.metadata.follow_ups : [],
        })),
      );
      setShowHistory(false);
      scrollToEnd();
    } catch {
      toast.show('Could not load conversation', 'error');
    }
  };

  const deleteConversation = async (id: string) => {
    try {
      await api(`/raman/conversations/${id}`, { method: 'DELETE' });
      if (convId === id) {
        setConvId(null);
        setMessages([]);
      }
      qc.invalidateQueries({ queryKey: ['raman', 'conversations'] });
      toast.show('Conversation deleted', 'success');
    } catch {
      toast.show('Could not delete conversation', 'error');
    }
  };

  const answerExercise = async (exercise: Exercise, idx: number) => {
    if (answeringId === exercise.exercise_id) return;
    setAnsweringId(exercise.exercise_id);
    try {
      const res = await api<ExerciseResult>('/raman/exercise/answer', {
        method: 'POST',
        body: { exercise, selected_index: idx },
      });
      setExerciseState((prev) => ({ ...prev, [exercise.exercise_id]: res }));
    } catch {
      toast.show('Could not validate answer', 'error');
    } finally {
      setAnsweringId(null);
    }
  };

  const toggleMultiPick = (exerciseId: string, idx: number) => {
    setMultiPicked((prev) => {
      const cur = prev[exerciseId] ?? [];
      const next = cur.includes(idx) ? cur.filter((x) => x !== idx) : [...cur, idx].sort((a, b) => a - b);
      return { ...prev, [exerciseId]: next };
    });
  };

  const submitMultiExercise = async (exercise: Exercise) => {
    const picked = multiPicked[exercise.exercise_id] ?? [];
    if (!picked.length || answeringId === exercise.exercise_id) return;
    setAnsweringId(exercise.exercise_id);
    try {
      const res = await api<ExerciseResult>('/raman/exercise/answer', {
        method: 'POST',
        body: { exercise, selected_indices: picked },
      });
      setExerciseState((prev) => ({ ...prev, [exercise.exercise_id]: res }));
    } catch {
      toast.show('Could not validate answers', 'error');
    } finally {
      setAnsweringId(null);
    }
  };

  const sendFeedback = async (messageId: string, rating: 'helpful' | 'not_helpful') => {
    if (!convId) return;
    try {
      await api(`/raman/conversations/${convId}/feedback`, {
        method: 'POST',
        body: { message_id: messageId, rating },
      });
      setMessages((prev) => prev.map((m) => (m.id === messageId ? { ...m, feedback: rating } : m)));
      toast.show('Thanks for the feedback', 'success');
    } catch {
      toast.show('Could not save feedback', 'error');
    }
  };

  const startNew = () => {
    setConvId(null);
    setMessages([]);
    setExerciseState({});
    setMultiPicked({});
    setErrorMsg(null);
    setShowHistory(false);
    setShowSyllabus(false);
  };

  const modes = modesQ.data?.modes ?? [
    { key: 'learning', label: 'Learning', description: '', task: 'ai_coach' },
    { key: 'practice', label: 'Practice', description: '', task: 'ai_coach' },
    { key: 'conversation', label: 'Conversation', description: '', task: 'ai_coach' },
    { key: 'exam_prep', label: 'Exam Prep', description: '', task: 'ai_coach_advanced' },
    { key: 'sentence_coach', label: 'Sentence Coach', description: '', task: 'ai_coach_advanced' },
    { key: 'revision', label: 'Revision', description: '', task: 'ai_coach' },
    { key: 'challenge', label: 'Challenge', description: '', task: 'ai_coach_advanced' },
  ];

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      keyboardVerticalOffset={0}
      testID="raman-screen"
    >
      {/* Header */}
      <View style={[styles.header, { paddingTop: insets.top + 8 }]}>
        <Pressable
          onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/home'))}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Back"
          style={styles.iconBtn}
          testID="raman-back"
        >
          <Icon name="chevron-left" size={26} color={colors.onSurface} />
        </Pressable>
        <RamanMascot
          size={36}
          state={
            sending
              ? 'thinking'
              : Object.values(exerciseState).some((r) => !r.correct)
                ? 'incorrect'
                : Object.values(exerciseState).some((r) => r.correct)
                  ? 'correct'
                  : messages.length > 0
                    ? 'explaining'
                    : 'greeting'
          }
          onPress={startNew}
          accessibilityLabel="Raman mascot — tap to start a fresh chat"
          testID="raman-header-mascot"
        />
        <View style={{ flex: 1 }}>
          <AppText variant="title" accessibilityRole="header">Raman</AppText>
          <AppText size={11} color={colors.muted}>
            {params.word ? `Focused on “${params.word}”` : params.exam_slug ? `Exam prep · ${params.exam_slug}` : 'Grounded vocabulary tutor'}
          </AppText>
        </View>
        <Pressable
          onPress={() => { setShowSyllabus((s) => !s); setShowHistory(false); }}
          style={styles.iconBtn}
          accessibilityRole="button"
          accessibilityLabel="Syllabus navigation"
          accessibilityState={{ expanded: showSyllabus }}
          testID="raman-syllabus-toggle"
        >
          <Icon name="format-list-checks" size={22} color={showSyllabus ? colors.brand : colors.onSurface} />
        </Pressable>
        <Pressable onPress={() => { setShowHistory((s) => !s); setShowSyllabus(false); }} style={styles.iconBtn} accessibilityLabel="Conversation history" testID="raman-history-toggle">
          <Icon name="history" size={22} color={colors.onSurface} />
        </Pressable>
        <Pressable onPress={startNew} style={styles.iconBtn} accessibilityLabel="New conversation" testID="raman-new-chat">
          <Icon name="square-edit-outline" size={22} color={colors.brand} />
        </Pressable>
      </View>

      <View style={styles.modeStrip}>
        <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.modeContent}>
          {([
            ['Home', tabHref('home')],
            ['Practice', tabHref('practice')],
            ['Review', '/review'],
            ['Discover', tabHref('discover')],
            ['Exams', '/exam'],
            ['Progress', '/progress'],
            ['Saved', tabHref('saved')],
          ] as const).map(([label, href]) => (
            <Pressable key={label} onPress={() => router.push(href as never)} style={styles.modeChip}
              accessibilityRole="button" testID={`raman-go-${label.toLowerCase()}`}>
              <AppText size={12} weight="medium" color={colors.onSurfaceTertiary}>{label}</AppText>
            </Pressable>
          ))}
        </RNScrollView>
      </View>

      {/* Mode chips */}
      <View style={styles.modeStrip}>
        <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.modeContent}>
          {modes.map((m) => {
            const active = m.key === mode;
            return (
              <Pressable
                key={m.key}
                onPress={() => setMode(m.key)}
                style={[styles.modeChip, active && styles.modeChipActive]}
                testID={`raman-mode-${m.key}`}
              >
                <AppText size={12} weight="medium" color={active ? colors.onBrand : colors.onSurfaceTertiary}>
                  {m.label}
                </AppText>
              </Pressable>
            );
          })}
        </RNScrollView>
      </View>

      {/* History drawer */}
      {showHistory ? (
        <View style={styles.historyBox} testID="raman-history-list">
          <AppText weight="medium" size={14} style={{ marginBottom: 8 }}>Recent conversations</AppText>
          {convsQ.isLoading ? (
            <AppText size={12} color={colors.muted}>Loading conversations…</AppText>
          ) : convsQ.isError ? (
            <Pressable onPress={() => convsQ.refetch()} accessibilityRole="button" testID="raman-history-retry">
              <AppText size={12} color={colors.error}>Couldn&apos;t load history. Tap to retry.</AppText>
            </Pressable>
          ) : (convsQ.data?.conversations ?? []).length === 0 ? (
            <AppText size={12} color={colors.muted}>No saved conversations yet.</AppText>
          ) : (
            (convsQ.data?.conversations ?? []).map((c) => (
              <View key={c.id} style={styles.historyRow}>
                <Pressable style={{ flex: 1 }} onPress={() => openConversation(c.id)}>
                  <AppText size={13} weight="medium" numberOfLines={1}>{c.title}</AppText>
                  <AppText size={11} color={colors.muted}>{`${c.mode.replace(/_/g, ' ')} · ${c.message_count} msgs`}</AppText>
                </Pressable>
                <Pressable onPress={() => deleteConversation(c.id)} hitSlop={8} accessibilityLabel="Delete conversation">
                  <Icon name="trash-can-outline" size={18} color={colors.error} />
                </Pressable>
              </View>
            ))
          )}
        </View>
      ) : null}

      {/* Syllabus navigation panel — replaces the stream so the 54-exam catalogue stays scrollable */}
      {showSyllabus ? (
        <ScrollView
          resetOnFocus={false}
          style={{ flex: 1 }}
          contentContainerStyle={styles.chatContent}
          showsVerticalScrollIndicator={false}
          testID="raman-syllabus-panel"
        >
          <SyllabusNavigator
            onAsk={(message) => {
              setShowSyllabus(false);
              setMode('exam_prep');
              sendMessage(message, 'exam_prep');
            }}
          />
        </ScrollView>
      ) : null}

      {/* Conversation stream */}
      {showSyllabus ? null : (
      <ScrollView
        ref={scrollRef}
        resetOnFocus={false}
        style={{ flex: 1 }}
        contentContainerStyle={styles.chatContent}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        {messages.length === 0 ? (
          <View style={styles.emptyState}>
            <RamanMascot
              size={92}
              state="greeting"
              onPress={() => sendMessage(QUICK_STARTERS[0].message, QUICK_STARTERS[0].mode)}
              accessibilityLabel="Tap Raman to start a quick vocabulary chat"
              testID="raman-empty-mascot"
            />
            <AppText variant="display" style={{ textAlign: 'center' }}>Ask Raman</AppText>
            <AppText size={14} color={colors.muted} style={{ textAlign: 'center', maxWidth: 300 }}>
              Grounded vocabulary explanations, confusion-pair coaching, sentence checks, and exam-aware practice.
            </AppText>
            <View style={styles.starterGrid}>
              <RamanQuickActions onAsk={(message) => sendMessage(message)} />
              <Pressable
                style={styles.starterCard}
                accessibilityRole="button"
                onPress={() => setShowSyllabus(true)}
                testID="raman-open-syllabus"
              >
                <AppText weight="medium" size={13} color={colors.brand}>Browse exam syllabuses</AppText>
                <AppText size={11} color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>
                  Reviewed syllabus content and catalogue registration, kept separate.
                </AppText>
              </Pressable>
              <AppText size={11} weight="semibold" color={colors.onSurfaceTertiary} style={{ marginTop: 6 }}>
                ASK RAMAN
              </AppText>
              {QUICK_STARTERS.map((s) => (
                <Pressable
                  key={s.label}
                  style={styles.starterCard}
                  onPress={() => {
                    setMode(s.mode);
                    sendMessage(s.message, s.mode, s.exam_slug);
                  }}
                >
                  <AppText weight="medium" size={13} color={colors.brand}>{s.label}</AppText>
                  <AppText size={11} color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>{s.message}</AppText>
                </Pressable>
              ))}
            </View>
          </View>
        ) : (
          messages.map((m) => (
            <View key={m.id} style={[styles.msgWrap, m.role === 'user' ? styles.userWrap : styles.asstWrap]}>
              <View style={[styles.bubble, m.role === 'user' ? styles.userBubble : styles.asstBubble]}>
                {m.role === 'assistant' ? (
                  <MarkdownMessage
                    content={m.content}
                    streaming={Boolean(m.streaming)}
                    textColor={colors.onSurface}
                    testID={`raman-markdown-${m.id}`}
                  />
                ) : (
                  <AppText size={14} color={colors.onBrand} style={{ lineHeight: 21 }}>
                    {m.content}
                  </AppText>
                )}
                {m.role === 'assistant' && m.provenance_label ? (
                  <AppText size={10} color={colors.muted} style={{ marginTop: 8 }}>{m.provenance_label}</AppText>
                ) : null}
              </View>

              {/* Interactive Exercise Card (supports both single-select MCQ and multi-select) */}
              {m.exercise ? (() => {
                const ex = m.exercise;
                const isMulti = ex.kind === 'multi_select' && Array.isArray(ex.answer_indices);
                const res = exerciseState[ex.exercise_id];
                const curPicked = multiPicked[ex.exercise_id] ?? [];
                return (
                  <View style={styles.exerciseCard} testID="raman-exercise-card">
                    <AppText size={11} weight="semibold" color={colors.accent}>
                      {ex.is_official_pyq
                        ? 'VERIFIED PYQ'
                        : isMulti
                          ? 'PRACTICE EXERCISE · SELECT ALL CORRECT ANSWERS'
                          : 'PRACTICE EXERCISE (NOT AN OFFICIAL PYQ)'}
                    </AppText>
                    <AppText weight="medium" size={14} style={{ marginTop: 4 }}>{ex.prompt}</AppText>
                    {ex.selection_hint ? (
                      <AppText size={12} color={colors.muted} style={{ marginTop: 2 }}>{ex.selection_hint}</AppText>
                    ) : null}
                    <View style={{ gap: 6, marginTop: 8 }}>
                      {ex.options.map((opt, idx) => {
                        const letter = String.fromCharCode(65 + idx);
                        const pickedSingle = res?.selected_index === idx;
                        const pickedMulti = isMulti ? curPicked.includes(idx) : false;
                        const isRight = res
                          ? (res.correct_indices ? res.correct_indices.includes(idx) : res.correct_index === idx)
                          : false;
                        const isWrongPick = res
                          ? (res.selected_indices ? res.selected_indices.includes(idx) && !isRight : pickedSingle && !res.correct)
                          : false;
                        return (
                          <Pressable
                            key={idx}
                            disabled={Boolean(res) || answeringId === ex.exercise_id}
                            onPress={() => (isMulti ? toggleMultiPick(ex.exercise_id, idx) : answerExercise(ex, idx))}
                            accessibilityRole={isMulti ? 'checkbox' : 'radio'}
                            accessibilityState={{ checked: isMulti ? pickedMulti : pickedSingle, disabled: Boolean(res) }}
                            style={[
                              styles.optBtn,
                              !res && pickedMulti && { borderWidth: 1.5, borderColor: colors.brand, backgroundColor: colors.brandTertiary },
                              isRight && { borderWidth: 1.5, borderColor: colors.success, backgroundColor: colors.successSoft },
                              isWrongPick && { borderWidth: 1.5, borderColor: colors.error, backgroundColor: colors.errorSoft },
                            ]}
                          >
                            <View style={styles.optRow}>
                              <AppText size={13} weight="semibold" color={isRight ? colors.success : isWrongPick ? colors.error : colors.brand}>
                                {`${letter})`}
                              </AppText>
                              <AppText size={13} style={{ flex: 1 }}>{opt}</AppText>
                              {isRight ? <Icon name="check-circle" size={16} color={colors.success} /> : null}
                              {isWrongPick ? <Icon name="close-circle" size={16} color={colors.error} /> : null}
                              {!res && isMulti ? (
                                <Icon name={pickedMulti ? 'checkbox-marked' : 'checkbox-blank-outline'} size={18} color={pickedMulti ? colors.brand : colors.muted} />
                              ) : null}
                            </View>
                          </Pressable>
                        );
                      })}
                    </View>
                    {isMulti && !res ? (
                      <Pressable
                        disabled={!curPicked.length || answeringId === ex.exercise_id}
                        onPress={() => submitMultiExercise(ex)}
                        style={[styles.multiSubmitBtn, (!curPicked.length || answeringId === ex.exercise_id) && { opacity: 0.45 }]}
                        testID="raman-multi-submit"
                      >
                        <AppText size={13} weight="semibold" color={colors.onBrand}>Check answers</AppText>
                      </Pressable>
                    ) : null}
                    {res ? (
                      <View style={{ marginTop: 8 }}>
                        <AppText size={12} weight="semibold" color={res.correct ? colors.success : colors.error}>
                          {res.correct ? 'Correct' : 'Review the explanation'}
                        </AppText>
                        <AppText size={12} color={colors.onSurfaceTertiary} style={{ marginTop: 2, lineHeight: 18 }}>
                          {`${res.explanation} ${res.coaching_note}`}
                        </AppText>
                      </View>
                    ) : null}
                  </View>
                );
              })() : null}

              {/* Feedback & follow-ups */}
              {m.role === 'assistant' ? (
                <View style={styles.metaBar}>
                  <Pressable onPress={() => sendFeedback(m.id, 'helpful')} hitSlop={8} accessibilityLabel="Helpful">
                    <Icon name={m.feedback === 'helpful' ? 'thumb-up' : 'thumb-up-outline'} size={15} color={m.feedback === 'helpful' ? colors.success : colors.muted} />
                  </Pressable>
                  <Pressable onPress={() => sendFeedback(m.id, 'not_helpful')} hitSlop={8} accessibilityLabel="Not helpful">
                    <Icon name={m.feedback === 'not_helpful' ? 'thumb-down' : 'thumb-down-outline'} size={15} color={m.feedback === 'not_helpful' ? colors.error : colors.muted} />
                  </Pressable>
                </View>
              ) : null}

              {m.follow_ups && m.follow_ups.length > 0 ? (
                <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 6, marginTop: 4 }}>
                  {m.follow_ups.map((fu) => (
                    <Pressable key={fu} style={styles.followChip} onPress={() => sendMessage(fu)}>
                      <AppText size={11} color={colors.brand}>{fu}</AppText>
                    </Pressable>
                  ))}
                </RNScrollView>
              ) : null}
            </View>
          ))
        )}

        {sending ? (
          <View style={styles.loadingRow} testID="raman-thinking-row">
            <RamanMascot size={30} state="thinking" testID="raman-thinking-mascot" />
            <AppText size={12} color={colors.muted}>Raman is thinking…</AppText>
          </View>
        ) : null}

        {errorMsg ? (
          <Pressable style={styles.errorBanner} onPress={() => sendMessage()}>
            <AppText size={12} color={colors.onErrorSoft}>{`${errorMsg} Tap to retry.`}</AppText>
          </Pressable>
        ) : null}
      </ScrollView>
      )}

      {/* Composer */}
      <View style={[styles.composer, { paddingBottom: Math.max(insets.bottom, 10) }]}>
        <TextInput
          style={styles.input}
          value={input}
          onChangeText={setInput}
          placeholder="Ask about a word, difference, or sentence…"
          placeholderTextColor={colors.muted}
          multiline
          maxLength={2000}
          testID="raman-input"
        />
        <Pressable
          style={[styles.sendBtn, (!input.trim() || sending) && { opacity: 0.45 }]}
          disabled={!input.trim() || sending}
          onPress={() => sendMessage()}
          accessibilityRole="button"
          accessibilityLabel="Send to Raman"
          testID="raman-send"
        >
          <Icon name="send" size={18} color={colors.onBrand} />
        </Pressable>
      </View>
    </KeyboardAvoidingView>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: {
    flexDirection: 'row', alignItems: 'center', gap: 6,
    paddingHorizontal: t.spacing.md, paddingBottom: 8,
    borderBottomWidth: 1, borderBottomColor: t.colors.divider,
    backgroundColor: t.colors.surface,
  },
  iconBtn: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  modeStrip: { borderBottomWidth: 1, borderBottomColor: t.colors.divider, backgroundColor: t.colors.surface },
  modeContent: { paddingHorizontal: t.spacing.md, paddingVertical: 8, gap: 8 },
  modeChip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  modeChipActive: { backgroundColor: t.colors.brand },
  historyBox: {
    backgroundColor: t.colors.surfaceTertiary, borderBottomWidth: 1, borderBottomColor: t.colors.divider,
    padding: t.spacing.md, maxHeight: 220,
  },
  historyRow: {
    flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 8,
    borderTopWidth: 1, borderTopColor: t.colors.divider,
  },
  chatContent: { padding: t.spacing.lg, gap: 14 },
  emptyState: { alignItems: 'center', paddingTop: 28, gap: 10 },
  emblem: {
    width: 64, height: 64, borderRadius: 32, backgroundColor: t.stage.highlightBg,
    alignItems: 'center', justifyContent: 'center',
  },
  starterGrid: { width: '100%', gap: 10, marginTop: 14 },
  starterCard: {
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg, padding: t.spacing.md,
  },
  msgWrap: { gap: 4 },
  userWrap: { alignItems: 'flex-end' },
  asstWrap: { alignItems: 'flex-start' },
  bubble: { maxWidth: '90%', borderRadius: t.radius.lg, padding: t.spacing.md },
  userBubble: { backgroundColor: t.colors.brand },
  asstBubble: { backgroundColor: t.colors.surfaceTertiary },
  exerciseCard: {
    width: '100%', backgroundColor: t.stage.highlightBg,
    borderRadius: t.radius.lg, padding: t.spacing.md, marginTop: 4,
  },
  optBtn: {
    borderRadius: t.radius.md,
    paddingHorizontal: 12, paddingVertical: 10, backgroundColor: t.colors.surface,
  },
  optRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 8,
  },
  multiSubmitBtn: {
    marginTop: 10,
    alignSelf: 'flex-start',
    backgroundColor: t.colors.brand,
    borderRadius: t.radius.pill,
    paddingHorizontal: 16,
    paddingVertical: 9,
  },
  metaBar: { flexDirection: 'row', gap: 14, paddingHorizontal: 4, paddingTop: 2 },
  followChip: {
    borderRadius: t.radius.pill,
    paddingHorizontal: 12, paddingVertical: 6, backgroundColor: t.colors.surfaceTertiary,
  },
  loadingRow: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6 },
  errorBanner: { backgroundColor: t.colors.errorSoft, borderRadius: t.radius.md, padding: t.spacing.md },
  composer: {
    flexDirection: 'row', alignItems: 'flex-end', gap: 8,
    paddingHorizontal: t.spacing.md, paddingTop: 8,
    borderTopWidth: 1, borderTopColor: t.colors.divider, backgroundColor: t.colors.surface,
  },
  input: {
    flex: 1, minHeight: 42, maxHeight: 110,
    borderRadius: 22, paddingHorizontal: 16, paddingVertical: 10,
    backgroundColor: t.colors.surfaceTertiary, color: t.colors.onSurface, fontSize: 14,
  },
  sendBtn: {
    width: 42, height: 42, borderRadius: 21, backgroundColor: t.colors.brand,
    alignItems: 'center', justifyContent: 'center',
  },
}));
