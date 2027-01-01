import React from 'react';
import { View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Image } from 'expo-image';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { api } from '@/src/api/client';
import { ScrollView } from '@/src/components/Scrollable';
import { useEntitlement } from '@/src/hooks/useEntitlement';
import { purchaseOffer } from '@/src/utils/plans';

const HEADER_IMG = 'https://images.unsplash.com/photo-1661264083807-5e6a54fb12da?crop=entropy&cs=srgb&fm=jpg&w=900&q=80';

type SyllabusTopic = {
  subject: string; section: string; topic: string; subtopic?: string;
  topic_origin: string; year: number; source_id: string; review_status: string;
};
type ExamSourceDoc = {
  source_id: string; title: string; publisher: string; year?: number;
  source_url: string; source_type: string; license_status: string;
  verification_status: string; downloaded_and_inspected?: boolean;
};
type ApprovedVocabItem = {
  word_id: string; term: string; pos?: string; definition: string;
  vocabulary_kind?: string; section?: string; source_type?: string;
};
type ApprovedQuestionItem = {
  word_id?: string; section?: string; prompt: string; options?: string[];
  source_type?: string; is_official_pyq?: boolean;
};
type ExamContentData = {
  exam_slug: string;
  has_english_section?: boolean;
  approved_vocabulary: ApprovedVocabItem[];
  approved_technical_terminology?: ApprovedVocabItem[];
  approved_questions: ApprovedQuestionItem[];
  pending_review_count: number;
  research_count: number;
  candidate_vocabulary_count?: number;
  candidate_questions_count?: number;
};

type ExamDetailData = {
  exam: { slug: string; name: string; full_name: string; description: string };
  metadata?: { support_tier: string; verification_status: string; provenance: string; authority?: string; target_cefr?: string[]; vocabulary_kind?: string };
  words: any[]; total_words: number; mastered: number; learning: number;
  days_left: number | null; is_active: boolean; target_score: number | null; words_per_day: number | null; locked?: boolean;
  coverage?: null | {
    coverage_label: string;
    has_english_section?: boolean;
    syllabus_sources_total: number;
    syllabus_sources_approved: number;
    official_syllabus_documents_acquired?: number;
    syllabus_topics_extracted?: number;
    sources_needing_reverification: number;
    verified_historical_questions: number;
    approved_vocabulary: number;
    approved_technical_terminology?: number;
    pending_review_count: number;
    research_count?: number;
  };
  readiness?: null | {
    fsrs_authoritative: boolean;
    readiness_status: string;
    readiness_formula: string;
    coverage: { total_words: number; encountered: number; learning: number; mastered: number; remaining: number; coverage_pct: number; mastery_pct: number };
    retention: { due_words: number; overdue_words: number; mastered_words: number };
    assessment_performance: { attempts_in_window: number; accuracy_pct: number | null; evidence_status: string };
    adaptive_remediation: { weak_words_count: number; confusion_pairs: any[]; weakest_skills: any[] };
    limitations: string[];
  };
  pathway?: null | {
    steps: { kind: string; category: string; title: string; reason: string; href: string }[];
  };
};

export default function ExamDetail() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const canBuyPro = purchaseOffer(useEntitlement().data).available;
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { slug } = useLocalSearchParams<{ slug: string }>();

  const q = useQuery({ queryKey: ['exam', slug], queryFn: () => api<ExamDetailData>(`/exams/${slug}`) });
  const syllabusQ = useQuery({
    queryKey: ['exam', slug, 'syllabus'],
    queryFn: () => api<{ exam_slug: string; total_topics: number; topics: SyllabusTopic[] }>(`/exams/${slug}/syllabus`),
    enabled: Boolean(slug),
  });
  const sourcesQ = useQuery({
    queryKey: ['exam', slug, 'sources'],
    queryFn: () => api<{ exam_slug: string; sources: ExamSourceDoc[]; documents?: ExamSourceDoc[] }>(`/exams/${slug}/sources`),
    enabled: Boolean(slug),
  });
  const contentQ = useQuery({
    queryKey: ['exam', slug, 'content'],
    queryFn: () => api<ExamContentData>(`/exams/${slug}/content`),
    enabled: Boolean(slug),
  });
  const d = q.data;

  const setActive = async () => {
    try {
      await api('/profile/exam-goal', { method: 'POST', body: { exam_slug: slug } });
      qc.invalidateQueries({ queryKey: ['exam', slug] });
      qc.invalidateQueries({ queryKey: ['exams'] });
      qc.invalidateQueries({ queryKey: ['mission'] });
      toast.show(`${d?.exam.name} set as your goal`, 'success');
    } catch { toast.show('Could not set goal', 'error'); }
  };

  const pct = d && d.total_words ? Math.round((d.mastered / d.total_words) * 100) : 0;

  return (
    <View style={styles.container}>
      <ScrollView contentContainerStyle={{ paddingBottom: insets.bottom + 100 }} showsVerticalScrollIndicator={false}>
        <View style={styles.hero}>
          <Image source={HEADER_IMG} style={styles.heroImg} contentFit="cover" />
          <View style={styles.heroOverlay} />
          <Pressable testID="exam-back-button" onPress={() => router.back()} hitSlop={10} style={[styles.back, { top: insets.top + 8 }]}>
            <Icon name="chevron-left" size={26} color={colors.onSurface} />
          </Pressable>
        </View>

        {q.isLoading ? (
          <View style={styles.body}><Skeleton width={160} height={32} /><Skeleton height={90} rounded={16} /></View>
        ) : q.isError || !d ? (
          <View style={styles.body}><AppText color={colors.muted} style={{ marginBottom: 12 }}>Couldn't load this exam.</AppText><Button label="Retry" variant="secondary" size="md" onPress={() => q.refetch()} /></View>
        ) : (
          <View style={styles.body}>
            <View style={styles.titleRow}>
              <View style={styles.initials}><AppText weight="semibold" size={18} color={colors.onBrandTertiary}>{d.exam.name.slice(0, 3).toUpperCase()}</AppText></View>
              <View style={{ flex: 1 }}>
                <AppText variant="display" accessibilityRole="header">{d.exam.name}</AppText>
                <AppText size={13} color={colors.muted} numberOfLines={2} style={{ marginTop: 2 }}>{d.exam.full_name}</AppText>
                {d.metadata ? (
                  <AppText size={11} color={colors.muted} style={{ marginTop: 3 }} testID="exam-support-tier">
                    {`${d.metadata.support_tier.replace(/_/g, ' ')} · ${d.metadata.verification_status}${d.metadata.vocabulary_kind === 'technical_terminology' ? ' · technical terminology' : ''} · not an official syllabus list`}
                  </AppText>
                ) : null}
              </View>
            </View>

            {/* status row */}
            <View style={styles.statRow}>
              {d.is_active && d.days_left != null ? (
                <View style={styles.statBox}><AppText weight="semibold" size={22} color={colors.warning}>{d.days_left}</AppText><AppText size={12} color={colors.muted}>days left</AppText></View>
              ) : (
                <View style={styles.statBox}><AppText weight="semibold" size={22}>{d.total_words}</AppText><AppText size={12} color={colors.muted}>key words</AppText></View>
              )}
              <View style={styles.statBox}><AppText weight="semibold" size={22} color={colors.success}>{d.mastered}</AppText><AppText size={12} color={colors.muted}>mastered</AppText></View>
              <View style={styles.statBox}><AppText weight="semibold" size={22} color={colors.brand}>{d.words_per_day ?? Math.max(5, 12)}</AppText><AppText size={12} color={colors.muted}>words/day</AppText></View>
            </View>

            {/* progress */}
            <View style={styles.progressCard}>
              <View style={styles.progressHead}>
                <AppText weight="medium" size={15}>Mastery progress</AppText>
                <AppText size={14} weight="medium" color={colors.brand}>{pct}%</AppText>
              </View>
              <View style={styles.track}><View style={[styles.fill, { width: `${pct}%` }]} /></View>
              <AppText size={13} color={colors.muted} style={{ marginTop: 8 }}>{d.mastered} of {d.total_words} words mastered</AppText>
            </View>

            {d.coverage ? (
              <View style={styles.progressCard} testID="exam-coverage-card">
                <View style={styles.progressHead}>
                  <AppText weight="medium" size={15}>Source coverage</AppText>
                  <AppText size={12} color={colors.muted}>{d.coverage.coverage_label.replace(/_/g, ' ')}</AppText>
                </View>
                <AppText size={12} color={colors.muted}>
                  {`Sources: ${d.coverage.syllabus_sources_approved}/${d.coverage.syllabus_sources_total} approved · Docs inspected: ${d.coverage.official_syllabus_documents_acquired ?? 0} · Syllabus topics: ${d.coverage.syllabus_topics_extracted ?? 0}`}
                </AppText>
                <AppText size={12} color={colors.muted} style={{ marginTop: 4 }}>
                  {`Verified PYQs: ${d.coverage.verified_historical_questions} · Approved vocab: ${d.coverage.approved_vocabulary} · Technical terms: ${d.coverage.approved_technical_terminology ?? 0} · Pending review: ${d.coverage.pending_review_count}`}
                </AppText>
                {d.coverage.has_english_section === false ? (
                  <AppText size={11} color={colors.warning} style={{ marginTop: 6 }} testID="exam-no-english-note">
                    This examination does not list a standalone English Language section. Technical terminology is kept separate from general English.
                  </AppText>
                ) : null}
              </View>
            ) : null}

            {syllabusQ.data && syllabusQ.data.topics.length > 0 ? (
              <View style={{ gap: 8, marginTop: 4 }} testID="exam-syllabus-section">
                <AppText weight="medium" size={16}>Syllabus topics ({syllabusQ.data.total_topics})</AppText>
                {syllabusQ.data.topics.map((t, idx) => (
                  <View key={`${t.source_id}-${idx}`} style={styles.wordRow}>
                    <View style={{ flex: 1 }}>
                      <AppText weight="medium" size={14}>{t.topic}</AppText>
                      <AppText size={12} color={colors.muted} style={{ marginTop: 2 }}>
                        {`${t.subject} · ${t.section} · ${t.year}`}
                      </AppText>
                      <AppText size={11} color={colors.muted} style={{ marginTop: 2 }}>
                        {`${t.topic_origin.replace(/_/g, ' ')} · ${t.review_status.replace(/_/g, ' ')}`}
                      </AppText>
                    </View>
                  </View>
                ))}
              </View>
            ) : null}

            {contentQ.data ? (
              <View style={styles.progressCard} testID="exam-verified-content-card">
                <View style={styles.progressHead}>
                  <AppText weight="medium" size={15}>Verified exam content</AppText>
                  <AppText size={12} color={colors.muted}>approved only</AppText>
                </View>
                {contentQ.data.approved_vocabulary.length === 0
                  && (contentQ.data.approved_technical_terminology?.length ?? 0) === 0
                  && contentQ.data.approved_questions.length === 0 ? (
                  <AppText size={12} color={colors.muted}>
                    {`No items have completed human editorial approval yet. ${contentQ.data.pending_review_count} candidate item(s) pending review · ${contentQ.data.research_count} in research.`}
                  </AppText>
                ) : (
                  <View style={{ gap: 8 }}>
                    {contentQ.data.approved_vocabulary.map((v) => (
                      <View key={v.word_id}>
                        <AppText weight="medium" size={14}>{v.term}</AppText>
                        <AppText size={12} color={colors.muted}>{v.definition}</AppText>
                      </View>
                    ))}
                    {(contentQ.data.approved_technical_terminology ?? []).map((v) => (
                      <View key={v.word_id}>
                        <AppText weight="medium" size={14}>{`${v.term} (technical)`}</AppText>
                        <AppText size={12} color={colors.muted}>{v.definition}</AppText>
                      </View>
                    ))}
                    {contentQ.data.approved_questions.map((pq, i) => (
                      <View key={i}>
                        <AppText weight="medium" size={13}>{pq.prompt}</AppText>
                        <AppText size={11} color={colors.muted}>
                          {pq.is_official_pyq ? 'Verified official PYQ' : `${(pq.source_type ?? 'editorial_practice').replace(/_/g, ' ')}`}
                        </AppText>
                      </View>
                    ))}
                  </View>
                )}
              </View>
            ) : null}

            {sourcesQ.data && (sourcesQ.data.documents?.length ?? sourcesQ.data.sources.length) > 0 ? (
              <View style={{ gap: 8, marginTop: 4 }} testID="exam-sources-section">
                <AppText weight="medium" size={16}>Source provenance</AppText>
                {(sourcesQ.data.documents && sourcesQ.data.documents.length > 0 ? sourcesQ.data.documents : sourcesQ.data.sources).map((src) => (
                  <View key={src.source_id} style={styles.wordRow}>
                    <View style={{ flex: 1 }}>
                      <AppText weight="medium" size={13}>{src.title}</AppText>
                      <AppText size={11} color={colors.muted} style={{ marginTop: 2 }}>
                        {`${src.publisher}${src.year ? ` · ${src.year}` : ''}`}
                      </AppText>
                      <AppText size={11} color={colors.muted} style={{ marginTop: 2 }}>
                        {`${src.downloaded_and_inspected ? 'inspected' : 'portal reference'} · ${src.verification_status.replace(/_/g, ' ')} · ${src.license_status.replace(/_/g, ' ')}`}
                      </AppText>
                    </View>
                  </View>
                ))}
              </View>
            ) : null}

            {d.readiness ? (
              <View style={styles.progressCard} testID="exam-readiness-card">
                <View style={styles.progressHead}>
                  <AppText weight="medium" size={15}>Readiness snapshot</AppText>
                  <AppText size={12} color={colors.muted}>{d.readiness.readiness_status.replace(/_/g, ' ')}</AppText>
                </View>
                <AppText size={13} color={colors.muted}>
                  {`Coverage: ${d.readiness.coverage.encountered}/${d.readiness.coverage.total_words} (${d.readiness.coverage.coverage_pct}%) · Due reviews: ${d.readiness.retention.due_words} · Weak words: ${d.readiness.adaptive_remediation.weak_words_count}`}
                </AppText>
                <AppText size={12} color={colors.muted} style={{ marginTop: 4 }}>
                  {d.readiness.assessment_performance.evidence_status === 'sufficient'
                    ? `Observed accuracy: ${d.readiness.assessment_performance.accuracy_pct}% across ${d.readiness.assessment_performance.attempts_in_window} attempts`
                    : 'Observed accuracy: complete at least 5 practice answers to estimate'}
                </AppText>
              </View>
            ) : null}

            {d.pathway && d.pathway.steps.length > 0 && !d.locked ? (
              <View style={{ gap: 8, marginTop: 4 }} testID="exam-pathway">
                <AppText weight="medium" size={16}>Recommended pathway</AppText>
                {d.pathway.steps.slice(0, 3).map((step) => (
                  <Pressable
                    key={step.kind}
                    onPress={() => router.push(step.href as any)}
                    style={styles.wordRow}
                    testID={`exam-pathway-${step.kind}`}
                  >
                    <View style={{ flex: 1 }}>
                      <AppText weight="medium" size={14}>{`${step.category === 'scheduled_review' ? 'Scheduled review' : 'Adaptive practice'}: ${step.title}`}</AppText>
                      <AppText size={12} color={colors.muted} style={{ marginTop: 2 }}>{step.reason}</AppText>
                    </View>
                    <Icon name="chevron-right" size={18} color={colors.brand} />
                  </Pressable>
                ))}
              </View>
            ) : null}

            {!d.is_active && !d.locked ? (
              <Button label="Set as my exam goal" icon="target" variant="secondary" onPress={setActive} style={{ marginTop: 16 }} testID="set-exam-goal-button" />
            ) : null}
            <Button
              label="Study with Raman"
              icon="book-education-outline"
              variant="secondary"
              onPress={() => router.push(`/raman?exam_slug=${encodeURIComponent(String(slug))}&mode=exam_prep` as any)}
              style={{ marginTop: 8 }}
              testID="exam-open-raman-button"
            />

            <AppText weight="medium" size={16} style={styles.section}>Vocabulary ({d.total_words})</AppText>
            {d.locked && d.words.length === 0 ? (
              <View style={styles.progressCard} testID="exam-words-locked">
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                  <Icon name="lock-outline" size={18} color={colors.muted} />
                  <AppText weight="medium" size={14}>Pro exam word list</AppText>
                </View>
                <AppText size={13} color={colors.muted} style={{ marginTop: 6 }}>
                  {`Upgrade to Vocabist Pro to view and practice all ${d.total_words} words in ${d.exam.name}.`}
                </AppText>
              </View>
            ) : (
              <View style={{ gap: 10 }}>
                {d.words.map((w) => (
                  <Pressable key={w.id} onPress={() => router.push(`/word/${w.id}`)} style={styles.wordRow} testID={`exam-word-${w.id}`}>
                    <View style={{ flex: 1 }}>
                      <View style={styles.wordHead}>
                        <AppText weight="medium" size={16}>{w.headword}</AppText>
                        <CefrBadge level={w.cefr} small />
                        {w.status === 'MASTERED' ? <Icon name="check-decagram" size={16} color={colors.success} /> : null}
                      </View>
                      <AppText size={13} color={colors.muted} numberOfLines={1} style={{ marginTop: 2 }}>{w.simple_definition}</AppText>
                    </View>
                    <Icon name="chevron-right" size={20} color={colors.muted} />
                  </Pressable>
                ))}
              </View>
            )}
          </View>
        )}
      </ScrollView>

      {d && d.total_words > 0 ? (
        <View style={[styles.cta, { paddingBottom: insets.bottom + 12 }]}>
          {d.locked ? (
            <View style={{ gap: 6 }}>
              <AppText size={13} color={colors.muted} style={{ textAlign: 'center' }} testID="exam-locked-note">
                {canBuyPro ? 'This word list is part of Vocabist Pro.' : 'This word list is part of Vocabist Pro, which can’t be bought yet.'}
              </AppText>
              <Button label={canBuyPro ? 'Unlock with Pro' : 'See what Pro includes'} icon="crown-outline"
                variant={canBuyPro ? 'primary' : 'secondary'} onPress={() => router.push('/paywall')} testID="exam-unlock-button" />
            </View>
          ) : (
            <Button label="Start practice" icon="play" onPress={() => router.push(`/session?source=exam&ref=${slug}`)} testID="exam-practice-button" />
          )}
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  hero: { height: 160, backgroundColor: t.colors.surfaceTertiary },
  heroImg: { width: '100%', height: '100%' },
  heroOverlay: { ...({ position: 'absolute' } as any), top: 0, left: 0, right: 0, bottom: 0, backgroundColor: `${t.colors.surface}59` },
  back: { position: 'absolute', left: 16, width: 40, height: 40, borderRadius: 20, backgroundColor: `${t.colors.surfaceSecondary}E6`, alignItems: 'center', justifyContent: 'center' },
  body: { paddingHorizontal: t.spacing.lg, paddingTop: t.spacing.lg, gap: t.spacing.md },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  initials: { width: 56, height: 56, borderRadius: t.radius.md, backgroundColor: t.colors.brandTertiary, alignItems: 'center', justifyContent: 'center' },
  statRow: { flexDirection: 'row', gap: t.spacing.md, marginTop: t.spacing.sm },
  statBox: { flex: 1, alignItems: 'center', backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, paddingVertical: t.spacing.lg, gap: 2 },
  progressCard: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg, marginTop: t.spacing.sm },
  progressHead: { flexDirection: 'row', justifyContent: 'space-between', marginBottom: t.spacing.md },
  track: { height: 8, borderRadius: 4, backgroundColor: t.colors.surfaceTertiary, overflow: 'hidden' },
  fill: { height: '100%', backgroundColor: t.colors.brand, borderRadius: 4 },
  section: { marginTop: t.spacing.lg },
  wordRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.lg },
  wordHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  cta: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: t.spacing.lg, paddingTop: t.spacing.md, backgroundColor: t.colors.surface, borderTopWidth: 1, borderTopColor: t.colors.divider },
}));
