import React, { useEffect, useState } from 'react';
import { View, Pressable } from 'react-native';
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
import { playContentText, stopAudio, type PlaySource } from '@/src/utils/audio';
import {
  audioSourceNote, drillSpeakHref, partLabels, repeatLine, soundLabel, type DrillDetail,
} from '@/src/utils/contentV2';

/**
 * One Listen and Repeat drill. Each part (the target, the contrasting words, the examples) can be
 * heard at normal speed or slower; the learner says it aloud and counts repeats. Recording and
 * pronunciation feedback happen on the speaking screen, which sends a recording only when the
 * learner taps Send and only when the server has a speech assessment provider. "I'm done" records
 * that the drill was practised: no XP, no word progress, not part of the daily goal.
 */
export default function DrillScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <DrillContent key={String(id ?? '')} id={String(id ?? '')} />;
}

function DrillContent({ id }: { id: string }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['drill', id], queryFn: () => api<{ drill: DrillDetail }>(`/drills/${id}`), enabled: Boolean(id) });
  const d = q.data?.drill;
  const [repeats, setRepeats] = useState(0);
  const [playing, setPlaying] = useState<number | null>(null);
  const [source, setSource] = useState<PlaySource | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => () => stopAudio(), []);

  const listen = async (part: number, slow: boolean) => {
    if (!d || playing !== null) return;
    setPlaying(part);
    const s = await playContentText(`/drills/${id}/audio?part=${part}`, d.parts[part], d.audio.available, slow, true);
    setSource(s);
    if (s === 'none') toast.show('Audio could not play on this phone.', 'error');
    setPlaying(null);
  };

  const done = async () => {
    if (saving || saved) return;
    setSaving(true);
    try {
      await api(`/drills/${id}/practised`, { method: 'POST', body: { repeats: Math.max(1, Math.min(50, repeats)), recorded: false } });
      setSaved(true);
      qc.invalidateQueries({ queryKey: ['drills'] });
    } catch { toast.show('Could not save. Please try again.', 'error'); }
    finally { setSaving(false); }
  };

  const back = (
    <Pressable onPress={() => { stopAudio(); if (router.canGoBack()) router.back(); else router.replace('/drills' as Href); }} hitSlop={8}
      accessibilityRole="button" accessibilityLabel="Back" style={styles.back} testID="drill-back">
      <Icon name="chevron-left" size={28} color={colors.onSurface} />
    </Pressable>
  );
  if (q.isLoading) return <Screen testID="drill-screen">{back}<Skeleton height={200} /></Screen>;
  if (q.isError) {
    return (
      <Screen testID="drill-screen">{back}
        <EmptyState icon="cloud-off-outline" title="Could not load this drill"
          description="Check your connection and try again."
          action={{ label: 'Retry', onPress: () => { void q.refetch(); } }} testID="drill-error" />
      </Screen>
    );
  }
  if (!d) {
    return (
      <Screen testID="drill-screen">{back}
        <EmptyState icon="alert-circle-outline" title="This drill isn't available"
          action={{ label: 'All drills', onPress: () => router.replace('/drills' as Href) }} testID="drill-error" />
      </Screen>
    );
  }
  const labels = partLabels(d);
  const sound = soundLabel(d.sound);
  const notes: [string, string | undefined][] = [
    ['Stress', d.stress], ['Pattern', d.pattern], ['Full form', d.full_form], ['Said as', d.reduced_form], ['Syllables', d.syllables]];

  return (
    <Screen testID="drill-screen">
      {back}
      <View style={styles.meta}>
        <CefrBadge level={d.level} small />
        <AppText variant="caption" color={colors.muted}>{d.focus_label ?? d.focus}</AppText>
      </View>
      <AppText variant="display" accessibilityRole="header" style={{ marginTop: 6 }} testID="drill-text">{d.text}</AppText>
      {sound ? <AppText variant="body" color={colors.onSurfaceTertiary} testID="drill-sound">{`Sound: ${sound}`}</AppText> : null}
      {notes.filter(([, v]) => !!v).map(([k, v]) => (
        <AppText key={k} variant="caption" color={colors.muted}>{`${k}: ${v}`}</AppText>
      ))}
      {d.tip ? (
        <View style={styles.tip} testID="drill-tip">
          <AppText variant="overline" color={colors.onSurfaceTertiary}>Tip</AppText>
          <AppText variant="body" style={{ lineHeight: 22 }}>{d.tip}</AppText>
        </View>
      ) : null}

      <View style={styles.section} testID="drill-parts">
        <SectionHeader title="Listen, then say it" subtitle={source === 'device' ? 'Playing with your phone’s own voice.' : audioSourceNote(d.audio)} />
        {d.parts.map((p, i) => (
          <View key={i} style={[styles.part, playing === i && { borderColor: colors.brand }]} testID={`drill-part-${i}`}>
            <AppText variant="overline" color={colors.onSurfaceTertiary}>{labels[i] ?? 'Say this'}</AppText>
            <AppText variant={i === 0 ? 'title' : 'body'}>{p}</AppText>
            <View style={styles.row}>
              <Pressable onPress={() => listen(i, false)} disabled={playing !== null} accessibilityRole="button"
                accessibilityLabel={`Listen: ${p}`} style={styles.action} testID={`drill-listen-${i}`}>
                <Icon name="volume-high" size={20} color={colors.brand} />
                <AppText variant="label" color={colors.brand}>Listen</AppText>
              </Pressable>
              <Pressable onPress={() => listen(i, true)} disabled={playing !== null} accessibilityRole="button"
                accessibilityLabel={`Listen slowly: ${p}`} style={styles.action} testID={`drill-slow-${i}`}>
                <AppText variant="label" color={colors.brand}>Slower</AppText>
              </Pressable>
              <Pressable onPress={() => { stopAudio(); router.push(drillSpeakHref(d.id, i, p) as Href); }} accessibilityRole="button"
                accessibilityLabel={`Record yourself saying: ${p}`} style={styles.action} testID={`drill-record-${i}`}>
                <Icon name="microphone-outline" size={20} color={colors.brand} />
                <AppText variant="label" color={colors.brand}>Record</AppText>
              </Pressable>
            </View>
          </View>
        ))}
      </View>

      <View style={styles.section} testID="drill-repeat">
        <SectionHeader title="Repeat it aloud" subtitle="Say each part three to five times. Slow first, then normal speed." />
        <AppText variant="bodyStrong" accessibilityLiveRegion="polite" testID="drill-repeats">{repeatLine(repeats)}</AppText>
        <View style={styles.row}>
          <Button label="I said it" icon="plus" variant="secondary" size="md" onPress={() => setRepeats((n) => Math.min(50, n + 1))}
            style={{ flex: 1 }} testID="drill-repeat-add" />
          <Button label={saved ? 'Saved' : 'I’m done'} icon="check" size="md" loading={saving} disabled={saved || repeats < 1}
            onPress={done} style={{ flex: 1 }} testID="drill-done" />
        </View>
        <AppText variant="caption" color={colors.muted}>
          This drill does not change your progress or daily goal. Recording happens only when you tap Record and then Record again on the next screen.
        </AppText>
      </View>
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  back: { width: 44, height: 44, justifyContent: 'center', marginBottom: 8 },
  meta: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  tip: { marginTop: t.spacing.lg, padding: t.spacing.lg, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceTertiary, gap: 6 },
  section: { marginTop: t.spacing.xl, gap: 8 },
  part: { padding: t.spacing.md, borderRadius: t.radius.md, backgroundColor: t.colors.surfaceSecondary, borderWidth: 1,
    borderColor: t.colors.border, gap: 4 },
  row: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md, flexWrap: 'wrap' },
  action: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44 },
}));
