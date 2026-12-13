import React, { useState } from 'react';
import { Alert, View, Pressable, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Card } from '@/src/components/Card';
import { Chip } from '@/src/components/Chip';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { adminApi, RouteInfo } from '@/src/api/admin';
import { ApiError } from '@/src/api/client';
import { AdminHeader, Loading, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import {
  addToChain, chainProblems, eligibleModels, moveInChain, policyText, removeFromChain, sameChain, type ChainModel,
} from '@/src/utils/aiAdmin';

/**
 * Task routing. Every task has a primary model and ordered fallbacks. An admin can reorder, remove and add
 * models for a task; the server validates the chain (capability, retired or blocked models, duplicates,
 * embedding routes) and records who changed it. "Use default routing" removes the override.
 */
export default function AdminRouting() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-routing'], queryFn: adminApi.routing });
  const mq = useQuery({ queryKey: ['admin-models'], queryFn: adminApi.models });
  const routes = q.data?.routing ?? [];
  const models: ChainModel[] = (mq.data?.models ?? []).map((m) => ({
    key: m.key, display_name: m.display_name, capabilities: m.capabilities, lifecycle: m.lifecycle, routable: m.routable,
    retired: m.retired ?? null, routing_blockers: m.routing_blockers,
  }));

  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startEdit = (r: RouteInfo) => { setEditing(r.task); setDraft(r.chain.slice()); setError(null); };
  const cancel = () => { setEditing(null); setDraft([]); setError(null); };

  const send = async (r: RouteInfo, chain: string[], enabled: boolean) => {
    setSaving(true);
    setError(null);
    try {
      await adminApi.setRouting(r.task, chain, enabled, r.version);
      await q.refetch();
      cancel();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The change could not be saved.');
    } finally {
      setSaving(false);
    }
  };

  const save = (r: RouteInfo) => {
    const problems = chainProblems(r.task, r.required_capability, draft, models);
    if (problems.length) { setError(problems.join(' ')); return; }
    Alert.alert(
      `Change routing for ${r.task.replace(/_/g, ' ')}?`,
      `New order: ${draft.join(' → ')}. It applies immediately to every request for this task.`,
      [{ text: 'Cancel', style: 'cancel' }, { text: 'Save', onPress: () => { void send(r, draft, true); } }],
    );
  };

  const resetToDefault = (r: RouteInfo) => {
    Alert.alert(
      `Use default routing for ${r.task.replace(/_/g, ' ')}?`,
      'The custom order is removed and the built-in chain is used again.',
      [{ text: 'Cancel', style: 'cancel' }, { text: 'Use default', onPress: () => { void send(r, [], false); } }],
    );
  };

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="Task Routing" subtitle="Primary → fallback chain per task" />
      <AppText size={12} color={c.muted} style={{ marginBottom: 4 }}>
        Each task routes to its primary model, then falls back on timeout, rate limit, provider error or malformed output. Every fallback is
        logged and counted in AI Usage. The server validates every change and records who made it.
      </AppText>
      {q.isLoading ? <Loading /> : routes.map((r) => {
        const isEditing = editing === r.task;
        const shown = isEditing ? draft : r.chain;
        const candidates = isEditing ? eligibleModels(r.required_capability, models, draft) : [];
        const detail = (key: string) => r.chain_detail?.find((d) => d.key === key);
        return (
          <Card key={r.task} padded style={{ gap: 8 }} testID={`route-${r.task}`}>
            <View style={rowStyles.head}>
              <AppText weight="semibold" size={14}>{r.task.replace(/_/g, ' ')}</AppText>
              <Tag label={r.required_capability} tone="brand" />
            </View>

            <View style={isEditing ? rowStyles.editList : rowStyles.chain}>
              {shown.map((m, i) => (
                <View key={m + i} style={isEditing ? rowStyles.editRow : rowStyles.chainItem}>
                  <View style={[rowStyles.pill, i === 0 && { backgroundColor: c.brand, borderColor: c.brand }, r.invalid_models.includes(m) && rowStyles.invalidPill]}>
                    <AppText size={11} weight="medium" color={i === 0 ? c.onBrand : c.onSurfaceTertiary}>
                      {i === 0 ? '★ ' : ''}{m}{!isEditing && detail(m)?.timeout_s ? ` · ${detail(m)?.timeout_s} s` : ''}
                    </AppText>
                  </View>
                  {isEditing ? (
                    <View style={rowStyles.editActions}>
                      <Pressable onPress={() => setDraft(moveInChain(draft, i, -1))} disabled={i === 0} hitSlop={8}
                        accessibilityLabel={`Move ${m} up`} testID={`route-up-${r.task}-${m}`}>
                        <Icon name="arrow-up" size={18} color={i === 0 ? c.borderStrong : c.onSurface} />
                      </Pressable>
                      <Pressable onPress={() => setDraft(moveInChain(draft, i, 1))} disabled={i === draft.length - 1} hitSlop={8}
                        accessibilityLabel={`Move ${m} down`} testID={`route-down-${r.task}-${m}`}>
                        <Icon name="arrow-down" size={18} color={i === draft.length - 1 ? c.borderStrong : c.onSurface} />
                      </Pressable>
                      <Pressable onPress={() => setDraft(removeFromChain(draft, i))} hitSlop={8}
                        accessibilityLabel={`Remove ${m}`} testID={`route-remove-${r.task}-${m}`}>
                        <Icon name="close" size={18} color={c.error} />
                      </Pressable>
                    </View>
                  ) : i < shown.length - 1 ? <Icon name="arrow-right" size={14} color={c.muted} /> : null}
                </View>
              ))}
            </View>

            {r.invalid_models.length > 0 ? (
              <AppText size={11} color={c.error}>Invalid for this task: {r.invalid_models.join(', ')}</AppText>
            ) : null}
            {(r.warnings ?? []).map((w) => (
              <AppText key={w} size={11} color={c.warning} testID={`route-warning-${r.task}`}>{w}</AppText>
            ))}
            {!isEditing ? (
              <>
                <AppText size={11} color={c.muted}>{policyText(r.policy)}</AppText>
                <View style={rowStyles.actions}>
                  {r.is_override ? <AppText size={10} color={c.muted}>custom override</AppText> : <AppText size={10} color={c.muted}>default</AppText>}
                  <Pressable onPress={() => startEdit(r)} hitSlop={8} testID={`route-edit-${r.task}`} accessibilityLabel={`Edit routing for ${r.task}`}>
                    <AppText size={12} weight="medium" color={c.brand}>Edit</AppText>
                  </Pressable>
                </View>
              </>
            ) : (
              <View style={{ gap: 8 }}>
                {candidates.length > 0 ? (
                  <>
                    <AppText size={11} color={c.muted}>Add a model</AppText>
                    <View style={rowStyles.chain}>
                      {candidates.map((m) => (
                        <Chip key={m.key} label={`+ ${m.display_name}`} onPress={() => setDraft(addToChain(draft, m.key))}
                          testID={`route-add-${r.task}-${m.key}`} />
                      ))}
                    </View>
                  </>
                ) : null}
                {error ? <InlineNotice message={error} testID="route-error" /> : null}
                <View style={rowStyles.buttons}>
                  <Button label="Save" size="md" loading={saving} disabled={sameChain(draft, r.chain)} onPress={() => save(r)} testID={`route-save-${r.task}`} />
                  <Button label="Cancel" size="md" variant="ghost" disabled={saving} onPress={cancel} />
                  {r.is_override ? <Button label="Use default routing" size="md" variant="secondary" disabled={saving} onPress={() => resetToDefault(r)} /> : null}
                </View>
              </View>
            )}
          </Card>
        );
      })}
    </ScrollView>
  );
}

const rowStyles = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  chain: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6 },
  chainItem: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  editList: { gap: 6 },
  editRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  editActions: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  actions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  pill: { paddingHorizontal: 8, paddingVertical: 4, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(135,146,165,0.45)', backgroundColor: 'rgba(135,146,165,0.16)' },
  invalidPill: { borderColor: 'rgba(181,77,77,0.9)', backgroundColor: 'rgba(181,77,77,0.14)' },
});
