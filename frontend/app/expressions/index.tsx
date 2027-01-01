import React, { useState } from 'react';
import { View, Pressable } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { CefrBadge } from '@/src/components/CefrBadge';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { ListRow } from '@/src/components/ListRow';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { InlineNotice } from '@/src/components/InlineNotice';
import { EmptyState } from '@/src/components/EmptyState';
import { api } from '@/src/api/client';
import {
  EXPRESSION_FILTERS, collectionChips, expressionsPath, practiseHref, type CollectionFacet, type ExpressionItem,
} from '@/src/utils/expressions';

type Resp = { expressions: ExpressionItem[]; counts: Record<string, number>; collections?: CollectionFacet[] };

/** Phrasal verbs, idioms and everyday expressions (published, reviewed), with your status. */
export default function ExpressionsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const [type, setType] = useState<string>('');
  const [collection, setCollection] = useState<string>('');
  const q = useQuery({ queryKey: ['expressions', type, collection], queryFn: () => api<Resp>(expressionsPath(type, collection)) });
  // the facet counts are for the current type filter; keep the chips from the unfiltered collection view
  const allQ = useQuery({ queryKey: ['expressions', type, ''], enabled: !!collection,
    queryFn: () => api<Resp>(expressionsPath(type, '')) });
  const collections = collectionChips((collection ? allQ.data : q.data)?.collections);
  const items = q.data?.expressions ?? [];
  const practise = practiseHref(items);

  return (
    <Screen testID="expressions-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/practice'))} hitSlop={8}
        accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="expressions-back">
        <Icon name="chevron-left" size={28} color={colors.onSurface} />
      </Pressable>
      <ScreenHeader title="Phrasal verbs & expressions" subtitle="Short phrases you hear every day, and how to use them." />
      <View style={styles.chips}>
        {EXPRESSION_FILTERS.map((f) => (
          <Chip key={f.type || 'all'} label={f.label} selected={type === f.type} onPress={() => setType(f.type)} testID={`expr-filter-${f.type || 'all'}`} />
        ))}
      </View>
      {collections.length ? (
        <View style={styles.chips} testID="expr-collections">
          <Chip label="All collections" selected={!collection} onPress={() => setCollection('')} testID="expr-collection-all" />
          {collections.map((c) => (
            <Chip key={c.slug} label={c.name} selected={collection === c.slug} accessibilityLabel={`${c.name}, ${c.count}`}
              onPress={() => setCollection(collection === c.slug ? '' : c.slug)} testID={`expr-collection-${c.slug}`} />
          ))}
        </View>
      ) : null}
      {practise ? (
        <ListRow testID="expressions-practise" icon="play" title="Practise expressions you're learning"
          subtitle="Meaning, then the situation, then the grammar" onPress={() => router.push(practise as Href)} style={{ marginTop: 16 }} />
      ) : null}
      {q.isLoading ? <View style={{ gap: 10, marginTop: 16 }}>{[0, 1, 2].map((i) => <Skeleton key={i} height={64} />)}</View> :
        q.isError ? (
          <View style={{ marginTop: 16 }} testID="expressions-error">
            <InlineNotice
              message="Couldn't load expressions. Check your connection and try again."
              action={{ label: 'Retry', onPress: () => { q.refetch(); if (collection) allQ.refetch(); } }}
            />
          </View>
        ) : !items.length ? (
          <EmptyState icon="format-quote-open" title={collection || type ? 'No expressions match this filter' : 'Nothing here yet'}
            description={collection || type
              ? 'Try another type or collection. Every expression is checked by an editor before it appears.'
              : 'Each expression is checked by an editor before it appears.'}
            action={collection || type ? { label: 'Show all', onPress: () => { setType(''); setCollection(''); } } : undefined}
            testID="expressions-empty" />
        ) : (
          <View style={styles.section}>
            <SectionHeader title={`${items.length} ${items.length === 1 ? 'expression' : 'expressions'}`} />
            <View style={{ gap: 10 }}>
              {items.map((e) => (
                <Pressable key={e.id} onPress={() => router.push(`/word/${e.id}` as Href)} style={styles.card}
                  accessibilityRole="link" accessibilityLabel={`${e.headword}, ${e.state_label}`} testID={`expr-${e.id}`}>
                  <View style={styles.head}>
                    <AppText variant="bodyStrong" style={{ flex: 1 }}>{e.headword}</AppText>
                    {e.cefr ? <CefrBadge level={e.cefr} small /> : null}
                  </View>
                  {e.simple_definition ? <AppText variant="body" color={colors.onSurfaceTertiary}>{e.simple_definition}</AppText> : null}
                  {e.grammar ? <AppText variant="caption" color={colors.muted}>{e.grammar}</AppText> : null}
                  <AppText variant="caption" color={colors.muted}>
                    {[e.register && e.register !== 'neutral' ? e.register[0].toUpperCase() + e.register.slice(1) : null, e.state_label]
                      .filter(Boolean).join(' · ')}
                  </AppText>
                </Pressable>
              ))}
            </View>
          </View>
        )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8 },
  section: { marginTop: t.spacing.xl, gap: 8 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border,
    padding: t.spacing.lg, gap: 4 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8 },
}));
