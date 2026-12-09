import React, { useEffect, useRef, useState } from 'react';
import { ipaLine } from '@/src/utils/pronunciation';
import { View, Pressable, Modal, ActivityIndicator, Text } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme, fontFamily } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import {
  LOOKUP_TIMEOUT_MS, lookupErrorMessage, lookupToken, sourceNote, viewFromResult, type Lookup, type LookupView,
} from '@/src/utils/wordLookup';
import { playWordPronunciation, speakOnDevice } from '@/src/utils/audio';
import { answersReady, checkSummary, type ArticleQuestion, type CheckResult } from '@/src/utils/learning';
import { ScrollView } from '@/src/components/Scrollable';

type Article = {
  id: string; title: string; level: string; minutes: number; body: string;
  /** Reviewed extras (migration 021); answers stay on the server until checked. */
  questions?: ArticleQuestion[]; key_expressions?: string[];
  vocabulary?: { headword: string; note?: string; word_id?: string | null }[];
};
type ArticleWord = { id: string; headword: string; status: 'new' | 'learning' | 'known'; saved: boolean; note?: string | null; entry_type?: string };
type ArticleWords = { new: ArticleWord[]; learning: ArticleWord[]; known: ArticleWord[]; expressions?: ArticleWord[]; practice_href: string | null };

export default function Reader() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();

  const q = useQuery({ queryKey: ['article', id], queryFn: () => api<{ article: Article }>(`/articles/${id}`) });
  const a = q.data?.article;

  // The word sheet. `view` is the one source of truth for it (null = closed).
  const [view, setView] = useState<LookupView | null>(null);
  const lookup = view?.kind === 'found' ? view.data : null;
  const reqId = useRef(0);                                  // only the latest tap may update the sheet
  const cache = useRef(new Map<string, Lookup>());          // looked-up words, for this article visit
  useEffect(() => () => { reqId.current = -1; }, []);       // left the screen: ignore late answers
  const [saving, setSaving] = useState(false);
  const [picked, setPicked] = useState<Record<number, number>>({});
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<CheckResult | null>(null);
  // After the check: the text's dictionary words, split by what this learner already knows.
  const wordsQ = useQuery({
    queryKey: ['article-words', id], enabled: !!result,
    queryFn: () => api<ArticleWords>(`/articles/${id}/words`),
  });

  const questions = a?.questions ?? [];
  const ready = answersReady(questions, picked);
  const check = async () => {
    if (!ready || checking) return;
    setChecking(true);
    try {
      setResult(await api<CheckResult>(`/articles/${id}/check`, { method: 'POST', body: { answers: ready } }));
      qc.invalidateQueries({ queryKey: ['articles'] });
      qc.invalidateQueries({ queryKey: ['progress-overview'] });
    } catch { toast.show('Could not check your answers. Please try again.', 'error'); }
    finally { setChecking(false); }
  };

  const onWord = async (raw: string) => {
    const word = lookupToken(raw);
    if (!word) return;
    if (view?.word === word && view.kind === 'loading') return;   // the same word is already loading
    const id = ++reqId.current;
    const hit = cache.current.get(word);
    if (hit) { setView(viewFromResult(word, hit)); return; }
    setView({ kind: 'loading', word });
    try {
      const res = await api<Lookup>(`/lookup?word=${encodeURIComponent(word)}`, { timeoutMs: LOOKUP_TIMEOUT_MS });
      if (res.found !== false) cache.current.set(word, res);
      if (reqId.current === id) setView(viewFromResult(word, res));
    } catch (e) {
      if (reqId.current === id) setView({ kind: 'error', word, message: lookupErrorMessage(e instanceof ApiError ? e : null) });
    }
  };
  const closeSheet = () => { reqId.current += 1; setView(null); };

  const listen = async () => {
    if (!lookup) return;
    try {
      let wid = lookup.id;
      if (!wid) wid = (await api<{ id: string }>('/words/import', { method: 'POST', body: { headword: lookup.headword } })).id;
      const { source } = await playWordPronunciation(wid, lookup.headword, undefined, null);
      if (source === 'none') toast.show('Audio unavailable', 'error');
    } catch {
      if (!(await speakOnDevice(lookup.headword))) toast.show('Audio unavailable', 'error');
    }
  };

  const save = async () => {
    if (!lookup) return;
    setSaving(true);
    try {
      let wid = lookup.id;
      if (!wid) wid = (await api<{ id: string }>('/words/import', { method: 'POST', body: { headword: lookup.headword } })).id;
      await api(`/words/${wid}/save`, { method: 'POST' });
      qc.invalidateQueries({ queryKey: ['saved'] });
      toast.show('Saved to your words', 'success');
      closeSheet();
    } catch { toast.show('Could not save', 'error'); }
    finally { setSaving(false); }
  };

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      <View style={styles.header}>
        <Pressable testID="reader-back" onPress={() => router.back()} hitSlop={10}>
          <Icon name="chevron-left" size={28} color={colors.onSurface} />
        </Pressable>
        <AppText size={13} color={colors.muted}>Tap a word</AppText>
        <View style={{ width: 28 }} />
      </View>

      {q.isLoading || !a ? (
        <View style={{ padding: 24, gap: 12 }}>{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} height={18} />)}</View>
      ) : (
        <ScrollView contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + 32 }]} showsVerticalScrollIndicator={false}>
          <View style={styles.titleRow}>
            <CefrBadge level={a.level} small />
            <AppText size={12} color={colors.muted}>{a.minutes} min read</AppText>
          </View>
          <AppText variant="display" accessibilityRole="header" style={{ marginTop: 10 }}>{a.title}</AppText>
          <Text style={styles.article}>
            {a.body.split(/(\s+)/).map((tok, i) =>
              /\S/.test(tok) ? (
                <Text key={i} onPress={() => onWord(tok)} style={styles.word}>{tok}</Text>
              ) : (
                <Text key={i}>{tok}</Text>
              )
            )}
          </Text>

          {a.vocabulary?.length ? (
            <View style={styles.block} testID="reader-vocabulary">
              <AppText variant="overline" color={colors.onSurfaceTertiary}>Words from this text</AppText>
              {a.vocabulary.map((v) => (
                <Pressable key={v.headword} disabled={!v.word_id} onPress={() => v.word_id && router.push(`/word/${v.word_id}` as Href)}
                  accessibilityRole={v.word_id ? 'link' : undefined} style={styles.vocabRow}>
                  <AppText variant="bodyStrong" color={v.word_id ? colors.brand : colors.onSurface}>{v.headword}</AppText>
                  {v.note ? <AppText variant="body" color={colors.onSurfaceTertiary} style={{ flex: 1 }}>{v.note}</AppText> : null}
                </Pressable>
              ))}
            </View>
          ) : null}

          {a.key_expressions?.length ? (
            <View style={styles.block} testID="reader-expressions">
              <AppText variant="overline" color={colors.onSurfaceTertiary}>Useful expressions</AppText>
              {a.key_expressions.map((e) => <AppText key={e} variant="body">{`• ${e}`}</AppText>)}
            </View>
          ) : null}

          {questions.length ? (
            <View style={styles.block} testID="reader-questions">
              <AppText variant="overline" color={colors.onSurfaceTertiary}>Check your understanding</AppText>
              {questions.map((qq, qi) => {
                const r = result?.results[qi];
                return (
                  <View key={qi} style={{ gap: 6, marginTop: 8 }} testID={`reader-q-${qi}`}>
                    <AppText variant="bodyStrong">{`${qi + 1}. ${qq.question}`}</AppText>
                    {qq.options.map((opt, oi) => {
                      const sel = picked[qi] === oi;
                      const isAnswer = r && r.answer === oi;
                      const wrongPick = r && sel && !r.correct;
                      return (
                        <Pressable key={oi} testID={`reader-q-${qi}-${oi}`} disabled={!!result}
                          onPress={() => setPicked((p) => ({ ...p, [qi]: oi }))}
                          accessibilityRole="radio" accessibilityState={{ selected: sel, disabled: !!result }}
                          style={[styles.option, sel && styles.optionSel, isAnswer && styles.optionRight, wrongPick && styles.optionWrong]}>
                          <AppText variant="body" style={{ flex: 1 }}>{opt}</AppText>
                          {isAnswer ? <Icon name="check" size={18} color={colors.success} /> : null}
                          {wrongPick ? <Icon name="close" size={18} color={colors.warning} /> : null}
                        </Pressable>
                      );
                    })}
                    {r?.explanation ? <AppText variant="caption" color={colors.muted}>{r.explanation}</AppText> : null}
                  </View>
                );
              })}
              {result ? (
                <View style={{ gap: 8, marginTop: 12 }} accessibilityLiveRegion="polite">
                  <AppText variant="bodyStrong" testID="reader-score">{checkSummary(result)}</AppText>
                  <Button label="Try the questions again" variant="secondary" size="md"
                    onPress={() => { setResult(null); setPicked({}); }} testID="reader-retry" />
                </View>
              ) : (
                <Button label="Check answers" size="md" style={{ marginTop: 12 }} disabled={!ready} loading={checking}
                  onPress={check} testID="reader-check" />
              )}
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
                Reading is recorded in your progress. It does not change word mastery.
              </AppText>
            </View>
          ) : null}

          {result && wordsQ.data && (wordsQ.data.new.length || wordsQ.data.learning.length) ? (
            <View style={styles.block} testID="reader-followup">
              <AppText variant="overline" color={colors.onSurfaceTertiary}>Your words from this text</AppText>
              {[{ key: 'new', label: 'New to you', list: wordsQ.data.new },
                { key: 'learning', label: 'You are learning', list: wordsQ.data.learning }].map((g) => g.list.length ? (
                <View key={g.key} style={{ gap: 4 }}>
                  <AppText variant="caption" color={colors.muted}>{g.label}</AppText>
                  <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                    {g.list.map((w) => (
                      <Pressable key={w.id} onPress={() => router.push(`/word/${w.id}` as Href)} style={styles.wordChip}
                        accessibilityRole="link" testID={`reader-word-${w.id}`}>
                        <AppText variant="label">{w.headword}</AppText>
                      </Pressable>
                    ))}
                  </View>
                </View>
              ) : null)}
              {wordsQ.data.expressions?.length ? (
                <AppText variant="caption" color={colors.muted} testID="reader-expressions-found">
                  {`Expressions in this text: ${wordsQ.data.expressions.map((x) => x.headword).join(', ')}`}
                </AppText>
              ) : null}
              {wordsQ.data.known.length ? (
                <AppText variant="caption" color={colors.muted}>{`You already know ${wordsQ.data.known.length} ${wordsQ.data.known.length === 1 ? 'word' : 'words'} in this text.`}</AppText>
              ) : null}
              {wordsQ.data.practice_href ? (
                <Button label="Practise these words" icon="play" variant="secondary" size="md"
                  onPress={() => router.push(wordsQ.data!.practice_href as Href)} testID="reader-practise" />
              ) : null}
            </View>
          ) : null}
        </ScrollView>
      )}

      <Modal visible={!!view} transparent animationType="slide" onRequestClose={closeSheet}>
        <Pressable style={styles.backdrop} onPress={closeSheet} accessibilityRole="button" accessibilityLabel="Close" />
        <View style={[styles.sheet, { paddingBottom: insets.bottom + 20 }]} testID="reader-sheet">
          <View style={styles.handle} />
          {view?.kind === 'loading' ? (
            <View style={{ paddingVertical: 30, alignItems: 'center', gap: 10 }} accessibilityLiveRegion="polite" testID="reader-lookup-loading">
              <ActivityIndicator color={colors.brand} />
              <AppText variant="caption" color={colors.muted}>{`Looking up “${view.word}”…`}</AppText>
            </View>
          ) : lookup ? (
            <View testID="reader-lookup-found">
              <View style={styles.sheetHead}>
                <AppText variant="editorial" size={30}>{lookup.headword}</AppText>
                {lookup.cefr ? <CefrBadge level={lookup.cefr} /> : null}
              </View>
              {ipaLine(lookup) ? <AppText size={15} color={colors.muted} style={{ marginTop: 2 }}>{ipaLine(lookup)}</AppText> : null}
              <AppText size={17} style={{ marginTop: 12, lineHeight: 24 }}>{lookup.simple_definition}</AppText>
              {lookup.example ? <AppText size={14} color={colors.onSurfaceTertiary} style={{ marginTop: 8, fontStyle: 'italic' }}>“{lookup.example}”</AppText> : null}
              {sourceNote(lookup.source) ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }} testID="reader-lookup-source">{sourceNote(lookup.source)}</AppText>
              ) : null}
              <View style={styles.sheetActions}>
                <Button label="Listen" variant="secondary" icon="volume-high" style={{ flex: 1 }} onPress={listen} testID="reader-listen" />
                <Button label="Save word" icon="bookmark-outline" style={{ flex: 1 }} loading={saving} onPress={save} testID="reader-save" />
              </View>
            </View>
          ) : view?.kind === 'error' ? (
            <View style={{ paddingVertical: 20, alignItems: 'center', gap: 12 }} accessibilityLiveRegion="polite" testID="reader-lookup-error">
              <AppText size={16} color={colors.onSurfaceTertiary} style={{ textAlign: 'center' }}>{view.message}</AppText>
              <View style={{ flexDirection: 'row', gap: 12 }}>
                <Button label="Try again" size="md" onPress={() => onWord(view.word)} testID="reader-lookup-retry" />
                <Button label="Close" size="md" variant="secondary" onPress={closeSheet} />
              </View>
            </View>
          ) : view ? (
            <View style={{ paddingVertical: 24, alignItems: 'center' }} testID="reader-lookup-notfound">
              <AppText size={16} color={colors.muted} style={{ textAlign: 'center' }}>{`No definition found for “${view.word}”.`}</AppText>
            </View>
          ) : null}
        </View>
      </Modal>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: t.spacing.lg, paddingBottom: t.spacing.sm },
  body: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.sm },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  article: { fontFamily: fontFamily.regular, fontSize: 18, lineHeight: 31, color: t.colors.onSurface, marginTop: t.spacing.xl },
  word: { color: t.colors.onSurface },
  backdrop: { flex: 1, backgroundColor: 'rgba(26,26,24,0.4)' },
  sheet: { backgroundColor: t.colors.surfaceSecondary, borderTopLeftRadius: t.radius.lg, borderTopRightRadius: t.radius.lg, paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md },
  handle: { width: 40, height: 4, borderRadius: 2, backgroundColor: t.colors.borderStrong, alignSelf: 'center', marginBottom: t.spacing.lg },
  sheetHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  sheetActions: { flexDirection: 'row', gap: t.spacing.md, marginTop: t.spacing.xl },
  block: { marginTop: t.spacing.xl, paddingTop: t.spacing.lg, borderTopWidth: 1, borderTopColor: t.colors.divider, gap: 6 },
  wordChip: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border, minHeight: 40 },
  vocabRow: { flexDirection: 'row', gap: t.spacing.sm, alignItems: 'baseline', minHeight: 32 },
  option: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 44, paddingHorizontal: t.spacing.md,
    borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border },
  optionSel: { borderColor: t.colors.brand },
  optionRight: { borderColor: t.colors.success, backgroundColor: t.colors.successSoft },
  optionWrong: { borderColor: t.colors.warning, backgroundColor: t.colors.warningSoft },
}));
