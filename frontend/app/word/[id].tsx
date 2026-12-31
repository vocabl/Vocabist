import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { regionalBlocks, type Regional } from '@/src/i18n/regional';
import { usePreferences } from '@/src/i18n/PreferencesProvider';
import { View, Pressable, ActivityIndicator, Keyboard, useWindowDimensions, type LayoutChangeEvent } from 'react-native';
import { useLocalSearchParams, useRouter, useFocusEffect, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { selectHaptic } from '@/src/utils/feedback';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { CefrBadge } from '@/src/components/CefrBadge';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { ProgressBar } from '@/src/components/ProgressBar';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { TranslatePanel } from '@/src/components/TranslatePanel';
import { UseItPanel } from '@/src/components/UseItPanel';
import { ExampleList } from '@/src/components/word/ExampleList';
import { LessonSection } from '@/src/components/word/LessonSection';
import { naturalUse } from '@/src/utils/learning';
import { ENTRY_LABEL, hasUsageBlock } from '@/src/utils/expressions';
import { VARIANT_LABEL } from '@/src/utils/paths';
import { PronunciationControls } from '@/src/components/word/PronunciationControls';
import { RelatedWordList, type WordRef } from '@/src/components/word/RelatedWordList';
import { api, ApiError } from '@/src/api/client';
import { ipaLine } from '@/src/utils/pronunciation';
import { useCapabilities } from '@/src/api/capabilities';
import { UNAVAILABLE_TEXT } from '@/src/utils/capabilities';
import { KeyboardAwareScrollView } from '@/src/components/Scrollable';
import { useAuth } from '@/src/auth/AuthContext';
import { storage } from '@/src/utils/storage';
import { contextsKey, type ContextLog, type WordContext } from '@/src/utils/reading';
import { highlightWord } from '@/src/utils/highlight';

type Meaning = { part_of_speech?: string; definition?: string; easy_definition?: string; detailed_definition?: string };
type Word = {
  id: string; headword: string; part_of_speech?: string | null; cefr?: string | null;
  phonetic?: string | null; phonetic_us?: string | null; phonetic_uk?: string | null;
  simple_definition?: string | null; easy_meaning?: string | null; detailed_definition?: string | null;
  usage_notes?: string | null; example?: string | null; mnemonic?: string | null; common_mistakes?: string | null;
  meanings?: Meaning[] | null; roots?: string[] | null; prefixes?: string[] | null; suffixes?: string[] | null;
  translations?: Record<string, string> | { language?: string; text?: string }[] | null;
  /** Content model fields (migration 021); most words do not have them yet. */
  collocations?: string[] | null; grammar_patterns?: string[] | null; register?: string | null;
  /** Phrasal verbs, idioms, expressions (migration 023). */
  entry_type?: string | null; literal_meaning?: string | null;
  regional_notes?: { variant: string; note: string }[] | null; dialogue?: { speaker: string; text: string }[] | null;
};
type Detail = {
  word: Word;
  graph: { synonyms?: WordRef[]; antonyms?: WordRef[]; related?: WordRef[]; confusing_words?: WordRef[] };
  exams: { slug: string; name: string }[];
  /** Regional English notes (backend/english_variants.py); absent for most words. */
  regional?: Regional;
  saved: boolean;
  progress: { status: string; mastery_score: number } | null;
  examples?: string[];
  family?: WordRef[];
  phrasal_grammar?: string | null;
  comparisons?: { id: string; title: string; headwords: string[] }[];
  /** M1.0 structured, provenance-tagged Word DNA profile. */
  word_dna?: {
    version: number;
    provenance: { source: string; status: string; etymology_status: string };
    validation?: { ok: boolean; publish_allowed: boolean; issues: string[] };
    completeness: { score: number; populated: number; total: number; missing: string[] };
    learning_stages?: { key: string; label: string; state: 'done' | 'ready' | 'locked'; action: string }[];
  };
  /** M1.3 unified FSRS-authoritative adaptive context for this word. */
  adaptive_context?: null | {
    fsrs_authoritative: boolean;
    word_id: string;
    review_status: {
      status: string;
      is_due: boolean;
      is_overdue: boolean;
      next_review_at: string | null;
      srs_stability?: number | null;
    };
    is_weak: boolean;
    weakness_reasons: string[];
    evidence_level: string;
    attempts_in_window: number;
    insufficient_data: boolean;
    confusion_pairs: { word_a_id: string; word_b_id: string; word_a: string; word_b: string; frequency: number; href: string; reason: string }[];
    recommended_action: null | {
      kind: string;
      category: 'scheduled_review' | 'supplementary_practice';
      title: string;
      reason: string;
      mode: string;
      href: string;
    };
  };
  /** M1.4 provenance-tagged exam relevance context. */
  exam_context?: {
    has_verified_tags: boolean;
    exams: { exam_slug: string; exam_name: string; relevance_score: number; provenance: string; verification_status: string }[];
  };
};
type Coach = { explanation: string; example: string; mnemonic: string };

export default function WordDetailRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  // Keyed by id so opening a related word starts with fresh audio/translation state.
  return <WordLesson key={String(id)} id={String(id)} />;
}

function WordLesson({ id }: { id: string }) {
  const styles = useStyles();
  const { colors, stage } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { height: viewportH } = useWindowDimensions();
  const go = (href: string) => router.push(href as Href);

  const q = useQuery({ queryKey: ['word', id], queryFn: () => api<Detail>(`/words/${id}`) });
  const { prefs } = usePreferences();
  const d = q.data;
  const w = d?.word;

  // Sentences this learner saved the word from (kept on this device, newest first).
  const { user } = useAuth();
  const [metIn, setMetIn] = useState<WordContext[]>([]);
  useFocusEffect(
    useCallback(() => {
      let live = true;
      storage.getJSON<ContextLog>(contextsKey(user?.user_id))
        .then((log) => { if (live) setMetIn((log ?? {})[String(id)] ?? []); })
        .catch(() => {});
      return () => { live = false; };
    }, [id, user?.user_id]),
  );

  // Refresh status/mastery when returning from a practice session; the server is
  // the only source of truth for progress.
  const firstFocus = useRef(true);
  useFocusEffect(
    useCallback(() => {
      if (firstFocus.current) { firstFocus.current = false; return; }
      qc.invalidateQueries({ queryKey: ['word', id] });
    }, [id, qc]),
  );

  // ---- save -----------------------------------------------------------------
  const [savedOverride, setSavedOverride] = useState<boolean | null>(null);
  const saved = savedOverride ?? !!d?.saved;
  const [saving, setSaving] = useState(false);
  const toggleSave = async () => {
    if (!d || saving) return;
    const next = !saved;
    setSavedOverride(next);
    setSaving(true);
    try {
      await api(`/words/${id}/save`, { method: next ? 'POST' : 'DELETE' });
      toast.show(next ? 'Saved to your words' : 'Removed from saved', next ? 'success' : 'info');
      qc.invalidateQueries({ queryKey: ['saved'] });
      qc.invalidateQueries({ queryKey: ['words'] });
      qc.invalidateQueries({ queryKey: ['discover-overview'] });
    } catch {
      setSavedOverride(!next);
      toast.show('Could not update. Please try again.', 'error');
    } finally {
      setSaving(false);
    }
  };

  // ---- "explain another way" (existing coach endpoint) ---------------------
  const [coach, setCoach] = useState<Coach | null>(null);
  const [coachLoading, setCoachLoading] = useState(false);
  const { unavailable } = useCapabilities();
  const coachOff = unavailable('ai_coach');
  const runCoach = async () => {
    setCoachLoading(true);
    try {
      const res = await api<{ content: Coach }>(`/words/${id}/ai-coach`, { method: 'POST' });
      setCoach(res.content);
    } catch (e) {
      if (e instanceof ApiError && e.status === 402) {
        toast.show(e.message, 'info');
        router.push('/paywall');
      } else {
        toast.show(e instanceof ApiError && e.network ? "You're offline."
          : e instanceof ApiError && e.status === 503 ? 'AI explanations are not available right now.'
            : 'Could not load an explanation right now.', 'error');
      }
    } finally {
      setCoachLoading(false);
    }
  };

  // ---- sticky practise bar: only until the inline practice section is visible
  // The practice section is last, so its top = content height - its height - bottom
  // padding (sizes are reported reliably on every platform; positions are not on web).
  const [practiceH, setPracticeH] = useState<number | null>(null);
  const [contentH, setContentH] = useState<number | null>(null);
  const [scrollViewportH, setScrollViewportH] = useState<number>(viewportH);
  const [stickyH, setStickyH] = useState<number>(76);
  const [scrollY, setScrollY] = useState(0);
  const [keyboardOpen, setKeyboardOpen] = useState(false);
  const [meaningHidden, setMeaningHidden] = useState(false);
  const [recallClue, setRecallClue] = useState(false);
  const [showRecallCheck, setShowRecallCheck] = useState(false);
  const [recallCheck, setRecallCheck] = useState<'recalled' | 'clue' | null>(null);
  const [extraMeaningsOpen, setExtraMeaningsOpen] = useState(false);
  const [dnaExpanded, setDnaExpanded] = useState(false);
  useEffect(() => {
    const showDid = Keyboard.addListener('keyboardDidShow', () => setKeyboardOpen(true));
    const hideDid = Keyboard.addListener('keyboardDidHide', () => setKeyboardOpen(false));
    const showWill = Keyboard.addListener('keyboardWillShow', () => setKeyboardOpen(true));
    const hideWill = Keyboard.addListener('keyboardWillHide', () => setKeyboardOpen(false));
    return () => { showDid.remove(); hideDid.remove(); showWill.remove(); hideWill.remove(); };
  }, []);

  // ---- derived lesson data (only what is stored) ----------------------------
  const lesson = useMemo(() => {
    if (!w) return null;
    const examples = (d?.examples?.length ? d.examples : w.example ? [w.example] : []).filter(Boolean);
    const extraMeanings = (w.meanings ?? []).filter(
      (m) => m?.definition && m.definition.trim().toLowerCase() !== (w.simple_definition ?? '').trim().toLowerCase(),
    );
    const syn = d?.graph.synonyms ?? [];
    const ant = d?.graph.antonyms ?? [];
    const conf = d?.graph.confusing_words ?? [];
    const shown = new Set([...syn, ...ant, ...conf].map((x) => x.headword.toLowerCase()));
    const familyKeys = new Set((d?.family ?? []).map((x) => x.headword.toLowerCase()));
    const related = (d?.graph.related ?? []).filter((x) => !shown.has(x.headword.toLowerCase()) && !familyKeys.has(x.headword.toLowerCase()));
    const parts: { label: string; value: string }[] = [];
    if (w.prefixes?.length) parts.push({ label: w.prefixes.length > 1 ? 'Prefixes' : 'Prefix', value: w.prefixes.join(', ') });
    if (w.roots?.length) parts.push({ label: w.roots.length > 1 ? 'Roots' : 'Root', value: w.roots.join(', ') });
    if (w.suffixes?.length) parts.push({ label: w.suffixes.length > 1 ? 'Suffixes' : 'Suffix', value: w.suffixes.join(', ') });
    const practiceIds = [w.id, ...[...syn, ...ant].map((x) => x.id).filter((x): x is string => !!x)]
      .filter((x, i, a) => a.indexOf(x) === i)
      .slice(0, 6);
    const stored = storedTranslations(w.translations);
    return { examples, extraMeanings, syn, ant, conf, related, parts, practiceIds, stored };
  }, [w, d]);

  const openRelated = (it: WordRef) =>
    it.id ? go(`/word/${it.id}`) : go(`/(tabs)/discover?q=${encodeURIComponent(it.headword)}&t=${Date.now()}`);

  const back = () => (router.canGoBack() ? router.back() : router.replace('/(tabs)/discover'));
  const scrolledPastHero = !!w && scrollY > 120;

  const topBar = (
    <View
      style={[
        styles.topBar,
        w ? { backgroundColor: scrolledPastHero ? colors.surface : stage.wordBg } : null,
        scrolledPastHero ? { borderBottomWidth: 1, borderBottomColor: colors.divider } : null,
        { paddingTop: insets.top + 4 },
      ]}
    >
      <Pressable testID="word-back-button" onPress={back} hitSlop={8} accessibilityRole="button" accessibilityLabel="Back" style={styles.iconBtn}>
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      {scrolledPastHero && w ? (
        <AppText variant="bodyStrong" family="display" numberOfLines={1} style={styles.topBarTitle}>
          {w.headword}
        </AppText>
      ) : (
        <View style={{ flex: 1 }} />
      )}
      {w ? (
        <Pressable
          testID="word-save-button"
          onPress={toggleSave}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityState={{ selected: saved, busy: saving }}
          accessibilityLabel={saved ? `Remove ${w.headword} from saved words` : `Save ${w.headword}`}
          style={styles.iconBtn}
        >
          <Icon name={saved ? 'bookmark' : 'bookmark-outline'} size={26} color={saved ? colors.brand : colors.onSurface} />
        </Pressable>
      ) : null}
    </View>
  );

  if (q.isLoading) {
    return (
      <View style={styles.container}>
        {topBar}
        <View style={styles.loading} accessibilityLabel="Loading word">
          <Skeleton width={200} height={44} /><Skeleton width={150} height={18} /><Skeleton width={110} height={44} rounded={22} />
          <Skeleton height={20} style={{ marginTop: 24 }} /><Skeleton height={20} width="80%" /><Skeleton height={72} rounded={12} style={{ marginTop: 16 }} />
        </View>
      </View>
    );
  }

  if (q.isError || !w || !lesson) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    const offline = q.error instanceof ApiError && q.error.network;
    return (
      <View style={styles.container}>
        {topBar}
        <EmptyState
          testID="word-error"
          icon={notFound ? 'book-remove-outline' : offline ? 'wifi-off' : 'alert-circle-outline'}
          title={notFound ? "This word isn't available" : offline ? "You're offline" : "Couldn't load this word"}
          description={notFound ? 'It may have been removed from the library.' : 'Check your connection and try again.'}
          action={notFound ? { label: 'Back to Discover', onPress: () => router.replace('/(tabs)/discover') } : { label: 'Try again', onPress: () => q.refetch(), testID: 'word-retry' }}
        />
      </View>
    );
  }

  const status = d?.progress?.status;
  const mastery = d?.progress ? Math.round(d.progress.mastery_score) : null;
  const ipa = ipaLine(w);
  const startPractice = () => go(`/session?source=word&ref=${w.id}`);
  const bottomPad = insets.bottom + 104;
  const practiceTop = practiceH !== null && contentH !== null ? contentH - bottomPad - practiceH : null;
  // Shown until the inline practice section scrolls into view above the sticky bar (or while its position is unknown).
  const showSticky = !keyboardOpen && (practiceTop === null || scrollY + scrollViewportH - stickyH - 12 < practiceTop);
  const hasRemember = !!(w.mnemonic || w.common_mistakes);
  const hasRelated = lesson.syn.length + lesson.ant.length + lesson.conf.length + lesson.related.length > 0;
  const hasFamily = (d?.family?.length ?? 0) > 0 || lesson.parts.length > 0;
  const natural = naturalUse(w);

  const themeColors = colors;

  return (
    <View style={styles.container}>
      {topBar}
      <KeyboardAwareScrollView
        bottomOffset={24}
        keyboardShouldPersistTaps="handled"
        onLayout={(e: LayoutChangeEvent) => setScrollViewportH(e.nativeEvent.layout.height)}
        onScroll={(e) => setScrollY(e.nativeEvent.contentOffset.y)}
        onContentSizeChange={(_w, h) => setContentH(h)}
        scrollEventThrottle={32}
        contentContainerStyle={[styles.body, { paddingBottom: bottomPad }]}
        showsVerticalScrollIndicator={false}
      >
        {/* A. Color-Blocked Word Stage (vocabulary-first hero, zero generic white box) */}
        <View style={[styles.heroCard, { backgroundColor: stage.wordBg, borderBottomColor: stage.wordBorder }]} testID="word-intro">
          <AppText weight="bold" family="display" size={48} color={stage.wordInk} style={styles.headword} accessibilityRole="header" testID="word-headword">
            {w.headword}
          </AppText>
          <View style={styles.metaRow}>
            {ipa ? (
              <View style={[styles.ipaPill, { backgroundColor: colors.surface, borderColor: stage.wordBorder }]}>
                <AppText variant="label" color={stage.wordInk}>{ipa}</AppText>
              </View>
            ) : null}
            {w.part_of_speech ? <AppText variant="bodyStrong" color={stage.wordMuted} style={{ fontStyle: 'italic' }}>{w.part_of_speech}</AppText> : null}
            {w.cefr ? <CefrBadge level={w.cefr} /> : null}
            {natural?.register ? (
              <View style={[styles.registerChip, { backgroundColor: stage.highlightBg }]}>
                <AppText variant="caption" weight="semibold" color={stage.highlightInk}>{natural.register.label}</AppText>
              </View>
            ) : null}
          </View>
          <View style={{ marginTop: 16 }}>
            <PronunciationControls wordId={w.id} headword={w.headword} />
          </View>
          {status && mastery !== null ? (
            <View style={styles.status} testID="word-status" accessible accessibilityLabel={`${friendlyStatus(status)}, ${mastery} percent mastery`}>
              <View style={styles.statusHead}>
                <AppText variant="label" color={stage.wordInk}>{friendlyStatus(status)}</AppText>
                <AppText variant="caption" weight="semibold" color={status.toUpperCase() === 'MASTERED' ? colors.success : colors.brand}>{mastery}% mastery</AppText>
              </View>
              <ProgressBar value={mastery / 100} height={8} color={status.toUpperCase() === 'MASTERED' ? colors.success : colors.brand} />
            </View>
          ) : null}
        </View>

        {/* B. Meaning (with optional interactive 2-step recall challenge) */}
        <LessonSection
          title="Meaning"
          testID="section-meaning"
          style={{ borderTopWidth: 0, marginTop: 8, paddingTop: 12 }}
          rightAction={(
            <Pressable
              testID="word-self-test-toggle"
              onPress={() => {
                selectHaptic();
                setMeaningHidden((v) => {
                  const next = !v;
                  if (next) {
                    setRecallClue(false);
                    setShowRecallCheck(false);
                    setRecallCheck(null);
                  }
                  return next;
                });
              }}
              accessibilityRole="button"
              accessibilityLabel={meaningHidden ? 'Show meaning' : 'Hide meaning to test recall'}
              style={({ pressed }) => [styles.recallToggle, pressed && { opacity: 0.78 }]}
            >
              <Icon name={meaningHidden ? 'eye-outline' : 'eye-off-outline'} size={15} color={themeColors.brand} />
              <AppText variant="caption" weight="semibold" color={themeColors.brand}>
                {meaningHidden ? 'Show meaning' : 'Test recall'}
              </AppText>
            </Pressable>
          )}
        >
          {meaningHidden ? (
            <View style={[styles.revealBox, { backgroundColor: stage.wordBg, borderColor: stage.wordBorder }]}>
              <Icon name="gesture-tap" size={24} color={themeColors.brand} />
              <AppText variant="bodyStrong" color={stage.wordInk} style={{ marginTop: 6, textAlign: 'center' }}>
                What does “{w.headword}” mean?
              </AppText>
              <AppText variant="caption" color={stage.wordMuted} style={{ marginTop: 2, textAlign: 'center' }}>
                Picture the meaning in your own words before peeking
              </AppText>

              {recallClue && (w.mnemonic || lesson.examples[0]) ? (
                <View style={[styles.clueCard, { backgroundColor: colors.surface, borderColor: stage.wordBorder }]} testID="word-recall-clue-card">
                  <AppText variant="overline" color={colors.accent}>
                    {w.mnemonic ? 'Memory clue' : 'Context clue'}
                  </AppText>
                  <AppText variant="body" color={colors.onSurface} style={{ marginTop: 2, lineHeight: 21 }}>
                    {w.mnemonic
                      ? w.mnemonic
                      : highlightWord(lesson.examples[0], w.headword)
                          .map((seg) => (seg.match ? '______' : seg.text))
                          .join('')}
                  </AppText>
                </View>
              ) : null}

              <View style={styles.recallActions}>
                {(w.mnemonic || lesson.examples[0]) && !recallClue ? (
                  <Pressable
                    testID="word-recall-clue"
                    onPress={() => { selectHaptic(); setRecallClue(true); }}
                    accessibilityRole="button"
                    accessibilityLabel="Show clue"
                    style={({ pressed }) => [styles.clueBtn, { backgroundColor: colors.surface, borderColor: stage.wordBorder }, pressed && { opacity: 0.8 }]}
                  >
                    <Icon name="lightbulb-outline" size={16} color={colors.accent} />
                    <AppText variant="caption" weight="semibold" color={colors.onSurface}>Show clue</AppText>
                  </Pressable>
                ) : null}
                <Pressable
                  testID="word-meaning-reveal"
                  onPress={() => {
                    selectHaptic();
                    setMeaningHidden(false);
                    setShowRecallCheck(true);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel="Tap to reveal meaning"
                  style={({ pressed }) => [styles.revealBtn, { backgroundColor: colors.brand }, pressed && { opacity: 0.88 }]}
                >
                  <AppText variant="caption" weight="semibold" color={colors.onBrand}>Reveal meaning</AppText>
                </Pressable>
              </View>
            </View>
          ) : (
            <>
              {w.simple_definition ? <AppText size={20} style={styles.definition}>{w.simple_definition}</AppText> : null}
              {w.easy_meaning && w.easy_meaning.toLowerCase() !== (w.simple_definition ?? '').toLowerCase() ? (
                <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 8 }}>
                  <AppText variant="body" weight="medium" color={colors.onSurfaceTertiary}>In simple words: </AppText>
                  {w.easy_meaning}
                </AppText>
              ) : null}
              {w.detailed_definition && w.detailed_definition.toLowerCase() !== (w.simple_definition ?? '').toLowerCase() ? (
                <AppText variant="body" color={colors.muted} style={{ marginTop: 10, lineHeight: 22 }}>{w.detailed_definition}</AppText>
              ) : null}
              {showRecallCheck ? (
                <View style={[styles.recallCheckBox, { backgroundColor: colors.brandTertiary }]} testID="word-recall-check">
                  <AppText variant="caption" weight="semibold" color={colors.onSurface}>
                    {recallCheck === 'recalled'
                      ? 'Nice recall! A quick practice session locks this into long-term memory.'
                      : recallCheck === 'clue'
                        ? 'Good catch — read the examples below to anchor it.'
                        : 'How did your recall go?'}
                  </AppText>
                  {!recallCheck ? (
                    <View style={styles.recallCheckRow}>
                      <Pressable
                        testID="word-recall-got-it"
                        onPress={() => { selectHaptic(); setRecallCheck('recalled'); }}
                        accessibilityRole="button"
                        style={({ pressed }) => [styles.recallCheckChip, { backgroundColor: colors.successSoft }, pressed && { opacity: 0.8 }]}
                      >
                        <Icon name="check" size={14} color={colors.success} />
                        <AppText variant="caption" weight="semibold" color={colors.success}>Recalled cleanly</AppText>
                      </Pressable>
                      <Pressable
                        testID="word-recall-needed-look"
                        onPress={() => { selectHaptic(); setRecallCheck('clue'); }}
                        accessibilityRole="button"
                        style={({ pressed }) => [styles.recallCheckChip, { backgroundColor: colors.surface }, pressed && { opacity: 0.8 }]}
                      >
                        <Icon name="refresh" size={14} color={colors.brand} />
                        <AppText variant="caption" weight="semibold" color={colors.brand}>Needed a look</AppText>
                      </Pressable>
                    </View>
                  ) : null}
                </View>
              ) : null}
            </>
          )}

          {d?.word_dna ? (
            <View style={{ marginTop: 18, paddingTop: 14, borderTopWidth: 1, borderTopColor: colors.divider, gap: 8 }} testID="word-dna-summary">
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                <AppText variant="caption" color={colors.muted} style={{ flex: 1 }}>
                  {`${friendlyProvenance(d.word_dna.provenance.source)} · ${d.word_dna.completeness.populated} of ${d.word_dna.completeness.total} guide details`}
                </AppText>
                <AppText variant="caption" weight="semibold" color={colors.brand}>
                  {guideQualityLabel(d.word_dna.completeness.score)}
                </AppText>
              </View>
              {d.word_dna.provenance.etymology_status === 'blocked_unverified' ? (
                <AppText variant="caption" color={colors.muted} testID="word-dna-etymology-status">
                  Word origin will appear once verified by an editor.
                </AppText>
              ) : null}
              {d.word_dna.learning_stages && d.word_dna.learning_stages.length > 0 ? (
                <>
                  <Pressable
                    onPress={() => { selectHaptic(); setDnaExpanded((v) => !v); }}
                    accessibilityRole="button"
                    style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 4 }}
                  >
                    <AppText variant="caption" weight="semibold" color={colors.brand}>
                      {dnaExpanded ? 'Hide learning steps' : `See ${d.word_dna.learning_stages.length} learning steps`}
                    </AppText>
                    <Icon name={dnaExpanded ? 'chevron-up' : 'chevron-down'} size={18} color={colors.brand} />
                  </Pressable>
                  {dnaExpanded ? (
                    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 2 }} testID="word-learning-path">
                      {d.word_dna.learning_stages.map((st) => (
                        <Pressable
                          key={st.key}
                          onPress={st.action === 'practice' || st.action === 'review' ? startPractice : undefined}
                          accessibilityRole={st.action === 'practice' || st.action === 'review' ? 'button' : 'text'}
                          accessibilityLabel={`${st.label}: ${st.state}`}
                          testID={`word-stage-${st.key}`}
                          style={{
                            paddingHorizontal: 10,
                            paddingVertical: 5,
                            borderRadius: 999,
                            backgroundColor: st.state === 'done' ? colors.successSoft : st.state === 'ready' ? colors.brandTertiary : colors.surfaceTertiary,
                          }}
                        >
                          <AppText variant="caption" weight="semibold" color={st.state === 'done' ? colors.success : (st.state === 'ready' ? colors.onBrandTertiary : colors.muted)}>
                            {`${st.state === 'done' ? '✓ ' : ''}${st.label}`}
                          </AppText>
                        </Pressable>
                      ))}
                    </View>
                  ) : null}
                </>
              ) : null}
            </View>
          ) : null}

          {d?.adaptive_context ? (
            <View
              style={{
                marginTop: 14,
                flexDirection: 'row',
                gap: 10,
                padding: 12,
                borderRadius: 14,
                backgroundColor: colors.surfaceTertiary,
              }}
              testID="word-adaptive-context"
            >
              <View
                style={{
                  width: 3.5,
                  alignSelf: 'stretch',
                  borderRadius: 2,
                  backgroundColor: d.adaptive_context.is_weak ? colors.warning : colors.brand,
                }}
              />
              <View style={{ flex: 1, gap: 6 }}>
                <AppText variant="caption" color={colors.onSurfaceTertiary}>
                  {d.adaptive_context.review_status.is_due
                    ? (d.adaptive_context.review_status.is_overdue
                      ? 'Overdue — ready for a quick refresh'
                      : 'Ready for your next review')
                    : (d.adaptive_context.review_status.next_review_at
                      ? 'Scheduled to keep it fresh in memory'
                      : friendlyStatus(d.adaptive_context.review_status.status) || 'Not started yet')}
                </AppText>
                {d.adaptive_context.is_weak ? (
                  <AppText variant="caption" color={colors.onSurface} testID="word-adaptive-weakness">
                    {`Worth a closer look: ${d.adaptive_context.weakness_reasons.join(' · ')}`}
                  </AppText>
                ) : null}
                {d.adaptive_context.confusion_pairs.length > 0 ? (
                  <AppText variant="caption" color={colors.onSurface} testID="word-adaptive-confusion">
                    {d.adaptive_context.confusion_pairs[0].reason}
                  </AppText>
                ) : null}
                {d.adaptive_context.recommended_action ? (
                  <Pressable
                    onPress={() => router.push(d.adaptive_context!.recommended_action!.href as any)}
                    accessibilityRole="button"
                    accessibilityLabel={d.adaptive_context.recommended_action.title}
                    testID="word-adaptive-action"
                    style={({ pressed }) => [{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingTop: 4 }, pressed && { opacity: 0.75 }]}
                  >
                    <View style={{ flex: 1 }}>
                      <AppText variant="bodyStrong" color={colors.brand}>
                        {`${d.adaptive_context.recommended_action.category === 'scheduled_review' ? 'Next review' : 'Extra practice'}: ${d.adaptive_context.recommended_action.title}`}
                      </AppText>
                      <AppText variant="caption" color={colors.muted}>
                        {d.adaptive_context.recommended_action.reason}
                      </AppText>
                    </View>
                    <Icon name="chevron-right" size={18} color={colors.brand} />
                  </Pressable>
                ) : null}
              </View>
            </View>
          ) : null}

          {d?.exam_context && d.exam_context.exams.length > 0 ? (
            <View style={{ marginTop: 10, flexDirection: 'row', flexWrap: 'wrap', gap: 6 }} testID="word-exam-context">
              {d.exam_context.exams.map((ex) => (
                <Pressable
                  key={ex.exam_slug}
                  onPress={() => router.push(`/exam/${ex.exam_slug}` as any)}
                  accessibilityRole="button"
                  accessibilityLabel={`${ex.exam_name} exam word list`}
                  style={{
                    paddingHorizontal: 10,
                    paddingVertical: 4,
                    borderRadius: 999,
                    backgroundColor: colors.surfaceTertiary,
                  }}
                >
                  <AppText variant="caption" color={colors.onSurfaceTertiary}>
                    {ex.verification_status === 'verified' ? `${ex.exam_name} · Verified` : ex.exam_name}
                  </AppText>
                </Pressable>
              ))}
            </View>
          ) : null}

          {lesson.extraMeanings.length ? (
            <View style={{ marginTop: 16, gap: 10 }} testID="more-meanings">
              <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
                <AppText variant="overline" color={colors.onSurfaceTertiary}>
                  {`Other meanings (${lesson.extraMeanings.length})`}
                </AppText>
                {lesson.extraMeanings.length > 1 ? (
                  <Pressable
                    onPress={() => { selectHaptic(); setExtraMeaningsOpen((v) => !v); }}
                    accessibilityRole="button"
                    style={{ flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 2 }}
                  >
                    <AppText variant="caption" weight="semibold" color={colors.brand}>
                      {extraMeaningsOpen ? 'Show less' : `Show all ${lesson.extraMeanings.length}`}
                    </AppText>
                    <Icon name={extraMeaningsOpen ? 'chevron-up' : 'chevron-down'} size={15} color={colors.brand} />
                  </Pressable>
                ) : null}
              </View>
              {(extraMeaningsOpen ? lesson.extraMeanings : lesson.extraMeanings.slice(0, 1)).map((m, i) => (
                <View key={i} style={styles.meaningRow}>
                  <AppText variant="label" color={colors.muted}>{i + 2}.</AppText>
                  <AppText variant="body" style={{ flex: 1, lineHeight: 22 }}>
                    {m.part_of_speech ? <AppText variant="body" color={colors.muted} style={{ fontStyle: 'italic' }}>{m.part_of_speech} · </AppText> : null}
                    {m.definition}
                  </AppText>
                </View>
              ))}
            </View>
          ) : null}
          {w.usage_notes ? (
            <View style={styles.note} testID="usage-notes">
              <AppText variant="overline" color={colors.onSurfaceTertiary}>How it's used</AppText>
              <AppText variant="body" style={{ marginTop: 4, lineHeight: 22 }}>{w.usage_notes}</AppText>
            </View>
          ) : null}
        </LessonSection>

        {/* C. Examples */}
        {regionalBlocks(d?.regional, prefs.english_variant).length ? (
          <LessonSection title="Regional English" hint="Both are correct; usage differs by region" testID="section-regional">
            {regionalBlocks(d?.regional, prefs.english_variant).map((b, bi) => (
              <View key={bi} style={{ marginBottom: 12 }} testID={`regional-${b.kind}`}>
                <AppText variant="label">{b.title}</AppText>
                {b.lines.map((l) => (
                  <AppText key={l.region} variant="body" color={l.isYours ? colors.brand : colors.onSurface} style={{ marginTop: 4 }}>
                    {l.label}: <AppText variant="bodyStrong" color={l.isYours ? colors.brand : colors.onSurface}>{l.form}</AppText>{l.isYours ? ' (your English)' : ''}
                  </AppText>
                ))}
                {b.note ? <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>{b.note}</AppText> : null}
              </View>
            ))}
          </LessonSection>
        ) : null}
        {metIn.length ? (
          <LessonSection title="Where you met it" hint="Sentences you saved this word from, on this device" testID="section-met-in">
            {metIn.map((c) => (
              <Pressable key={c.at} disabled={!c.articleId} onPress={() => c.articleId && router.push(`/read/${c.articleId}` as Href)}
                accessibilityRole={c.articleId ? 'link' : undefined} style={styles.metIn} testID="met-in-context">
                <AppText variant="body" style={{ fontStyle: 'italic' }}>{`“${c.sentence}”`}</AppText>
                {c.title ? <AppText variant="caption" color={c.articleId ? colors.brand : colors.muted}>{c.title}</AppText> : null}
              </Pressable>
            ))}
          </LessonSection>
        ) : null}

        {lesson.examples.length ? (
          <LessonSection title="Examples" hint="See how the word is used in real sentences" testID="section-examples">
            <ExampleList wordId={w.id} headword={w.headword} examples={lesson.examples} />
          </LessonSection>
        ) : null}

        {/* C1. How an expression is used (phrasal grammar, literal meaning, dialogue, regional notes) */}
        {hasUsageBlock(w, d?.phrasal_grammar) ? (
          <LessonSection title="How it's used" hint={w.entry_type ? ENTRY_LABEL[w.entry_type] : undefined} testID="section-usage">
            {d?.phrasal_grammar ? <AppText variant="body" testID="usage-grammar">{d.phrasal_grammar}</AppText> : null}
            {w.literal_meaning ? (
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 6 }}>{w.literal_meaning}</AppText>
            ) : null}
            {w.dialogue?.length ? (
              <View style={{ gap: 4, marginTop: 10 }} testID="usage-dialogue">
                {w.dialogue.map((l, i) => (
                  <AppText key={i} variant="body"><AppText variant="bodyStrong">{`${l.speaker}: `}</AppText>{l.text}</AppText>
                ))}
              </View>
            ) : null}
            {w.regional_notes?.map((r) => (
              <AppText key={r.variant + r.note} variant="caption" color={colors.muted} style={{ marginTop: 6 }}>
                {`${VARIANT_LABEL[r.variant] ?? r.variant}: ${r.note}`}
              </AppText>
            ))}
          </LessonSection>
        ) : null}

        {/* C2. Use it naturally: stored collocations, grammar patterns and register only */}
        {natural ? (
          <LessonSection title="Use it naturally" hint="Words it often goes with, and where it fits" testID="section-natural">
            {natural.collocations.length ? (
              <View style={{ gap: 8 }} testID="natural-collocations">
                <AppText variant="overline" color={colors.onSurfaceTertiary}>Common word partners</AppText>
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                  {natural.collocations.map((c) => (
                    <View
                      key={c}
                      style={{
                        paddingHorizontal: 12,
                        paddingVertical: 6,
                        borderRadius: 999,
                        backgroundColor: colors.brandTertiary,
                        borderWidth: 1,
                        borderColor: stage.wordBorder,
                      }}
                    >
                      <AppText variant="caption" weight="semibold" color={colors.onBrandTertiary}>{c}</AppText>
                    </View>
                  ))}
                </View>
              </View>
            ) : null}
            {natural.patterns.length ? (
              <View style={{ gap: 6, marginTop: natural.collocations.length ? 12 : 0 }} testID="natural-patterns">
                <AppText variant="overline" color={colors.onSurfaceTertiary}>Grammar patterns</AppText>
                {natural.patterns.map((p) => (
                  <AppText key={p} variant="body" style={{ lineHeight: 22 }}>{`• ${p}`}</AppText>
                ))}
              </View>
            ) : null}
            {natural.register ? (
              <View style={{ marginTop: natural.collocations.length || natural.patterns.length ? 12 : 0 }} testID="natural-register">
                <AppText variant="overline" color={colors.onSurfaceTertiary}>{`Style: ${natural.register.label}`}</AppText>
                <AppText variant="body" style={{ marginTop: 2, lineHeight: 22 }}>{natural.register.text}</AppText>
              </View>
            ) : null}
            {natural.canPractiseCollocation ? (
              <Pressable onPress={() => go(`/session?source=word&ref=${encodeURIComponent(w.id)}&mode=collocation`)}
                accessibilityRole="button" accessibilityLabel={`Practise word partners for ${w.headword}`}
                style={styles.textAction} testID="natural-practise">
                <Icon name="puzzle-outline" size={18} color={colors.brand} />
                <AppText variant="label" color={colors.brand}>Practise word partners</AppText>
              </Pressable>
            ) : null}
          </LessonSection>
        ) : null}

        {/* D. Translation */}
        <LessonSection title="In your language" testID="section-translation">
          {lesson.stored.length ? (
            <View style={{ gap: 6, marginBottom: 12 }}>
              {lesson.stored.map((t) => (
                <View key={t.lang} style={styles.storedRow}>
                  <AppText variant="overline" color={colors.onSurfaceTertiary} style={{ minWidth: 36 }}>{t.lang.toUpperCase()}</AppText>
                  <AppText variant="body" style={{ flex: 1 }}>{t.text}</AppText>
                </View>
              ))}
            </View>
          ) : null}
          <TranslatePanel definition={w.simple_definition ?? undefined} example={lesson.examples[0]} />
        </LessonSection>

        {/* Remember it (stored hooks; "explain another way" is always offered) */}
        {(
          <LessonSection title="Remember it" testID="section-remember">
            {w.mnemonic ? (
              <View style={styles.tip}>
                <Icon name="lightbulb-outline" size={20} color={colors.warning} />
                <View style={{ flex: 1 }}>
                  <AppText variant="overline" color={colors.onSurfaceTertiary}>Memory hook</AppText>
                  <AppText variant="body" style={{ marginTop: 2, lineHeight: 22 }}>{w.mnemonic}</AppText>
                </View>
              </View>
            ) : null}
            {w.common_mistakes ? (
              <View style={[styles.tip, w.mnemonic ? { marginTop: 14 } : null]}>
                <Icon name="alert-circle-outline" size={20} color={colors.error} />
                <View style={{ flex: 1 }}>
                  <AppText variant="overline" color={colors.onSurfaceTertiary}>Watch out</AppText>
                  <AppText variant="body" style={{ marginTop: 2, lineHeight: 22 }}>{w.common_mistakes}</AppText>
                </View>
              </View>
            ) : null}
            {coach ? (
              <View style={styles.coach} testID="coach-result">
                <AppText variant="overline" color={colors.onSurfaceTertiary}>Another explanation</AppText>
                <AppText variant="body" style={{ marginTop: 4, lineHeight: 22 }}>{coach.explanation}</AppText>
                {coach.example ? <AppText variant="body" color={colors.onSurfaceTertiary} style={{ marginTop: 8, lineHeight: 22 }}>{coach.example}</AppText> : null}
                {coach.mnemonic ? (
                  <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>Memory tip: {coach.mnemonic}</AppText>
                ) : null}
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 8 }}>Generated to help you learn; check with a dictionary if unsure.</AppText>
              </View>
            ) : coachOff ? (
              <AppText variant="caption" color={colors.muted} style={[{ marginTop: 10 }]} testID="ai-coach-unavailable">
                {UNAVAILABLE_TEXT.ai_coach}
              </AppText>
            ) : (
              <Pressable
                testID="ai-coach-button"
                onPress={runCoach}
                disabled={coachLoading}
                accessibilityRole="button"
                accessibilityState={{ busy: coachLoading }}
                style={({ pressed }) => [styles.textAction, hasRemember && { marginTop: 10 }, pressed && { opacity: 0.6 }]}
              >
                {coachLoading ? <ActivityIndicator size="small" color={colors.brand} /> : null}
                <AppText variant="label" color={colors.brand}>{coachLoading ? 'Preparing an explanation…' : 'Explain it another way'}</AppText>
              </Pressable>
            )}
          </LessonSection>
        )}

        {/* E. Related vocabulary */}
        {hasRelated ? (
          <LessonSection title="Related words" testID="section-related">
            <RelatedWordList label="Similar meaning" kind="synonym" items={lesson.syn} onOpen={openRelated} testID="synonyms" />
            <RelatedWordList label="Opposite meaning" kind="antonym" items={lesson.ant} onOpen={openRelated} testID="antonyms" />
            <RelatedWordList label="Often confused with" kind="often confused with" items={lesson.conf} onOpen={openRelated} testID="confusing-words" />
            <RelatedWordList label="Also connected" kind="related word" items={lesson.related} onOpen={openRelated} testID="related-words" />
          </LessonSection>
        ) : null}
        <LessonSection title="Go deeper" hint="Compare meanings, speak aloud, or explore the word network" testID="section-deeper">
          <View style={styles.deeperList}>
            {d?.comparisons?.map((cmp, idx) => (
              <Pressable key={cmp.id} onPress={() => go(`/comparisons/${cmp.id}`)} accessibilityRole="button"
                accessibilityLabel={`Compare: ${cmp.title}`} style={({ pressed }) => [styles.deeperRow, idx > 0 && styles.deeperDivider, pressed && { opacity: 0.78 }]} testID={`compare-${cmp.id}`}>
                <Icon name="call-split" size={18} color={colors.brand} />
                <AppText variant="bodyStrong" color={colors.onSurface} style={{ flex: 1 }}>{`Easily confused: ${cmp.title}`}</AppText>
                <Icon name="chevron-right" size={18} color={colors.muted} />
              </Pressable>
            ))}
            <Pressable onPress={() => go(`/speaking?word=${encodeURIComponent(w.id)}`)} accessibilityRole="button"
              accessibilityLabel={`Practise saying ${w.headword}`} style={({ pressed }) => [styles.deeperRow, (d?.comparisons?.length ?? 0) > 0 && styles.deeperDivider, pressed && { opacity: 0.78 }]} testID="practise-speaking">
              <Icon name="microphone-outline" size={18} color={colors.brand} />
              <AppText variant="bodyStrong" color={colors.onSurface} style={{ flex: 1 }}>Practise saying it</AppText>
              <Icon name="chevron-right" size={18} color={colors.muted} />
            </Pressable>
            <Pressable
              onPress={() => go(`/raman?word_id=${encodeURIComponent(w.id)}&word=${encodeURIComponent(w.headword)}&mode=learning`)}
              accessibilityRole="button"
              accessibilityLabel={`Ask Raman about ${w.headword}`}
              style={({ pressed }) => [styles.deeperRow, styles.deeperDivider, pressed && { opacity: 0.78 }]}
              testID="ask-raman-word"
            >
              <Icon name="book-education-outline" size={18} color={colors.accent} />
              <AppText variant="bodyStrong" color={colors.onSurface} style={{ flex: 1 }}>Ask Raman about this word</AppText>
              <Icon name="chevron-right" size={18} color={colors.muted} />
            </Pressable>
            <Pressable onPress={() => go(`/connections/${encodeURIComponent(w.id)}`)} accessibilityRole="button"
              accessibilityLabel={`Explore words connected to ${w.headword}`} style={({ pressed }) => [styles.deeperRow, styles.deeperDivider, pressed && { opacity: 0.78 }]} testID="explore-connections">
              <Icon name="graph-outline" size={18} color={colors.brand} />
              <AppText variant="bodyStrong" color={colors.onSurface} style={{ flex: 1 }}>Explore connected words and what you know</AppText>
              <Icon name="chevron-right" size={18} color={colors.muted} />
            </Pressable>
          </View>
        </LessonSection>

        {/* F. Word family */}
        {hasFamily ? (
          <LessonSection title="Word family" hint={d?.family?.length ? `Other forms built from “${w.headword}”` : undefined} testID="section-family">
            <RelatedWordList label="Forms" kind="word family" items={d?.family ?? []} onOpen={openRelated} showPartOfSpeech testID="word-family" />
            {lesson.parts.length ? (
              <View style={styles.parts} testID="word-parts">
                <AppText variant="overline" color={colors.onSurfaceTertiary} style={{ marginBottom: 6 }}>Word parts</AppText>
                {lesson.parts.map((p) => (
                  <View key={p.label} style={styles.partRow}>
                    <AppText variant="caption" color={colors.muted} style={{ width: 72 }}>{p.label}</AppText>
                    <AppText variant="body" style={{ flex: 1 }}>{p.value}</AppText>
                  </View>
                ))}
              </View>
            ) : null}
          </LessonSection>
        ) : null}

        {d?.exams.length ? (
          <View style={styles.exams} testID="word-exams">
            <AppText variant="caption" color={colors.muted}>Appears in exam word lists:</AppText>
            <View style={styles.examRow}>
              {d.exams.map((e) => (
                <Pressable key={e.slug} onPress={() => go(`/exam/${e.slug}`)} style={styles.examChip} testID={`exam-chip-${e.slug}`} accessibilityRole="button" accessibilityLabel={`Open ${e.name} word list`}>
                  <AppText variant="caption" weight="medium" color={colors.onSurfaceTertiary}>{e.name}</AppText>
                </Pressable>
              ))}
            </View>
          </View>
        ) : null}

        {/* G. Practise and use */}
        <View onLayout={(e: LayoutChangeEvent) => setPracticeH(e.nativeEvent.layout.height)}>
          <LessonSection title="Practise and use" hint="Practice updates your progress; your own sentences help it stick" testID="section-practice">
            <View style={styles.practice}>
              <AppText variant="bodyStrong">{practiceTitle(status)}</AppText>
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{practiceHint(status)}</AppText>
              <Button
                label={ctaLabel(status)}
                icon="play"
                onPress={startPractice}
                style={{ marginTop: 14 }}
                testID="word-practice-button"
                accessibilityLabel={`${ctaLabel(status)}: ${w.headword}`}
              />
              {lesson.practiceIds.length > 1 ? (
                <Pressable
                  testID="practice-related-button"
                  onPress={() => go(`/session?source=list&ref=${lesson.practiceIds.join(',')}`)}
                  accessibilityRole="button"
                  style={({ pressed }) => [styles.secondaryAction, pressed && { opacity: 0.6 }]}
                >
                  <AppText variant="label" color={colors.brand}>
                    Practise with {lesson.practiceIds.length - 1} related {lesson.practiceIds.length - 1 === 1 ? 'word' : 'words'}
                  </AppText>
                </Pressable>
              ) : null}
            </View>

            <AppText variant="bodyStrong" style={{ marginTop: 24, marginBottom: 10 }}>Use it in a sentence</AppText>
            <UseItPanel wordId={w.id} headword={w.headword} />
          </LessonSection>
        </View>
      </KeyboardAwareScrollView>

      {showSticky ? (
        <View
          onLayout={(e: LayoutChangeEvent) => setStickyH(e.nativeEvent.layout.height)}
          style={[styles.sticky, { paddingBottom: insets.bottom + 10 }]}
          testID="word-sticky-practice"
        >
          <View style={styles.stickyInner}>
            <Button label={ctaLabel(status)} icon="play" onPress={startPractice} testID="word-practice-sticky" accessibilityLabel={`${ctaLabel(status)}: ${w.headword}`} />
          </View>
        </View>
      ) : null}
    </View>
  );
}

// ---- helpers ------------------------------------------------------------------

function friendlyProvenance(source: string | undefined): string {
  switch ((source ?? '').toUpperCase()) {
    case 'HUMAN':
    case 'CURATED':
    case 'VERIFIED':
    case 'DICTIONARY':
    case 'WORD_BANK':
    case 'SEED':
      return 'Verified entry';
    case 'HYBRID':
      return 'Reviewed guide';
    case 'AI_GENERATED':
    case 'AI':
      return 'Learning guide';
    default:
      return 'Word guide';
  }
}

function guideQualityLabel(score: number | undefined): string {
  const s = Number(score ?? 0);
  if (s >= 85) return 'Complete guide';
  if (s >= 60) return 'Rich guide';
  return 'Core guide';
}

function storedTranslations(t: Word['translations']): { lang: string; text: string }[] {
  if (!t) return [];
  if (Array.isArray(t)) {
    return t
      .map((x) => ({ lang: String(x?.language ?? ''), text: String(x?.text ?? '') }))
      .filter((x) => x.lang && x.text);
  }
  return Object.entries(t)
    .filter(([, v]) => typeof v === 'string' && v.trim())
    .map(([lang, text]) => ({ lang, text: String(text) }));
}

// Labels come from the backend progress status; nothing is simulated here.
function friendlyStatus(status: string | undefined): string {
  switch ((status ?? '').toUpperCase()) {
    case 'NEW': return 'Not learned yet';
    case 'SEEN': return 'Just met';
    case 'LEARNING': return "You're learning this";
    case 'RECALLING': return "You're getting this";
    case 'MASTERED': return 'Mastered';
    default: return status ?? '';
  }
}

function ctaLabel(status: string | undefined): string {
  switch ((status ?? '').toUpperCase()) {
    case 'LEARNING': return 'Continue learning';
    case 'RECALLING':
    case 'SEEN': return 'Practise this word';
    case 'MASTERED': return 'Keep it fresh';
    default: return 'Learn this word';
  }
}

function practiceTitle(status: string | undefined): string {
  switch ((status ?? '').toUpperCase()) {
    case 'MASTERED': return "You've mastered this word";
    case 'LEARNING':
    case 'RECALLING':
    case 'SEEN': return 'Keep building this word';
    default: return 'Start learning this word';
  }
}

function practiceHint(status: string | undefined): string {
  switch ((status ?? '').toUpperCase()) {
    case 'MASTERED': return 'A quick review keeps it fresh in your memory.';
    case 'LEARNING':
    case 'RECALLING':
    case 'SEEN': return 'A short exercise moves it closer to mastered.';
    default: return 'A short exercise adds it to your reviews.';
  }
}

const useStyles = makeStyles((t) => ({
  metIn: { gap: 2, paddingVertical: 6, minHeight: 44, justifyContent: 'center' },
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: t.spacing.sm,
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 6,
    width: '100%', maxWidth: t.layout.maxContentWidth + 2 * t.spacing.sm, alignSelf: 'center',
  },
  topBarTitle: { flex: 1, textAlign: 'center', fontSize: 18, color: t.colors.onSurface },
  iconBtn: {
    width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center',
    overflow: 'hidden',
    backgroundColor: t.colors.surface, borderWidth: 1.5, borderColor: t.colors.border,
  },
  loading: { padding: t.layout.screenPadding, gap: t.spacing.md, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingTop: 0,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  heroCard: {
    marginHorizontal: -t.layout.screenPadding,
    paddingHorizontal: t.layout.screenPadding,
    paddingTop: t.spacing.sm,
    paddingBottom: t.spacing.xl,
    borderBottomWidth: 2,
    borderBottomLeftRadius: 28,
    borderBottomRightRadius: 28,
    marginBottom: t.spacing.sm,
  },
  ipaPill: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
    borderWidth: 1,
  },
  registerChip: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: t.radius.pill,
  },
  recallToggle: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: t.radius.pill,
    backgroundColor: t.colors.brandTertiary,
  },
  revealBox: {
    padding: t.spacing.lg,
    borderRadius: t.radius.lg,
    borderWidth: 1.5,
    alignItems: 'center',
    justifyContent: 'center',
    marginVertical: t.spacing.xs,
  },
  clueCard: {
    width: '100%',
    marginTop: t.spacing.md,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    borderWidth: 1,
  },
  recallActions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'center',
    gap: t.spacing.sm,
    marginTop: t.spacing.md,
  },
  clueBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    minHeight: 40,
    paddingHorizontal: 14,
    borderRadius: t.radius.pill,
    borderWidth: 1,
  },
  revealBtn: {
    minHeight: 40,
    paddingHorizontal: 18,
    borderRadius: t.radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
  },
  recallCheckBox: {
    marginTop: t.spacing.md,
    padding: t.spacing.md,
    borderRadius: t.radius.md,
    gap: 10,
  },
  recallCheckRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: t.spacing.sm,
  },
  recallCheckChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    minHeight: 36,
    paddingHorizontal: 12,
    borderRadius: t.radius.pill,
  },
  headword: { lineHeight: 54, letterSpacing: -1.1 },
  metaRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: t.spacing.sm, rowGap: 8, marginTop: 8 },
  deeperList: {
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg,
    overflow: 'hidden',
  },
  deeperRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: t.spacing.md,
    paddingHorizontal: t.spacing.lg,
    minHeight: 52,
    paddingVertical: 10,
  },
  deeperDivider: { borderTopWidth: 1, borderTopColor: t.colors.divider },
  status: { marginTop: t.spacing.lg, gap: 8, maxWidth: 360 },
  statusHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  definition: { lineHeight: 28, color: t.colors.onSurface },
  meaningRow: { flexDirection: 'row', gap: t.spacing.sm },
  note: { marginTop: t.spacing.lg, paddingTop: t.spacing.md, borderTopWidth: 1, borderTopColor: t.colors.divider },
  storedRow: { flexDirection: 'row', gap: t.spacing.sm, alignItems: 'baseline' },
  tip: { flexDirection: 'row', gap: t.spacing.md, alignItems: 'flex-start' },
  coach: { marginTop: t.spacing.lg, backgroundColor: t.colors.surfaceTertiary, borderRadius: t.radius.md, padding: t.spacing.lg },
  textAction: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm, minHeight: t.layout.minTouch, alignSelf: 'flex-start' },
  parts: { marginTop: 4 },
  partRow: { flexDirection: 'row', alignItems: 'baseline', paddingVertical: 4 },
  exams: { marginTop: t.spacing.xl, gap: 8 },
  examRow: { flexDirection: 'row', flexWrap: 'wrap', gap: t.spacing.sm },
  examChip: {
    paddingHorizontal: t.spacing.md, minHeight: 36, justifyContent: 'center', borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  practice: {
    backgroundColor: t.colors.brandTertiary, borderRadius: t.radius.lg,
    padding: t.spacing.lg,
  },
  secondaryAction: { minHeight: t.layout.minTouch, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
  sticky: {
    position: 'absolute', left: 0, right: 0, bottom: 0,
    paddingTop: t.spacing.md, backgroundColor: t.colors.surfaceSecondary, borderTopWidth: 1, borderTopColor: t.colors.divider,
  },
  stickyInner: { paddingHorizontal: t.layout.screenPadding, width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center' },
}));
