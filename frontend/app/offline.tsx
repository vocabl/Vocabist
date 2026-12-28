import React, { useCallback, useEffect, useState } from 'react';
import { Alert, Pressable, View } from 'react-native';
import { useRouter, type Href } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { Icon } from '@/src/components/Icon';
import { EmptyState } from '@/src/components/EmptyState';
import { useToast } from '@/src/components/Toast';
import { ScrollView } from '@/src/components/Scrollable';
import { api } from '@/src/api/client';
import { useAuth } from '@/src/auth/AuthContext';
import { getOrCreateDeviceId, offlineDb, syncCoordinator } from '@/src/offline/adapter';
import { checkOfflineGameEligibility, computeLocalChecksum, OFFLINE_GAME_MIN_WORDS } from '@/src/offline/engine';
import type { OfflinePack, OfflineStorageSummary, SyncConflictRecord, SyncState } from '@/src/offline/types';

type RemotePackMeta = {
  pack_id: string;
  name: string;
  kind: 'curated' | 'personal_collection' | 'exam';
  word_count: number;
  version: number;
  size_bytes: number;
  integrity_hash: string | null;
  review_status: string;
};

const STATE_LABELS: Record<SyncState, string> = {
  offline: 'Offline',
  online: 'Online',
  syncing: 'Syncing…',
  synced: 'Synced',
  pending: 'Pending changes',
  failed: 'Sync failed',
  requires_attention: 'Needs attention',
  auth_required: 'Sign in required',
  downloading: 'Downloading…',
};

export default function OfflineHubScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const { user } = useAuth();
  const userId = user?.user_id || '';

  const [syncState, setSyncState] = useState<SyncState>('online');
  const [localPacks, setLocalPacks] = useState<OfflinePack[]>([]);
  const [summary, setSummary] = useState<OfflineStorageSummary | null>(null);
  const [busyPack, setBusyPack] = useState<string | null>(null);

  const refreshLocal = useCallback(async () => {
    if (!userId) return;
    const [packs, sum] = await Promise.all([offlineDb.listPacks(userId), offlineDb.getSummary(userId)]);
    setLocalPacks(packs);
    setSummary(sum);
  }, [userId]);

  useEffect(() => {
    let active = true;
    if (!userId) return;
    (async () => {
      const [packs, sum] = await Promise.all([offlineDb.listPacks(userId), offlineDb.getSummary(userId)]);
      if (!active) return;
      setLocalPacks(packs);
      setSummary(sum);
    })();
    return () => { active = false; };
  }, [userId]);

  const remotePacksQ = useQuery({
    queryKey: ['sync', 'packs'],
    queryFn: () => api<{ packs: RemotePackMeta[] }>('/sync/packs'),
    enabled: Boolean(userId),
  });

  const conflictsQ = useQuery({
    queryKey: ['sync', 'conflicts'],
    queryFn: () => api<{ total: number; conflicts: SyncConflictRecord[] }>('/sync/conflicts?status=open'),
    enabled: Boolean(userId),
  });

  const runSync = async () => {
    if (!userId) return;
    setSyncState('syncing');
    try {
      const deviceId = await getOrCreateDeviceId();
      const res = await syncCoordinator.syncNow({
        userId,
        deviceId,
        online: true,
        transport: {
          push: (body) => api('/sync/push', { method: 'POST', body }),
          pull: ({ device_id, cursor, limit }) =>
            api(`/sync/pull?device_id=${encodeURIComponent(device_id)}&cursor=${cursor}&limit=${limit}`),
        },
      });
      setSyncState(res.state);
      await refreshLocal();
      qc.invalidateQueries({ queryKey: ['sync'] });
      qc.invalidateQueries({ queryKey: ['library'] });
      toast.show(`Sync complete (${res.pushed} pushed, ${res.pulled} pulled)`, res.conflicts > 0 ? 'info' : 'success');
    } catch {
      setSyncState('failed');
      toast.show('Could not reach server. Pending work stays saved locally.', 'error');
    }
  };

  const retryFailedOps = async () => {
    if (!userId) return;
    const count = await offlineDb.retryFailed(userId);
    await refreshLocal();
    if (count > 0) {
      toast.show(`Queued ${count} operation${count === 1 ? '' : 's'} for retry`, 'info');
      void runSync();
    }
  };

  const downloadPack = async (packId: string) => {
    if (!userId || busyPack) return;
    setBusyPack(packId);
    setSyncState('downloading');
    try {
      const data = await api<OfflinePack>(`/sync/packs/${encodeURIComponent(packId)}`);
      const words = Array.isArray(data.words) ? data.words : [];
      const saved: OfflinePack = {
        ...data,
        words,
        word_count: words.length,
        size_bytes: JSON.stringify(words).length,
        integrity_hash: data.integrity_hash || computeLocalChecksum(words),
      };
      await offlineDb.savePackAtomic(userId, saved);
      await refreshLocal();
      setSyncState('online');
      toast.show(`Downloaded "${saved.name}" (${saved.word_count} words)`, 'success');
    } catch {
      setSyncState('failed');
      toast.show('Download failed. Previous valid pack was kept intact.', 'error');
    } finally {
      setBusyPack(null);
    }
  };

  const removePack = (pack: OfflinePack) => {
    Alert.alert('Remove offline pack?', `Delete local copy of "${pack.name}"? Pending reviews stay safe.`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Remove',
        style: 'destructive',
        onPress: async () => {
          const res = await offlineDb.removePack(userId, pack.pack_id);
          if (!res.removed && res.reason === 'pack_in_use_by_active_session') {
            toast.show('Pack is in use by an active session', 'info');
            return;
          }
          await refreshLocal();
          toast.show('Pack removed', 'info');
        },
      },
    ]);
  };

  const resolveConflict = async (conflictId: string, resolution: 'keep_server' | 'keep_local' | 'merge') => {
    try {
      await api(`/sync/conflicts/${conflictId}/resolve`, { method: 'POST', body: { resolution } });
      qc.invalidateQueries({ queryKey: ['sync', 'conflicts'] });
      qc.invalidateQueries({ queryKey: ['library'] });
      toast.show('Conflict resolved', 'success');
    } catch {
      toast.show('Could not resolve conflict', 'error');
    }
  };

  const downloadedWords = localPacks.flatMap((p) => p.words);
  const openConflicts = conflictsQ.data?.conflicts || [];
  const kb = Math.round((summary?.estimated_bytes || 0) / 1024);

  return (
    <View style={[styles.container, { paddingTop: insets.top + 12 }]} testID="offline-hub-screen">
      <View style={styles.topBar}>
        <Pressable onPress={() => router.back()} style={{ padding: 4 }} accessibilityLabel="Go back">
          <Icon name="arrow-left" size={22} color={colors.onSurface} />
        </Pressable>
        <AppText size={17} weight="semibold" color={colors.onSurface} style={{ flex: 1 }}>
          Offline & Sync
        </AppText>
        <View style={styles.statePill}>
          <AppText size={11} weight="medium" color={colors.brand}>{STATE_LABELS[syncState]}</AppText>
        </View>
      </View>

      <ScrollView contentContainerStyle={styles.body}>
        {/* Storage & Sync Status Summary */}
        <View style={styles.card}>
          <AppText variant="overline" color={colors.accent}>Sync Status & Storage</AppText>
          <View style={styles.statsRow}>
            <Stat label="Packs" value={`${summary?.pack_count || 0}`} colors={colors} />
            <Stat label="Words" value={`${summary?.total_words || 0}`} colors={colors} />
            <Stat label="Pending" value={`${summary?.pending_ops || 0}`} colors={colors} />
            <Stat label="Size" value={`${kb} KB`} colors={colors} />
          </View>
          <AppText size={11} color={colors.muted}>
            Last sync: {summary?.last_sync_at ? summary.last_sync_at.slice(0, 19).replace('T', ' ') : 'Not synced yet'} · FSRS-6 remains server-authoritative.
          </AppText>
          <View style={styles.actionRow}>
            <Button label="Sync now" icon="sync" size="md" onPress={runSync} testID="offline-sync-now-btn" />
            {(summary?.failed_ops || 0) > 0 ? (
              <Button label={`Retry failed (${summary?.failed_ops})`} variant="secondary" size="md" onPress={retryFailedOps} />
            ) : null}
          </View>
        </View>

        {/* Conflicts */}
        {openConflicts.length > 0 ? (
          <View style={styles.card}>
            <AppText variant="overline" color={colors.accent}>Conflicts Requiring Review ({openConflicts.length})</AppText>
            {openConflicts.map((c) => (
              <View key={c.id} style={styles.subCard}>
                <AppText size={13} weight="semibold" color={colors.onSurface}>{c.reason}</AppText>
                <AppText size={11} color={colors.muted}>
                  Server: {String(c.server_payload?.personal_notes || '—')}
                </AppText>
                <AppText size={11} color={colors.muted}>
                  Local: {String(c.local_payload?.personal_notes || '—')}
                </AppText>
                <View style={styles.actionRow}>
                  <Button label="Keep server" variant="secondary" size="md" onPress={() => resolveConflict(c.id, 'keep_server')} />
                  <Button label="Keep local" variant="secondary" size="md" onPress={() => resolveConflict(c.id, 'keep_local')} />
                  <Button label="Merge both" size="md" onPress={() => resolveConflict(c.id, 'merge')} />
                </View>
              </View>
            ))}
          </View>
        ) : null}

        {/* Downloaded Packs */}
        <View style={{ gap: 8 }}>
          <AppText variant="overline" color={colors.muted}>Downloaded Packs</AppText>
          {localPacks.length === 0 ? (
            <EmptyState
              icon="cloud-download-outline"
              title="No offline packs downloaded"
              description="Download a pack below to study, review, and play games without a connection."
            />
          ) : (
            localPacks.map((p) => (
              <View key={p.pack_id} style={styles.rowCard}>
                <View style={{ flex: 1 }}>
                  <AppText size={15} weight="semibold" color={colors.onSurface}>{p.name}</AppText>
                  <AppText size={12} color={colors.muted}>
                    {p.word_count} words · v{p.version} · {Math.round(p.size_bytes / 1024)} KB · Verified
                  </AppText>
                </View>
                <Pressable onPress={() => removePack(p)} hitSlop={8} accessibilityLabel={`Remove ${p.name}`}>
                  <Icon name="trash-can-outline" size={20} color={colors.muted} />
                </Pressable>
              </View>
            ))
          )}
        </View>

        {/* Available Remote Packs */}
        <View style={{ gap: 8 }}>
          <AppText variant="overline" color={colors.muted}>Available for Download</AppText>
          {(remotePacksQ.data?.packs || []).map((rp) => {
            const installed = localPacks.some((lp) => lp.pack_id === rp.pack_id);
            return (
              <View key={rp.pack_id} style={styles.rowCard}>
                <View style={{ flex: 1 }}>
                  <AppText size={15} weight="semibold" color={colors.onSurface}>{rp.name}</AppText>
                  <AppText size={12} color={colors.muted}>
                    {rp.word_count} words · {rp.kind === 'curated' ? 'Approved pack' : 'Personal collection'}
                  </AppText>
                </View>
                <Button
                  label={busyPack === rp.pack_id ? 'Saving…' : installed ? 'Update' : 'Download'}
                  variant={installed ? 'secondary' : 'primary'}
                  size="md"
                  onPress={() => downloadPack(rp.pack_id)}
                />
              </View>
            );
          })}
        </View>

        {/* Offline Games Readiness */}
        <View style={styles.card}>
          <AppText variant="overline" color={colors.muted}>Offline Games Readiness</AppText>
          <View style={styles.gameGrid}>
            {Object.keys(OFFLINE_GAME_MIN_WORDS).map((gid) => {
              const info = checkOfflineGameEligibility(downloadedWords, gid);
              return (
                <Pressable
                  key={gid}
                  disabled={!info.ready}
                  onPress={() => router.push(`/games/play/${gid}` as Href)}
                  style={[styles.gameTile, !info.ready && { opacity: 0.55 }]}
                >
                  <AppText size={12} weight="semibold" color={info.ready ? colors.brand : colors.muted}>
                    {gid.replace('_', ' ')}
                  </AppText>
                  <AppText size={10} color={colors.muted}>
                    {info.ready ? 'Ready offline' : `Need ${info.min_required}`}
                  </AppText>
                </Pressable>
              );
            })}
          </View>
        </View>
      </ScrollView>
    </View>
  );
}

function Stat({ label, value, colors }: { label: string; value: string; colors: any }) {
  return (
    <View style={{ alignItems: 'center', flex: 1 }}>
      <AppText size={18} weight="semibold" color={colors.brand}>{value}</AppText>
      <AppText size={10} color={colors.muted}>{label}</AppText>
    </View>
  );
}

const useStyles = makeStyles((t) => ({
  container: { flex: 1, backgroundColor: t.colors.surface },
  topBar: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 10,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  statePill: {
    paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary,
  },
  body: {
    paddingHorizontal: t.layout.screenPadding, paddingBottom: 32, gap: 14,
    width: '100%', maxWidth: t.layout.maxContentWidth, alignSelf: 'center',
  },
  card: {
    padding: 14, borderRadius: 14, gap: 8,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  subCard: {
    padding: 10, borderRadius: 10, gap: 6,
    backgroundColor: t.colors.surface, borderWidth: 1, borderColor: t.colors.border,
  },
  statsRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 4 },
  actionRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  rowCard: {
    flexDirection: 'row', alignItems: 'center', gap: 10,
    padding: 14, borderRadius: 14,
    backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border,
  },
  gameGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  gameTile: {
    width: '48%', padding: 10, borderRadius: 10,
    borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface,
  },
}));
