import React, { useState } from 'react';
import { View, Pressable, TextInput } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { answersReady, checkSummary, feedbackSections, sourceLabel, type CheckResult, type StructuredFeedback } from '@/src/utils/learning';
import { VARIANT_LABEL } from '@/src/utils/paths';

type Scenario = {
  id: string; title: string; category_label: string; level: string; objective: string; context: string;
  dialogue: { speaker: string; text: string }[];
  questions: { type: string; type_label: string; prompt: string; options: string[] }[];
  vocabulary: { headword: string; note: string; word_id: string | null }[];
  key_expressions: string[];
  regional_notes: { variant: string; note: string }[];
  writing_task: { prompt: string; word_id: string | null; headword?: string | null } | null;
  response_tasks?: { turn: string; prompt: string; target: string; word_id: string | null }[];
  done: boolean;
};
type ReplyResult = { verified: { uses_target: boolean }; ai?: { meaning_fits: boolean; grammar_ok: boolean } | null;
  feedback: StructuredFeedback; model_answer: string; ai_unavailable_reason?: string };

export default function ScenarioScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <ScenarioContent key={String(id ?? '')} id={String(id ?? '')} />;
}

function ScenarioContent({ id }: { id: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['scenario', id], queryFn: () => api<{ scenario: Scenario }>(`/scenarios/${id}`), enabled: Boolean(id) });
  const [picked, setPicked] = useState<Record<number, number>>({});
  const [result, setResult] = useState<CheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const s = q.data?.scenario;
  const ready = answersReady(s?.questions ?? [], picked);
  const [replies, setReplies] = useState<Record<number, string>>({});
  const [replyResult, setReplyResult] = useState<Record<number, ReplyResult>>({});
  const [replying, setReplying] = useState<number | null>(null);
  const repliesRef = React.useRef<Record<number, string>>({});
  React.useEffect(() => { repliesRef.current = replies; }, [replies]);
  const sendReply = async (i: number) => {
    const text = (replies[i] ?? '').trim();
    if (text.length < 3 || replying !== null) return;
    setReplying(i);
    try {
      const r = await api<ReplyResult>(`/scenarios/${id}/respond`, { method: 'POST', body: { task: i, text }, timeoutMs: 40000 });
      // Ignore stale response if the learner edited their reply while the request was in flight.
      if ((repliesRef.current[i] ?? '').trim() !== text) return;
      setReplyResult((m) => ({ ...m, [i]: r }));
    } catch { toast.show("Couldn't check your reply. Please try again.", 'error'); }
    finally { setReplying(null); }
  };

  const check = async () => {
    if (!ready || checking) return;
    setChecking(true);
    try {
      setResult(await api<CheckResult>(`/scenarios/${id}/check`, { method: 'POST', body: { answers: ready } }));
      qc.invalidateQueries({ queryKey: ['scenarios'] });
      qc.invalidateQueries({ queryKey: ['paths'] });
      qc.invalidateQueries({ queryKey: ['home-next'] });
    } catch { toast.show('Could not check your answers. Please try again.', 'error'); }
    finally { setChecking(false); }
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/scenarios' as Href))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="scenario-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  if (q.isLoading) return <Screen testID="scenario-screen">{back}<Skeleton height={200} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="scenario-screen">{back}
        <EmptyState icon="cloud-off-outline" title="Could not load this situation"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="scenario-error" />
      </Screen>
    );
  }
  if (!s) {
    return (
      <Screen testID="scenario-screen">{back}
        <EmptyState icon="alert-circle-outline" title="This situation isn't available"
          action={{ label: 'All situations', onPress: () => router.replace('/scenarios' as Href) }} testID="scenario-error" />
      </Screen>
    );
  }

  return (
    <Screen testID="scenario-screen">
      {back}
      <View style={styles.meta}>
        <CefrBadge level={s.level} small />
        <AppText variant="caption" color={colors.muted}>{s.category_label}</AppText>
      </View>
      <AppText variant="display" accessibilityRole="header" style={{ marginTop: 6 }}>{s.title}</AppText>
      <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 6 }}>{`Goal: ${s.objective}`}</AppText>

      <View style={styles.context} testID="scenario-context">
        <AppText variant="overline" color={colors.onSurfaceTertiary}>The situation</AppText>
        <AppText variant="body" style={{ lineHeight: 24 }}>{s.context}</AppText>
      </View>

      <View style={styles.section} testID="scenario-dialogue">
        {s.dialogue.map((d, i) => (
          <View key={i} style={[styles.line, d.speaker === 'You' && styles.lineYou]}>
            <AppText variant="caption" weight="medium" color={colors.muted}>{d.speaker}</AppText>
            <AppText variant="body" style={{ lineHeight: 22 }}>{d.text}</AppText>
          </View>
        ))}
      </View>

      <View style={styles.section} testID="scenario-questions">
        <SectionHeader title="Your turn" />
        {s.questions.map((qq, qi) => {
          const r = result?.results[qi];
          return (
            <View key={qi} style={{ gap: 6, marginTop: 8 }} testID={`scenario-q-${qi}`}>
              <AppText variant="overline" color={colors.onSurfaceTertiary}>{qq.type_label}</AppText>
              <AppText variant="bodyStrong">{qq.prompt}</AppText>
              {qq.options.map((opt, oi) => {
                const sel = picked[qi] === oi;
                const right = r && r.answer === oi;
                const wrong = r && sel && !r.correct;
                return (
                  <Pressable key={oi} disabled={!!result} onPress={() => setPicked((p) => ({ ...p, [qi]: oi }))}
                    accessibilityRole="radio" accessibilityState={{ selected: sel, disabled: !!result }}
                    style={[styles.option, sel && { borderColor: colors.brand },
                      right && { borderColor: colors.success, backgroundColor: colors.successSoft },
                      wrong && { borderColor: colors.warning, backgroundColor: colors.warningSoft }]}
                    testID={`scenario-q-${qi}-${oi}`}>
                    <AppText variant="body" style={{ flex: 1 }}>{opt}</AppText>
                    {right ? <Icon name="check" size={18} color={colors.success} /> : null}
                    {wrong ? <Icon name="close" size={18} color={colors.warning} /> : null}
                  </Pressable>
                );
              })}
              {r?.explanation ? <AppText variant="caption" color={colors.muted}>{r.explanation}</AppText> : null}
            </View>
          );
        })}
        {result ? (
          <View style={{ gap: 8, marginTop: 12 }} accessibilityLiveRegion="polite">
            <AppText variant="bodyStrong" testID="scenario-score">{checkSummary(result)}</AppText>
            <Button label="Try again" variant="secondary" size="md" onPress={() => { setResult(null); setPicked({}); }}
              testID="scenario-retry" />
          </View>
        ) : (
          <Button label="Check answers" size="md" style={{ marginTop: 12 }} disabled={!ready} loading={checking}
            onPress={check} testID="scenario-check" />
        )}
      </View>

      {s.response_tasks?.length ? (
        <View style={styles.section} testID="scenario-replies">
          <SectionHeader title="Your reply" subtitle="Write what you would say. Speaking is optional." />
          {s.response_tasks.map((t, i) => {
            const r = replyResult[i];
            return (
              <View key={i} style={styles.context} testID={`scenario-reply-${i}`}>
                <AppText variant="bodyStrong">{t.turn}</AppText>
                <AppText variant="body" color={colors.onSurfaceTertiary}>{t.prompt}</AppText>
                <AppText variant="caption" color={colors.muted}>{`Use: “${t.target}”`}</AppText>
                <TextInput value={replies[i] ?? ''} onChangeText={(v) => { setReplies((m) => ({ ...m, [i]: v }));
                  if (r) setReplyResult((m) => { const n = { ...m }; delete n[i]; return n; }); }}
                  placeholder="Type your reply" placeholderTextColor={colors.muted} multiline maxLength={400}
                  style={styles.input} accessibilityLabel={`Your reply: ${t.prompt}`} testID={`scenario-reply-input-${i}`} />
                <Button label="Check my reply" size="md" loading={replying === i} disabled={(replies[i] ?? '').trim().length < 3}
                  onPress={() => sendReply(i)} testID={`scenario-reply-check-${i}`} />
                {r ? (
                  <View style={{ gap: 8, marginTop: 6 }} accessibilityLiveRegion="polite">
                    {feedbackSections(r.feedback).filter((x) => x.key !== 'your_sentence').map((x) => (
                      <View key={x.key}>
                        <AppText variant="overline" color={colors.onSurfaceTertiary}>{x.title}</AppText>
                        <AppText variant="body">{x.text}</AppText>
                        {sourceLabel(x.source) ? <AppText variant="caption" color={colors.muted}>{sourceLabel(x.source)}</AppText> : null}
                      </View>
                    ))}
                    {!r.ai ? (
                      <AppText variant="caption" color={colors.muted} testID={`scenario-ai-unavailable-${i}`}>
                        {r.ai_unavailable_reason
                          ? `${r.ai_unavailable_reason.replace(/\.$/, '')} — only basic checks ran.`
                          : 'AI feedback unavailable — only basic checks ran.'}
                      </AppText>
                    ) : null}
                    <AppText variant="overline" color={colors.onSurfaceTertiary}>
                      {r.ai ? 'A natural reply' : 'Example answer (not personalised feedback)'}
                    </AppText>
                    <AppText variant="body" style={{ fontStyle: 'italic' }}>{r.model_answer}</AppText>
                    {r.verified.uses_target ? (
                      <Pressable onPress={() => router.push(`/speaking?kind=reply&scenario=${encodeURIComponent(s.id)}&task=${i}&text=${encodeURIComponent((replies[i] ?? '').trim())}` as Href)}
                        accessibilityRole="button" style={{ minHeight: 40, justifyContent: 'center' }} testID={`scenario-say-${i}`}>
                        <AppText variant="label" color={colors.brand}>Say your reply aloud</AppText>
                      </Pressable>
                    ) : null}
                  </View>
                ) : null}
              </View>
            );
          })}
        </View>
      ) : null}

      {s.key_expressions.length ? (
        <View style={styles.section} testID="scenario-expressions">
          <SectionHeader title="Useful expressions" />
          {s.key_expressions.map((e) => <AppText key={e} variant="body">{`• ${e}`}</AppText>)}
        </View>
      ) : null}

      {s.vocabulary.length ? (
        <View style={styles.section} testID="scenario-vocabulary">
          <SectionHeader title="Words in this situation" />
          {s.vocabulary.map((v) => (
            <Pressable key={v.headword} disabled={!v.word_id} onPress={() => v.word_id && router.push(`/word/${v.word_id}` as Href)}
              accessibilityRole={v.word_id ? 'link' : undefined} style={styles.vocab}>
              <AppText variant="bodyStrong" color={v.word_id ? colors.brand : colors.onSurface}>{v.headword}</AppText>
              <AppText variant="body" color={colors.onSurfaceTertiary} style={{ flex: 1 }}>{v.note}</AppText>
            </Pressable>
          ))}
        </View>
      ) : null}

      {s.regional_notes.length ? (
        <View style={styles.section} testID="scenario-regional">
          <SectionHeader title="Regional English" subtitle="Both are correct; usage differs by region." />
          {s.regional_notes.map((r) => (
            <AppText key={r.variant + r.note} variant="body">
              <AppText variant="bodyStrong">{`${VARIANT_LABEL[r.variant] ?? r.variant}: `}</AppText>{r.note}
            </AppText>
          ))}
        </View>
      ) : null}

      {s.writing_task ? (
        <View style={styles.context} testID="scenario-writing">
          <AppText variant="overline" color={colors.onSurfaceTertiary}>Write your own</AppText>
          <AppText variant="body" style={{ lineHeight: 22 }}>{s.writing_task.prompt}</AppText>
          {s.writing_task.word_id ? (
            <Pressable onPress={() => router.push(`/word/${s.writing_task!.word_id}` as Href)} accessibilityRole="button"
              style={{ minHeight: 40, justifyContent: 'center' }} testID="scenario-write">
              <AppText variant="label" color={colors.brand}>{`Write it with “${s.writing_task.headword}” and get feedback`}</AppText>
            </Pressable>
          ) : (
            <AppText variant="caption" color={colors.muted}>Say or write it for yourself; this task has no automatic feedback.</AppText>
          )}
        </View>
      ) : null}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  meta: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  section: { marginTop: t.spacing.xl, gap: 8 },
  context: { marginTop: t.spacing.lg, padding: t.spacing.lg, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceTertiary, gap: 6 },
  line: { padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, gap: 2, marginRight: 40 },
  lineYou: { marginRight: 0, marginLeft: 40, backgroundColor: t.colors.brandTertiary, borderColor: t.colors.brandTertiary },
  option: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 44, paddingHorizontal: t.spacing.md,
    borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border },
  vocab: { flexDirection: 'row', gap: t.spacing.sm, alignItems: 'baseline', minHeight: 32 },
  input: { minHeight: 72, borderWidth: 1, borderColor: t.colors.borderStrong, borderRadius: t.radius.md, padding: t.spacing.md,
    fontSize: 16, lineHeight: 22, color: t.colors.onSurface, textAlignVertical: 'top', fontFamily: t.fontFamily.regular,
    backgroundColor: t.colors.surfaceSecondary },
}));
