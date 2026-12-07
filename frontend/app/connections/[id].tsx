import React, { useState } from 'react';
import { View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Icon } from '@/src/components/Icon';
import { Screen } from '@/src/components/Screen';
import { SectionHeader } from '@/src/components/SectionHeader';
import { Skeleton } from '@/src/components/Skeleton';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { api, ApiError } from '@/src/api/client';
import { canAdd, connectionSummary, stateTone, type ConnectionItem, type Connections } from '@/src/utils/graph';

type Paths = { available: boolean; active_id: string | null };

/**
 * Connected words: the validated relationships of one word (similar, opposite, often
 * confused, related, same family, same topic), each with why it is connected and the
 * learner's own status. A structured list, not a decorative graph: it reads well on a phone.
 */
export default function ConnectionsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useQuery({ queryKey: ['connections', id], queryFn: () => api<Connections>(`/words/${id}/connections`) });
  const pathsQ = useQuery({ queryKey: ['paths'], queryFn: () => api<Paths>('/paths'), staleTime: 60_000 });
  const [busy, setBusy] = useState<string | null>(null);
  const activePath = pathsQ.data?.available ? pathsQ.data.active_id : null;

  const addToPath = async (it: ConnectionItem) => {
    if (!activePath) return;
    setBusy(it.id);
    try {
      await api(`/paths/${activePath}/words`, { method: 'POST', body: { word_id: it.id } });
      toast.show(`Added “${it.headword}” to your path`, 'success');
      qc.invalidateQueries({ queryKey: ['path', activePath] });
      qc.invalidateQueries({ queryKey: ['connections', id] });
    } catch (e) {
      toast.show(e instanceof ApiError && e.status === 409 ? e.message : 'Could not add the word', 'error');
    } finally { setBusy(null); }
  };

  const save = async (it: ConnectionItem) => {
    setBusy(it.id);
    try {
      await api(`/words/${it.id}/save`, { method: 'POST' });
      toast.show(`Saved “${it.headword}”`, 'success');
      qc.invalidateQueries({ queryKey: ['connections', id] });
      qc.invalidateQueries({ queryKey: ['saved'] });
    } catch { toast.show('Could not save', 'error'); } finally { setBusy(null); }
  };

  const back = (
    <Pressable onPress={() => (router.canGoBack() ? router.back() : router.replace('/(tabs)/discover'))} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="connections-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );

  if (q.isLoading) {
    return <Screen testID="connections-screen">{back}<View style={{ gap: 12 }}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} height={56} />)}</View></Screen>;
  }
  if (q.isError || !q.data) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    return (
      <Screen testID="connections-screen">{back}
        <EmptyState icon="alert-circle-outline" title={notFound ? "This word isn't available" : "Couldn't load connections"}
          description={notFound ? 'It may have been removed.' : 'Check your connection and try again.'}
          action={notFound ? undefined : { label: 'Try again', onPress: () => q.refetch() }} testID="connections-error" />
      </Screen>
    );
  }
  const c = q.data;
  const summary = connectionSummary(c);

  return (
    <Screen testID="connections-screen" refreshing={q.isRefetching} onRefresh={() => q.refetch()}>
      {back}
      <AppText variant="overline" color={colors.onSurfaceTertiary}>Connected words</AppText>
      <AppText variant="display" accessibilityRole="header">{c.word.headword}</AppText>
      <AppText variant="body" color={colors.muted} style={{ marginTop: 4 }}>
        {`You: ${c.word.state_label}`}{summary ? ` · ${summary}` : ''}
      </AppText>

      {!c.groups.length ? (
        <AppText variant="body" color={colors.muted} style={{ marginTop: 24 }} testID="connections-empty">
          No reviewed connections for this word yet. Connections appear only when an editor has checked them.
        </AppText>
      ) : null}

      {c.groups.map((g) => (
        <View key={g.type} style={styles.section} testID={`group-${g.type}`}>
          <SectionHeader title={g.label} />
          <View style={{ gap: 10 }}>
            {g.items.map((it) => {
              const tone = stateTone(it.state);
              const chipBg = tone === 'success' ? colors.successSoft : tone === 'warning' ? colors.warningSoft : colors.neutralSoft;
              const chipFg = tone === 'success' ? colors.success : tone === 'warning' ? colors.onWarningSoft : colors.onSurfaceTertiary;
              return (
                <View key={it.id} style={styles.item} testID={`connection-${it.id}`}>
                  <Pressable onPress={() => router.push(`/word/${it.id}` as Href)} accessibilityRole="link"
                    accessibilityLabel={`${it.headword}, ${it.state_label}. ${it.reason}`} style={{ gap: 4 }}>
                    <View style={styles.itemHead}>
                      <AppText variant="bodyStrong" style={{ flex: 1 }}>{it.headword}{it.near_synonym ? ' (near)' : ''}</AppText>
                      <View style={[styles.chip, { backgroundColor: chipBg }]}>
                        <AppText variant="caption" weight="medium" color={chipFg}>{it.state_label}</AppText>
                      </View>
                    </View>
                    {it.simple_definition ? <AppText variant="body" color={colors.onSurfaceTertiary}>{it.simple_definition}</AppText> : null}
                    <AppText variant="caption" color={colors.muted}>{it.reason}</AppText>
                  </Pressable>
                  {canAdd(it.state) ? (
                    <View style={styles.actions}>
                      {activePath ? (
                        <Pressable onPress={() => addToPath(it)} disabled={busy === it.id} style={styles.action}
                          accessibilityRole="button" accessibilityLabel={`Add ${it.headword} to my learning path`} testID={`add-path-${it.id}`}>
                          <Icon name="map-marker-path" size={16} color={colors.brand} />
                          <AppText variant="label" color={colors.brand}>Add to my path</AppText>
                        </Pressable>
                      ) : null}
                      {it.state !== 'saved' ? (
                        <Pressable onPress={() => save(it)} disabled={busy === it.id} style={styles.action}
                          accessibilityRole="button" accessibilityLabel={`Save ${it.headword}`} testID={`save-${it.id}`}>
                          <Icon name="bookmark-outline" size={16} color={colors.brand} />
                          <AppText variant="label" color={colors.brand}>Save</AppText>
                        </Pressable>
                      ) : null}
                    </View>
                  ) : null}
                </View>
              );
            })}
          </View>
        </View>
      ))}

      {c.comparisons?.length ? (
        <View style={styles.section} testID="connections-comparisons">
          <SectionHeader title="Easily confused" />
          {c.comparisons.map((cmp) => (
            <Pressable key={cmp.id} onPress={() => router.push(`/comparisons/${cmp.id}` as Href)} accessibilityRole="link"
              style={styles.action} testID={`connections-compare-${cmp.id}`}>
              <Icon name="call-split" size={16} color={colors.brand} />
              <AppText variant="label" color={colors.brand}>{cmp.title}</AppText>
            </Pressable>
          ))}
        </View>
      ) : null}

      {c.collocations.length ? (
        <View style={styles.section} testID="connections-collocations">
          <SectionHeader title="Words it goes with" />
          {c.collocations.map((x) => <AppText key={x} variant="body">{`• ${x}`}</AppText>)}
        </View>
      ) : null}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  section: { marginTop: t.spacing.xl, gap: 8 },
  item: { backgroundColor: t.colors.surfaceSecondary, borderRadius: t.radius.md, borderWidth: 1, borderColor: t.colors.border, padding: t.spacing.md, gap: 8 },
  itemHead: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.sm },
  chip: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: t.radius.pill },
  actions: { flexDirection: 'row', gap: t.spacing.lg },
  action: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 36 },
}));
