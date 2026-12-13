import React, { useState } from 'react';
import { Alert, View, StyleSheet } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery } from '@tanstack/react-query';
import { useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Card } from '@/src/components/Card';
import { Input } from '@/src/components/Input';
import { InlineNotice } from '@/src/components/InlineNotice';
import { adminApi, type AiBudget } from '@/src/api/admin';
import { ApiError } from '@/src/api/client';
import { AdminHeader, Loading, KeyValue, Tag, adminStyles } from '@/src/components/admin/AdminUI';
import { ScrollView } from '@/src/components/Scrollable';
import {
  budgetChangeCheck, budgetSourceLabel, budgetsShared, budgetState, budgetUsePercent, effectiveBudgetSource, remainingTokens, resetText,
  stateErrorText, tokensText,
} from '@/src/utils/aiAdmin';

/**
 * AI Budgets: the daily token budget of every AI task, read from the shared PostgreSQL ledger (H-1).
 * Changes go through PUT /admin/ai/budgets with the version this screen showed, so a stale screen can never
 * overwrite a newer limit (the server answers 409 and the screen reloads). Nothing is changed locally.
 */
export default function AdminBudgets() {
  const styles = adminStyles();
  const { colors: c } = useTheme();
  const insets = useSafeAreaInsets();
  const q = useQuery({ queryKey: ['admin-budgets'], queryFn: adminApi.budgets, refetchInterval: 15000 });
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const d = q.data;
  const loadError = q.error instanceof ApiError ? stateErrorText(q.error.status, q.error.message, q.error.detail) : null;

  const start = (b: AiBudget) => { setEditing(b.task); setText(b.daily_limit ? String(b.daily_limit) : '0'); setError(null); setWarning(null); };
  const cancel = () => { setEditing(null); setText(''); setError(null); setWarning(null); };

  const send = async (b: AiBudget, value: number) => {
    setSaving(true);
    setError(null);
    try {
      await adminApi.setBudget(b.task, value, b.version ?? 0);
      await q.refetch();
      cancel();
    } catch (e) {
      if (e instanceof ApiError) {
        setError(stateErrorText(e.status, e.message, e.detail));
        if (e.status === 409) { await q.refetch(); }
      } else {
        setError('The limit could not be saved.');
      }
    } finally {
      setSaving(false);
    }
  };

  const save = (b: AiBudget) => {
    const check = budgetChangeCheck(b, text);
    if (!check.ok) { setError(check.error); return; }
    setWarning(check.warning ?? null);
    const scope = budgetsShared(d) ? ' It applies at once on every server instance.' : ' It applies to this server instance.';
    Alert.alert(`Change the ${b.task.replace(/_/g, ' ')} budget?`, `${check.summary}${scope}${check.warning ? `\n\n${check.warning}` : ''}`,
      [{ text: 'Cancel', style: 'cancel' }, { text: 'Save', onPress: () => { void send(b, check.value); } }]);
  };

  return (
    <ScrollView style={styles.scroll} contentContainerStyle={[styles.content, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 40 }]}>
      <AdminHeader title="AI Budgets" subtitle="Daily token limits per task (UTC day)" />
      {loadError ? <InlineNotice message={loadError} testID="budgets-load-error" /> : null}
      {q.isLoading ? <Loading /> : d ? (
        <>
          <Card padded style={{ gap: 4 }} testID="budgets-scope">
            <KeyValue k="Scope" v={budgetsShared(d) ? 'Shared by every server instance' : 'This server instance only'} color={budgetsShared(d) ? c.success : c.warning} />
            <KeyValue k="UTC day" v={d.day ?? '—'} />
            <AppText size={12} color={c.muted}>{resetText(d.resets_at)}</AppText>
            {d.scope ? <AppText size={11} color={c.muted}>{d.scope}</AppText> : null}
            <AppText size={11} color={c.muted}>{d.note}</AppText>
          </Card>
          {d.budgets.map((b) => {
            const pct = budgetUsePercent(b);
            const state = budgetState(b);
            const source = effectiveBudgetSource(b);
            // the server's figure when it sends one; computed the same way for an older backend
            const remaining = typeof b.remaining === 'number' ? b.remaining : remainingTokens(b.daily_limit, b.used_today, b.reserved_now);
            const isEditing = editing === b.task;
            return (
              <Card key={b.task} padded style={{ gap: 4 }} testID={`budget-${b.task}`}>
                <View style={s.head}>
                  <AppText weight="semibold" size={14} style={{ flex: 1 }}>{b.task.replace(/_/g, ' ')}</AppText>
                  {state === 'exhausted' ? <Tag label="Exhausted" tone="warn" /> : state === 'near_limit' ? <Tag label="Near the limit" tone="warn" /> : null}
                  <Tag label={budgetSourceLabel(source)} tone={source === 'admin' ? 'brand' : 'neutral'} />
                </View>
                <KeyValue k="Daily limit" v={b.daily_limit === null ? 'No limit' : `${tokensText(b.daily_limit)} tokens`} />
                <KeyValue k="Used today" v={tokensText(b.used_today)} />
                <KeyValue k="Reserved now (calls in flight)" v={`${tokensText(b.reserved_now ?? 0)} (${b.open_reservations ?? 0} open)`} />
                <KeyValue k="Remaining" v={remaining === null ? '—' : tokensText(remaining)} color={state === 'exhausted' ? c.error : undefined} />
                <KeyValue k="Saved version" v={b.version ? String(b.version) : 'none (not saved by an admin)'} />
                {pct !== null ? (
                  <View style={s.track}><View style={[s.fill, { width: `${pct}%`, backgroundColor: pct >= 100 ? c.error : pct >= 80 ? c.warning : c.brand }]} /></View>
                ) : null}
                {b.editable === false ? (
                  <AppText size={11} color={c.muted}>Set on the server (environment or built-in default); not editable here.</AppText>
                ) : isEditing ? (
                  <View style={{ gap: 8, marginTop: 6 }}>
                    <Input label="Daily tokens (0 = no limit)" keyboardType="number-pad" value={text} onChangeText={setText} testID={`budget-input-${b.task}`} />
                    {warning ? <InlineNotice tone="info" message={warning} /> : null}
                    {error ? <InlineNotice message={error} testID="budget-error" /> : null}
                    <View style={s.buttons}>
                      <Button label="Save" size="md" loading={saving} onPress={() => save(b)} testID={`budget-save-${b.task}`} />
                      <Button label="Cancel" size="md" variant="ghost" disabled={saving} onPress={cancel} />
                    </View>
                  </View>
                ) : (
                  <View style={s.buttons}>
                    <Button label="Change limit" size="md" variant="secondary" onPress={() => start(b)} testID={`budget-edit-${b.task}`} />
                  </View>
                )}
              </Card>
            );
          })}
        </>
      ) : null}
    </ScrollView>
  );
}

const s = StyleSheet.create({
  head: { flexDirection: 'row', alignItems: 'center', gap: 6, flexWrap: 'wrap' },
  buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 6 },
  track: { height: 8, borderRadius: 4, backgroundColor: 'rgba(135,146,165,0.16)', overflow: 'hidden', marginTop: 4 },
  fill: { height: '100%', borderRadius: 4 },
});
