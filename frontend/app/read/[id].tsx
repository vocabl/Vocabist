import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ipaLine } from '@/src/utils/pronunciation';
import { View, Pressable, Modal, ActivityIndicator, Text, type NativeScrollEvent, type NativeSyntheticEvent } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme, fontFamily } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { useAuth } from '@/src/auth/AuthContext';
import { api, ApiError } from '@/src/api/client';
import {
  LOOKUP_TIMEOUT_MS, contextNote, lookupErrorMessage, lookupPath, sourceNote, viewFromResult, type Lookup, type LookupView,
} from '@/src/utils/wordLookup';
import {
  addContext, articleParagraphs, contextsKey, readingKey, recordReading, scrollProgress,
  type ContextLog, type ReadingEntry, type ReadingLog, type Token,
} from '@/src/utils/reading';
import { storage } from '@/src/utils/storage';
import { playWordPronunciation, speakOnDevice } from '@/src/utils/audio';
import { answersReady, checkSummary, type ArticleQuestion, type CheckResult } from '@/src/utils/learning';
import { ScrollView } from '@/src/components/Scrollable';

type Article = {
  id: string; title: string; level: string; minutes: number; body: string; topic?: string;
  /** Reviewed extras (migration 021); answers stay on the server until checked. */
  questions?: ArticleQuestion[]; key_expressions?: string[];
  vocabulary?: { headword: string; note?: string; word_id?: string | null }[];
};
type ArticleWords = { new: ArticleWord[]; learning: ArticleWord[]; known: ArticleWord[]; expressions?: ArticleWord[]; practice_href: string | null };
type ArticleWord = { id: string; headword: string; status: 'new' | 'learning' | 'known'; saved: boolean; note?: string | null; entry_type?: string };

/** How often the reading position is written to this device while scrolling. */
const SAVE_EVERY_MS = 2000;

export default function ReadArticleRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <Reader key={String(id)} />;
}

function Reader() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { user } = useAuth();
  const uid = user?.user_id;
  const { id } = useLocalSearchParams<{ id: string }>();

  const q = useQuery({ queryKey: ['article', id], queryFn: () => api<{ article: Article }>(`/articles/${id}`) });
  const a = q.data?.article;
  const paragraphs = useMemo(() => articleParagraphs(a?.body ?? ''), [a?.body]);

  // ---- reading position (this device only) -------------------------------------------
  const scrollRef = useRef<any>(null);
  const openedAt = useRef(0);
  useEffect(() => { openedAt.current = Date.now(); }, [id]);
  const [minutesHere, setMinutesHere] = useState(0);   // measured when the answers are checked
  const pos = useRef<{ progress: number; offset: number; dirty: boolean }>({ progress: 0, offset: 0, dirty: false });
  const [saved, setSaved] = useState<ReadingEntry | null>(null);   // the stored position when the article opened
  const [restored, setRestored] = useState(false);
  const [progress, setProgress] = useState(0);
  useEffect(() => {
    let live = true;
    storage.getJSON<ReadingLog>(readingKey(uid)).then((log) => { if (live) setSaved((log ?? {})[String(id)] ?? null); }).catch(() => {});
    return () => { live = false; };
  }, [uid, id]);
  const persist = useCallback(async (extra: Partial<ReadingEntry> = {}, touchOnly = false) => {
    if (!a) return;
    pos.current.dirty = false;
    const log = await storage.getJSON<ReadingLog>(readingKey(uid)).catch(() => null);
    const base = { id: a.id, title: a.title, level: a.level, minutes: a.minutes };
    // Opening only marks it as recently opened; it never overwrites the stored position.
    const entry = touchOnly ? base
      : { ...base, progress: Math.max(pos.current.progress, extra.completed ? 1 : 0), offset: pos.current.offset, ...extra };
    await storage.setJSON(readingKey(uid), recordReading(log, entry)).catch(() => {});
  }, [a, uid]);
  // Opening counts as "recently opened"; scrolling updates the position every few seconds and on leave.
  useEffect(() => {
    if (!a) return undefined;
    persist({}, true);
    const t = setInterval(() => { if (pos.current.dirty) persist(); }, SAVE_EVERY_MS);
    return () => { clearInterval(t); if (pos.current.dirty) persist(); };
  }, [a, persist]);
  const onScroll = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const { contentOffset, contentSize, layoutMeasurement } = e.nativeEvent;
    const p = scrollProgress(contentOffset.y, contentSize.height, layoutMeasurement.height);
    pos.current = { progress: Math.max(pos.current.progress, p), offset: contentOffset.y, dirty: true };
    if (Math.abs(p - progress) > 0.02) setProgress(p);
  };
  const restore = () => {
    if (restored || !saved || saved.completed || saved.offset < 80) return;
    setRestored(true);
    pos.current = { progress: saved.progress, offset: saved.offset, dirty: false };
    requestAnimationFrame(() => scrollRef.current?.scrollTo?.({ y: saved.offset, animated: false }));
  };

  // ---- the word sheet. `view` is the one source of truth for it (null = closed) -------
  const [view, setView] = useState<LookupView | null>(null);
  const [selected, setSelected] = useState<{ index: number; sentence: string } | null>(null);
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
      setMinutesHere(openedAt.current ? Math.round((Date.now() - openedAt.current) / 60000) : 0);
      persist({ completed: true, progress: 1 });
      for (const k of ['articles', 'articles-recommended', 'progress-overview']) qc.invalidateQueries({ queryKey: [k] });
    } catch { toast.show('Could not check your answers. Please try again.', 'error'); }
    finally { setChecking(false); }
  };

  const cacheKey = (word: string, sentence: string) => `${word}|${sentence}`;
  const onWord = async (word: string, sentence: string, index?: number) => {
    if (view?.word === word && view.kind === 'loading') return;   // the same word is already loading
    if (index !== undefined) setSelected({ index, sentence });
    const id = ++reqId.current;
    const hit = cache.current.get(cacheKey(word, sentence));
    if (hit) { setView(viewFromResult(word, hit)); return; }
    setView({ kind: 'loading', word });
    try {
      const res = await api<Lookup>(lookupPath(word, sentence), { timeoutMs: LOOKUP_TIMEOUT_MS });
      if (res.found !== false && res.lookup_status !== 'unavailable') {
        cache.current.set(cacheKey(word, sentence), res);
      }
      if (reqId.current === id) setView(viewFromResult(word, res));
    } catch (e) {
      if (reqId.current === id) setView({ kind: 'error', word, message: lookupErrorMessage(e instanceof ApiError ? e : null) });
    }
  };
  const closeSheet = () => { reqId.current += 1; setView(null); setSelected(null); };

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
    if (!lookup || saving || lookup.saved) return;            // one save at a time; saved words stay saved
    setSaving(true);
    try {
      let wid = lookup.id;
      if (!wid) wid = (await api<{ id: string }>('/words/import', { method: 'POST', body: { headword: lookup.headword } })).id;
      await api(`/words/${wid}/save`, { method: 'POST' });
      // Only after the server confirmed it: the sheet, this visit's cache and the lists show it as saved.
      const updated: Lookup = { ...lookup, id: wid, saved: true };
      for (const [k, v] of cache.current) if (v.headword === lookup.headword) cache.current.set(k, { ...v, id: wid, saved: true });
      setView((v) => (v?.kind === 'found' && v.data.headword === lookup.headword ? { ...v, data: updated } : v));
      for (const k of ['saved', 'words', 'article-words']) qc.invalidateQueries({ queryKey: [k] });
      if (a && selected?.sentence) {
        const key = contextsKey(uid);
        const log = await storage.getJSON<ContextLog>(key).catch(() => null);
        await storage.setJSON(key, addContext(log, wid, { sentence: selected.sentence, source: 'reading', title: a.title, articleId: a.id })).catch(() => {});
      }
      toast.show('Saved to your words', 'success');
    } catch (e) {
      toast.show(e instanceof ApiError && e.network ? "You're offline. The word was not saved." : 'Could not save the word. Please try again.', 'error');
    } finally { setSaving(false); }
  };

  const header = (
    <View style={styles.header}>
      <Pressable testID="reader-back" onPress={() => router.back()} hitSlop={10} accessibilityRole="button" accessibilityLabel="Back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <AppText size={13} color={colors.muted}>Tap a word</AppText>
      <View style={{ width: 28 }} />
    </View>
  );

  if (q.isError && !a) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    const offline = q.error instanceof ApiError && q.error.network;
    return (
      <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
        {header}
        <EmptyState
          testID="reader-error"
          icon={notFound ? 'file-question-outline' : offline ? 'wifi-off' : 'alert-circle-outline'}
          title={notFound ? 'This article is not available' : offline ? "You're offline" : "Couldn't open the article"}
          description={notFound ? 'It may have been removed or is not published yet.' : 'Check your connection, then try again.'}
          action={notFound ? { label: 'All articles', onPress: () => router.replace('/read' as Href), testID: 'reader-all' }
            : { label: 'Try again', onPress: () => q.refetch(), testID: 'reader-retry-load' }}
        />
      </View>
    );
  }

  const resumed = restored && !!saved;

  return (
    <View style={[styles.container, { paddingTop: insets.top + 8 }]}>
      {header}
      {a ? (
        <View style={styles.track} accessible accessibilityRole="progressbar" accessibilityLabel={`${Math.round(progress * 100)} percent read`}
          testID="reader-progress">
          <View style={[styles.fill, { width: `${Math.round(progress * 100)}%` }]} />
        </View>
      ) : null}

      {q.isLoading || !a ? (
        <View style={{ padding: 24, gap: 12 }}>{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} height={18} />)}</View>
      ) : (
        // The reader keeps its own position (saved on this device), so it opts out of the global
        // reset: coming back from a word page or re-opening the article returns to the same place.
        <ScrollView ref={scrollRef} resetOnFocus={false} onScroll={onScroll} scrollEventThrottle={200}
          onContentSizeChange={restore}
          contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + 32 }]} showsVerticalScrollIndicator={false}>
          <View style={styles.titleRow}>
            <CefrBadge level={a.level} small />
            <AppText size={12} color={colors.muted}>{a.minutes} min read</AppText>
          </View>
          <AppText variant="display" accessibilityRole="header" style={{ marginTop: 10 }}>{a.title}</AppText>
          {resumed ? (
            <View style={styles.resumed} testID="reader-resumed">
              <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>Back where you stopped on this device.</AppText>
              <Pressable onPress={() => { scrollRef.current?.scrollTo?.({ y: 0, animated: true }); }} accessibilityRole="button" hitSlop={8}
                testID="reader-from-top">
                <AppText variant="label" color={colors.brand}>Start from the top</AppText>
              </Pressable>
            </View>
          ) : null}

          {paragraphs.map((p, pi) => (
            <Text key={pi} style={styles.article} testID={pi === 0 ? 'reader-body' : undefined}>
              {p.tokens.map((tok: Token, ti) => tok.kind === 'word' ? (
                <Text key={ti} suppressHighlighting
                  onPress={() => onWord(tok.key, p.sentences[tok.sentence] ?? '', tok.index)}
                  style={selected?.index === tok.index ? styles.selected : undefined}>{tok.text}</Text>
              ) : (
                <Text key={ti}>{tok.text}</Text>
              ))}
            </Text>
          ))}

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
                <View style={styles.done} accessibilityLiveRegion="polite" testID="reader-complete">
                  <AppText variant="overline" color={colors.brand}>Article finished</AppText>
                  <AppText variant="bodyStrong" testID="reader-score">{checkSummary(result)}</AppText>
                  {minutesHere >= 1 ? (
                    <AppText variant="caption" color={colors.muted}>{`Time on this page: about ${minutesHere} min`}</AppText>
                  ) : null}
                  <Button label="Try the questions again" variant="secondary" size="md"
                    onPress={() => { setResult(null); setPicked({}); }} testID="reader-retry" />
                </View>
              ) : (
                <Button label="Check answers" size="md" style={{ marginTop: 12 }} disabled={!ready} loading={checking}
                  onPress={check} testID="reader-check" />
              )}
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>
                Reading is recorded in your progress once per article. It does not change word mastery or your daily goal.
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
          <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingBottom: 8 }}>
          {view?.kind === 'loading' ? (
            <View style={{ paddingVertical: 30, alignItems: 'center', gap: 10 }} accessibilityLiveRegion="polite" testID="reader-lookup-loading">
              <ActivityIndicator color={colors.brand} />
              <AppText variant="caption" color={colors.muted}>{`Looking up “${view.word}”…`}</AppText>
            </View>
          ) : lookup ? (
            <View testID="reader-lookup-found">
              <View style={styles.sheetHead}>
                <AppText variant="editorial" size={30} style={{ flex: 1, flexShrink: 1 }}>{lookup.headword}</AppText>
                {lookup.cefr ? <CefrBadge level={lookup.cefr} /> : null}
                <Pressable onPress={closeSheet} hitSlop={10} accessibilityRole="button" accessibilityLabel="Close" testID="reader-sheet-close">
                  <Icon name="close" size={22} color={colors.muted} />
                </Pressable>
              </View>
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }} testID="reader-lookup-meta">
                {[lookup.part_of_speech, ipaLine(lookup), lookup.tapped ? `you tapped “${lookup.tapped}”` : null].filter(Boolean).join(' · ')}
              </AppText>
              {lookup.context_sense ? (
                <View style={styles.inSentence} testID="reader-lookup-context">
                  <AppText variant="caption" color={colors.muted}>{contextNote(lookup)}</AppText>
                  <AppText size={17} style={{ marginTop: 4, lineHeight: 24 }}>{lookup.context_sense.definition}</AppText>
                  <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>{`Main meaning: ${lookup.simple_definition}`}</AppText>
                </View>
              ) : (
                <>
                  {contextNote(lookup) ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 10 }} testID="reader-lookup-context">{contextNote(lookup)}</AppText> : null}
                  <AppText size={17} style={{ marginTop: contextNote(lookup) ? 4 : 12, lineHeight: 24 }}>{lookup.simple_definition}</AppText>
                </>
              )}
              {(lookup.context_sense?.example || lookup.example) ? (
                <AppText size={14} color={colors.onSurfaceTertiary} style={{ marginTop: 8, fontStyle: 'italic' }}>“{lookup.context_sense?.example || lookup.example}”</AppText>
              ) : null}
              {lookup.synonyms?.length ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }} testID="reader-lookup-synonyms">{`Similar: ${lookup.synonyms.join(', ')}`}</AppText>
              ) : null}
              {sourceNote(lookup.source) ? (
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }} testID="reader-lookup-source">{sourceNote(lookup.source)}</AppText>
              ) : null}
              <View style={styles.sheetActions}>
                <Button label="Listen" variant="secondary" icon="volume-high" style={{ flex: 1 }} onPress={listen} testID="reader-listen" />
                <Button label={lookup.saved ? 'Saved' : 'Save word'} icon={lookup.saved ? 'check' : 'bookmark-outline'} style={{ flex: 1 }}
                  loading={saving} disabled={!!lookup.saved} onPress={save} testID="reader-save"
                  accessibilityLabel={lookup.saved ? `${lookup.headword} is in your saved words` : `Save ${lookup.headword}`} />
              </View>
              {lookup.in_bank && lookup.id ? (
                <Pressable onPress={() => { const wid = lookup.id; closeSheet(); router.push(`/word/${wid}` as Href); }}
                  accessibilityRole="link" style={styles.fullEntry} testID="reader-open-word">
                  <AppText variant="label" color={colors.brand}>Open the full lesson</AppText>
                </Pressable>
              ) : null}
            </View>
          ) : view?.kind === 'error' ? (
            <View style={{ paddingVertical: 20, alignItems: 'center', gap: 12 }} accessibilityLiveRegion="polite" testID="reader-lookup-error">
              <AppText size={16} color={colors.onSurfaceTertiary} style={{ textAlign: 'center' }}>{view.message}</AppText>
              <View style={{ flexDirection: 'row', gap: 12 }}>
                <Button label="Try again" size="md" onPress={() => onWord(view.word, selected?.sentence ?? '')} testID="reader-lookup-retry" />
                <Button label="Close" size="md" variant="secondary" onPress={closeSheet} />
              </View>
            </View>
          ) : view ? (
            <View style={{ paddingVertical: 24, alignItems: 'center', gap: 12 }} testID="reader-lookup-notfound">
              <AppText size={16} color={colors.muted} style={{ textAlign: 'center' }}>{`No definition found for “${view.word}”.`}</AppText>
              <Button label="Close" size="md" variant="secondary" onPress={closeSheet} testID="reader-sheet-close" />
            </View>
          ) : null}
          </ScrollView>
        </View>
      </Modal>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: t.spacing.lg, paddingBottom: t.spacing.sm },
  track: { height: 3, backgroundColor: t.colors.divider },
  fill: { height: 3, backgroundColor: t.colors.accent },
  body: { paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.lg, width: '100%', maxWidth: 680, alignSelf: 'center' },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  resumed: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, marginTop: t.spacing.md, padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.brandTertiary },
  article: { fontFamily: fontFamily.regular, fontSize: 18, lineHeight: 32, color: t.colors.onSurface, marginTop: t.spacing.xl, letterSpacing: 0.1 },
  selected: { backgroundColor: t.stage.highlightBg, color: t.stage.highlightInk, borderRadius: 4 },
  backdrop: { flex: 1, backgroundColor: 'rgba(11,37,69,0.16)' },
  sheet: { backgroundColor: t.colors.surfaceSecondary, borderTopLeftRadius: 24, borderTopRightRadius: 24, paddingHorizontal: t.spacing.xl, paddingTop: t.spacing.md, maxHeight: '72%', ...t.shadow.lg },
  handle: { width: 40, height: 4, borderRadius: 2, backgroundColor: t.colors.borderStrong, alignSelf: 'center', marginBottom: t.spacing.lg },
  sheetHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  inSentence: { marginTop: 12, paddingLeft: t.spacing.md, borderLeftWidth: 3, borderLeftColor: t.colors.accent },
  sheetActions: { flexDirection: 'row', gap: t.spacing.md, marginTop: t.spacing.xl },
  fullEntry: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
  block: { marginTop: t.spacing.xxl, paddingTop: t.spacing.lg, borderTopWidth: 1, borderTopColor: t.colors.divider, gap: 6 },
  done: { gap: 8, marginTop: 12 },
  wordChip: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border, minHeight: 40 },
  vocabRow: { flexDirection: 'row', gap: t.spacing.sm, alignItems: 'baseline', minHeight: 32 },
  option: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: 44, paddingHorizontal: t.spacing.md,
    borderRadius: t.radius.sm, borderWidth: 1, borderColor: t.colors.border },
  optionSel: { borderColor: t.colors.brand },
  optionRight: { borderColor: t.colors.success, backgroundColor: t.colors.successSoft },
  optionWrong: { borderColor: t.colors.warning, backgroundColor: t.colors.warningSoft },
}));
