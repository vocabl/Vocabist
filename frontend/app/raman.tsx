import React, { useRef, useState } from 'react';
import {
  ActivityIndicator,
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
import { api } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';

type RamanMode = { key: string; label: string; description: string; task: string };
type Exercise = {
  exercise_id: string;
  kind: string;
  word_id?: string;
  prompt: string;
  options: string[];
  answer_index: number;
  explanation: string;
  source_type?: string;
  is_official_pyq?: boolean;
};
type ExerciseResult = {
  correct: boolean;
  selected_index: number;
  correct_index: number;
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
  const [input, setInput] = useState(
    () => (params.word ? `Explain the word "${params.word}" with examples and common mistakes.` : ''),
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sending, setSending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [exerciseState, setExerciseState] = useState<Record<string, ExerciseResult>>({});
  const tmpSeqRef = useRef(0);

  const modesQ = useQuery({
    queryKey: ['raman', 'modes'],
    queryFn: () => api<{ modes: RamanMode[] }>('/raman/modes'),
    staleTime: 10 * 60_000,
  });

  const convsQ = useQuery({
    queryKey: ['raman', 'conversations'],
    queryFn: () => api<{ total: number; conversations: ConvSummary[] }>('/raman/conversations'),
  });

  const sendMessage = async (textOverride?: string, modeOverride?: string, examOverride?: string) => {
    const text = (textOverride ?? input).trim();
    if (!text || sending) return;
    const activeMode = modeOverride ?? mode;
    setErrorMsg(null);
    setSending(true);
    setInput('');
    tmpSeqRef.current += 1;
    const optimisticId = `tmp_${tmpSeqRef.current}`;
    const assistantFallbackId = `asst_${tmpSeqRef.current}`;
    setMessages((prev) => [...prev, { id: optimisticId, role: 'user', content: text }]);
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
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== optimisticId),
        { id: res.user_message?.id || optimisticId, role: 'user', content: text },
        {
          id: res.assistant_message?.id || assistantFallbackId,
          role: 'assistant',
          content: res.reply,
          provenance_label: res.provenance_label,
          source: res.source,
          exercise: res.exercise || null,
          follow_ups: res.follow_ups || [],
        },
      ]);
      qc.invalidateQueries({ queryKey: ['raman', 'conversations'] });
    } catch {
      setErrorMsg('Could not reach Raman. Please try again.');
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setInput(text);
    } finally {
      setSending(false);
    }
  };

  const openConversation = async (id: string) => {
    try {
      const res = await api<{ conversation: ConvSummary; messages: any[] }>(`/raman/conversations/${id}`);
      setConvId(res.conversation.id);
      setMode(res.conversation.mode);
      setMessages(
        res.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          provenance_label: m.metadata?.provenance_label,
          source: m.metadata?.source,
        })),
      );
      setShowHistory(false);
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
    try {
      const res = await api<ExerciseResult>('/raman/exercise/answer', {
        method: 'POST',
        body: { exercise, selected_index: idx },
      });
      setExerciseState((prev) => ({ ...prev, [exercise.exercise_id]: res }));
    } catch {
      toast.show('Could not validate answer', 'error');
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
    setErrorMsg(null);
    setShowHistory(false);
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
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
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
        <View style={{ flex: 1 }}>
          <AppText variant="title" accessibilityRole="header">Raman</AppText>
          <AppText size={11} color={colors.muted}>
            {params.word ? `Focused on “${params.word}”` : params.exam_slug ? `Exam prep · ${params.exam_slug}` : 'Grounded vocabulary tutor'}
          </AppText>
        </View>
        <Pressable onPress={() => setShowHistory((s) => !s)} style={styles.iconBtn} accessibilityLabel="Conversation history" testID="raman-history-toggle">
          <Icon name="history" size={22} color={colors.onSurface} />
        </Pressable>
        <Pressable onPress={startNew} style={styles.iconBtn} accessibilityLabel="New conversation" testID="raman-new-chat">
          <Icon name="square-edit-outline" size={22} color={colors.brand} />
        </Pressable>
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
          {(convsQ.data?.conversations ?? []).length === 0 ? (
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

      {/* Conversation stream */}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={styles.chatContent} showsVerticalScrollIndicator={false}>
        {messages.length === 0 ? (
          <View style={styles.emptyState}>
            <View style={styles.emblem}>
              <Icon name="book-education-outline" size={28} color={colors.accent} />
            </View>
            <AppText variant="display" style={{ textAlign: 'center' }}>Ask Raman</AppText>
            <AppText size={14} color={colors.muted} style={{ textAlign: 'center', maxWidth: 300 }}>
              Word DNA-grounded explanations, confusion-pair coaching, sentence checks, and exam-aware practice.
            </AppText>
            <View style={styles.starterGrid}>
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
                <AppText size={14} color={m.role === 'user' ? colors.onBrand : colors.onSurface} style={{ lineHeight: 21 }}>
                  {m.content}
                </AppText>
                {m.role === 'assistant' && m.provenance_label ? (
                  <AppText size={10} color={colors.muted} style={{ marginTop: 8 }}>{m.provenance_label}</AppText>
                ) : null}
              </View>

              {/* Interactive Exercise Card */}
              {m.exercise ? (
                <View style={styles.exerciseCard} testID="raman-exercise-card">
                  <AppText size={11} weight="medium" color={colors.accent}>
                    {m.exercise.is_official_pyq ? 'VERIFIED PYQ' : 'PRACTICE EXERCISE (NOT AN OFFICIAL PYQ)'}
                  </AppText>
                  <AppText weight="medium" size={14} style={{ marginTop: 4 }}>{m.exercise.prompt}</AppText>
                  <View style={{ gap: 6, marginTop: 8 }}>
                    {m.exercise.options.map((opt, idx) => {
                      const res = exerciseState[m.exercise!.exercise_id];
                      const picked = res?.selected_index === idx;
                      const isRight = res && res.correct_index === idx;
                      return (
                        <Pressable
                          key={idx}
                          disabled={Boolean(res)}
                          onPress={() => answerExercise(m.exercise!, idx)}
                          style={[
                            styles.optBtn,
                            isRight && { borderColor: colors.success, backgroundColor: colors.successSoft },
                            picked && !res.correct && { borderColor: colors.error, backgroundColor: colors.errorSoft },
                          ]}
                        >
                          <AppText size={13}>{opt}</AppText>
                        </Pressable>
                      );
                    })}
                  </View>
                  {exerciseState[m.exercise.exercise_id] ? (
                    <AppText size={12} color={colors.muted} style={{ marginTop: 8 }}>
                      {`${exerciseState[m.exercise.exercise_id].explanation} ${exerciseState[m.exercise.exercise_id].coaching_note}`}
                    </AppText>
                  ) : null}
                </View>
              ) : null}

              {/* Feedback & follow-ups */}
              {m.role === 'assistant' ? (
                <View style={styles.metaBar}>
                  <Pressable onPress={() => sendFeedback(m.id, 'helpful')} hitSlop={8}>
                    <Icon name={m.feedback === 'helpful' ? 'thumb-up' : 'thumb-up-outline'} size={15} color={m.feedback === 'helpful' ? colors.success : colors.muted} />
                  </Pressable>
                  <Pressable onPress={() => sendFeedback(m.id, 'not_helpful')} hitSlop={8}>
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
          <View style={styles.loadingRow}>
            <ActivityIndicator size="small" color={colors.brand} />
            <AppText size={12} color={colors.muted}>Raman is thinking…</AppText>
          </View>
        ) : null}

        {errorMsg ? (
          <Pressable style={styles.errorBanner} onPress={() => sendMessage()}>
            <AppText size={12} color={colors.onErrorSoft}>{`${errorMsg} Tap to retry.`}</AppText>
          </Pressable>
        ) : null}
      </ScrollView>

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
    backgroundColor: t.colors.surfaceSecondary,
  },
  iconBtn: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center' },
  modeStrip: { borderBottomWidth: 1, borderBottomColor: t.colors.divider, backgroundColor: t.colors.surfaceSecondary },
  modeContent: { paddingHorizontal: t.spacing.md, paddingVertical: 8, gap: 8 },
  modeChip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
  modeChipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  historyBox: {
    backgroundColor: t.colors.surfaceSecondary, borderBottomWidth: 1, borderBottomColor: t.colors.border,
    padding: t.spacing.md, maxHeight: 220,
  },
  historyRow: {
    flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 8,
    borderTopWidth: 1, borderTopColor: t.colors.divider,
  },
  chatContent: { padding: t.spacing.lg, gap: 14 },
  emptyState: { alignItems: 'center', paddingTop: 28, gap: 10 },
  emblem: {
    width: 60, height: 60, borderRadius: 30, backgroundColor: t.colors.surfaceSecondary,
    borderWidth: 1, borderColor: t.colors.border, alignItems: 'center', justifyContent: 'center',
  },
  starterGrid: { width: '100%', gap: 10, marginTop: 14 },
  starterCard: {
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
    borderRadius: t.radius.md, padding: t.spacing.md,
  },
  msgWrap: { gap: 4 },
  userWrap: { alignItems: 'flex-end' },
  asstWrap: { alignItems: 'flex-start' },
  bubble: { maxWidth: '90%', borderRadius: t.radius.md, padding: t.spacing.md },
  userBubble: { backgroundColor: t.colors.brand },
  asstBubble: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border },
  exerciseCard: {
    width: '100%', backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.accent, borderRadius: t.radius.md, padding: t.spacing.md, marginTop: 4,
  },
  optBtn: {
    borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.sm,
    paddingHorizontal: 12, paddingVertical: 10, backgroundColor: t.colors.surface,
  },
  metaBar: { flexDirection: 'row', gap: 14, paddingHorizontal: 4, paddingTop: 2 },
  followChip: {
    borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: 14,
    paddingHorizontal: 10, paddingVertical: 5, backgroundColor: t.colors.surfaceSecondary,
  },
  loadingRow: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6 },
  errorBanner: { backgroundColor: t.colors.errorSoft, borderRadius: t.radius.sm, padding: t.spacing.md },
  composer: {
    flexDirection: 'row', alignItems: 'flex-end', gap: 8,
    paddingHorizontal: t.spacing.md, paddingTop: 8,
    borderTopWidth: 1, borderTopColor: t.colors.divider, backgroundColor: t.colors.surfaceSecondary,
  },
  input: {
    flex: 1, minHeight: 42, maxHeight: 110, borderWidth: 1, borderColor: t.colors.border,
    borderRadius: 20, paddingHorizontal: 14, paddingVertical: 10,
    backgroundColor: t.colors.surface, color: t.colors.onSurface, fontSize: 14,
  },
  sendBtn: {
    width: 42, height: 42, borderRadius: 21, backgroundColor: t.colors.brand,
    alignItems: 'center', justifyContent: 'center',
  },
}));
