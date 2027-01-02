import React, { useState } from 'react';
import { Pressable, ScrollView as RNScrollView, View } from 'react-native';
import { useQuery } from '@tanstack/react-query';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { api } from '@/src/api/client';
import { makeStyles, useTheme } from '@/src/theme';

type CatalogueExam = {
  exam_id: string;
  official_name: string;
  exam_authority: string | null;
  exam_category: string | null;
  country_region: string | null;
  official_source_url: string | null;
  source_verified: boolean;
  review_status: string;
  has_verified_syllabus: boolean;
};

type CataloguePayload = {
  target_exam_slug: string | null;
  catalogue_candidates_for_target: CatalogueExam[];
  exams: CatalogueExam[];
  exams_with_verified_syllabus: number;
  approved_records_in_dataset: number;
  note: string;
};

type SyllabusDetail = {
  exam_id: string;
  exam_name: string;
  verified: {
    is_empty: boolean;
    topics: { topic_id: string; title: string; section: string }[];
    vocabulary_lemmas: string[];
    practice_questions_count: number;
  };
  catalogue: {
    official_name: string;
    exam_authority: string | null;
    official_source_url: string | null;
    registered_sections: string[];
  } | null;
  citations: { citation_text: string; source_verified: boolean }[];
  honest_statement: string;
  review_status_counts: Record<string, number>;
};

/**
 * Syllabus navigation for Raman. Reviewed syllabus content and catalogue registration are shown
 * as two separate, differently labelled sections so a registered exam is never mistaken for a
 * reviewed syllabus. Nothing awaiting review is shown as syllabus content.
 */
export function SyllabusNavigator({ onAsk }: { onAsk: (message: string) => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const [openId, setOpenId] = useState<string | null>(null);
  const [category, setCategory] = useState<string | null>(null);

  const catalogueQ = useQuery({
    queryKey: ['raman', 'syllabus', 'exams'],
    queryFn: () => api<CataloguePayload>('/raman/syllabus/exams'),
    staleTime: 10 * 60_000,
  });

  const detailQ = useQuery({
    queryKey: ['raman', 'syllabus', openId],
    queryFn: () => api<SyllabusDetail>(`/raman/syllabus/${openId}`),
    enabled: Boolean(openId),
  });

  if (catalogueQ.isLoading) {
    return (
      <View style={styles.wrap} testID="raman-syllabus-loading">
        <AppText size={12} color={colors.muted}>Loading the exam catalogue…</AppText>
      </View>
    );
  }
  if (catalogueQ.isError) {
    return (
      <Pressable style={styles.wrap} onPress={() => catalogueQ.refetch()} accessibilityRole="button" testID="raman-syllabus-retry">
        <AppText size={12} color={colors.error}>Couldn&apos;t load the exam catalogue. Tap to retry.</AppText>
      </Pressable>
    );
  }

  const data = catalogueQ.data;
  const categories = Array.from(new Set((data?.exams ?? []).map((e) => e.exam_category).filter(Boolean))) as string[];
  const candidates = data?.catalogue_candidates_for_target ?? [];
  const exams = (data?.exams ?? []).filter((e) => !category || e.exam_category === category);
  const detail = openId && detailQ.data?.exam_id === openId ? detailQ.data : null;

  return (
    <View style={styles.wrap} testID="raman-syllabus-navigator">
      <AppText size={11} weight="semibold" color={colors.onSurfaceTertiary}>SYLLABUS NAVIGATION</AppText>
      <AppText size={11} color={colors.muted} testID="raman-syllabus-note">
        {`${data?.exams_with_verified_syllabus ?? 0} of ${data?.exams.length ?? 0} registered exams have a human-reviewed syllabus. Registration records the exam's name, authority and official link — it is not syllabus content.`}
      </AppText>

      {candidates.length > 0 ? (
        <View style={styles.candidateBox} testID="raman-syllabus-candidates">
          <AppText size={12} weight="semibold">Matching your target exam</AppText>
          <AppText size={11} color={colors.onSurfaceTertiary}>
            These catalogue entries share your exam&apos;s name. Pick the one you are sitting — Vocabist does not assume it for you.
          </AppText>
          {candidates.map((c) => (
            <Pressable
              key={c.exam_id}
              onPress={() => setOpenId(openId === c.exam_id ? null : c.exam_id)}
              accessibilityRole="button"
              style={styles.row}
              testID={`raman-syllabus-candidate-${c.exam_id}`}
            >
              <AppText size={13} weight="medium" style={{ flex: 1 }}>{c.official_name}</AppText>
              <AppText size={10} color={c.has_verified_syllabus ? colors.success : colors.warning}>
                {c.has_verified_syllabus ? 'Reviewed syllabus' : 'Awaiting review'}
              </AppText>
            </Pressable>
          ))}
        </View>
      ) : null}

      {categories.length > 1 ? (
        <RNScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.filterRow}>
          {[null, ...categories].map((c) => (
            <Pressable
              key={c ?? 'all'}
              onPress={() => setCategory(c)}
              style={[styles.filterChip, category === c && styles.filterChipActive]}
              accessibilityRole="button"
              testID={`raman-syllabus-filter-${c ?? 'all'}`}
            >
              <AppText size={11} weight="medium" color={category === c ? colors.onBrand : colors.onSurfaceTertiary}>
                {c ? c.replace(/_/g, ' ') : 'All exams'}
              </AppText>
            </Pressable>
          ))}
        </RNScrollView>
      ) : null}

      {exams.map((e) => {
        const open = openId === e.exam_id;
        return (
          <View key={e.exam_id} style={styles.examCard}>
            <Pressable
              onPress={() => setOpenId(open ? null : e.exam_id)}
              accessibilityRole="button"
              accessibilityState={{ expanded: open }}
              accessibilityLabel={`${e.official_name} syllabus status`}
              style={styles.row}
              testID={`raman-syllabus-exam-${e.exam_id}`}
            >
              <View style={{ flex: 1 }}>
                <AppText size={13} weight="medium" numberOfLines={1}>{e.official_name}</AppText>
                <AppText size={10} color={colors.muted} numberOfLines={1}>
                  {e.exam_authority ?? 'Authority recorded in the exam registry'}
                </AppText>
              </View>
              <AppText size={10} color={e.has_verified_syllabus ? colors.success : colors.warning}>
                {e.has_verified_syllabus ? 'Reviewed syllabus' : 'Awaiting review'}
              </AppText>
              <Icon name={open ? 'chevron-up' : 'chevron-down'} size={16} color={colors.muted} />
            </Pressable>

            {open ? (
              detailQ.isLoading || !detail ? (
                <AppText size={11} color={colors.muted} style={{ paddingTop: 6 }}>Loading syllabus…</AppText>
              ) : (
                <View style={styles.detail} testID={`raman-syllabus-detail-${e.exam_id}`}>
                  <AppText size={10} weight="semibold" color={colors.success}>VERIFIED SYLLABUS (HUMAN-REVIEWED)</AppText>
                  {detail.verified.is_empty ? (
                    <AppText size={12} color={colors.onSurfaceTertiary} testID={`raman-syllabus-empty-${e.exam_id}`}>
                      {detail.honest_statement}
                    </AppText>
                  ) : (
                    <View style={{ gap: 4 }}>
                      {detail.verified.topics.map((t) => (
                        <AppText key={t.topic_id} size={12}>{`• ${t.title}${t.section ? ` · ${t.section}` : ''}`}</AppText>
                      ))}
                      {detail.verified.vocabulary_lemmas.length > 0 ? (
                        <AppText size={12} color={colors.onSurfaceTertiary}>
                          {detail.verified.vocabulary_lemmas.join(', ')}
                        </AppText>
                      ) : null}
                    </View>
                  )}

                  <AppText size={10} weight="semibold" color={colors.accent} style={{ marginTop: 6 }}>
                    CATALOGUE REGISTRATION (NOT SYLLABUS)
                  </AppText>
                  <AppText size={12} color={colors.onSurfaceTertiary}>
                    {`${detail.catalogue?.official_name ?? detail.exam_name} · ${detail.catalogue?.exam_authority ?? 'authority recorded in the registry'}`}
                  </AppText>
                  {detail.catalogue?.registered_sections?.length ? (
                    <AppText size={11} color={colors.muted}>
                      {`Registered sections: ${detail.catalogue.registered_sections.join(', ')}`}
                    </AppText>
                  ) : null}

                  {detail.citations.map((c) => (
                    <AppText
                      key={c.citation_text}
                      size={10}
                      color={c.source_verified ? colors.muted : colors.warning}
                      style={{ marginTop: 4 }}
                    >
                      {c.citation_text}
                    </AppText>
                  ))}

                  <Pressable
                    onPress={() => onAsk(`What should I study for ${detail.exam_name} vocabulary?`)}
                    accessibilityRole="button"
                    style={styles.askBtn}
                    testID={`raman-syllabus-ask-${e.exam_id}`}
                  >
                    <AppText size={12} weight="semibold" color={colors.onBrand}>Ask Raman about this exam</AppText>
                  </Pressable>
                </View>
              )
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  wrap: { width: '100%', gap: 8 },
  candidateBox: {
    backgroundColor: t.colors.brandTertiary,
    borderRadius: t.radius.lg,
    padding: t.spacing.md,
    gap: 6,
  },
  filterRow: { gap: 6, paddingVertical: 2 },
  filterChip: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: t.radius.pill,
    backgroundColor: t.colors.surfaceTertiary,
  },
  filterChipActive: { backgroundColor: t.colors.brand },
  examCard: {
    backgroundColor: t.colors.surfaceTertiary,
    borderRadius: t.radius.lg,
    paddingHorizontal: t.spacing.md,
    paddingVertical: t.spacing.sm,
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6 },
  detail: {
    borderTopWidth: 1, borderTopColor: t.colors.divider,
    paddingTop: 8, marginTop: 4, gap: 4,
  },
  askBtn: {
    marginTop: 10, alignSelf: 'flex-start',
    backgroundColor: t.colors.brand, borderRadius: t.radius.pill,
    paddingHorizontal: 14, paddingVertical: 8,
  },
}));
