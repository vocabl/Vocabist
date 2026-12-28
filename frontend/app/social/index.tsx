import React, { useState } from 'react';
import { Pressable, TextInput, View } from 'react-native';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { EmptyState } from '@/src/components/EmptyState';
import { InlineNotice } from '@/src/components/InlineNotice';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { Skeleton } from '@/src/components/Skeleton';
import { socialApi } from '@/src/api/social';

type SectionKey = 'feed' | 'discover' | 'communities' | 'shared' | 'challenges' | 'alerts' | 'profile';

const SECTIONS: { key: SectionKey; label: string }[] = [
  { key: 'feed', label: 'Feed' },
  { key: 'discover', label: 'Discover' },
  { key: 'communities', label: 'Communities' },
  { key: 'shared', label: 'Shared' },
  { key: 'challenges', label: 'Challenges' },
  { key: 'alerts', label: 'Alerts' },
  { key: 'profile', label: 'Profile' },
];

export default function SocialHubScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const [section, setSection] = useState<SectionKey>('feed');
  const [search, setSearch] = useState('');
  const [newPost, setNewPost] = useState('');
  const [commName, setCommName] = useState('');
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');

  const feedQ = useQuery({ queryKey: ['social', 'feed'], queryFn: () => socialApi.getFeed('discovery'), enabled: section === 'feed' });
  const discQ = useQuery({ queryKey: ['social', 'discover', search], queryFn: () => socialApi.discover(search), enabled: section === 'discover' });
  const commQ = useQuery({ queryKey: ['social', 'communities'], queryFn: () => socialApi.listCommunities(), enabled: section === 'communities' });
  const sharedQ = useQuery({ queryKey: ['social', 'shared'], queryFn: () => socialApi.listSharedCollections(), enabled: section === 'shared' });
  const chalQ = useQuery({ queryKey: ['social', 'challenges'], queryFn: () => socialApi.listChallenges(), enabled: section === 'challenges' });
  const boardQ = useQuery({ queryKey: ['social', 'leaderboard'], queryFn: () => socialApi.getLeaderboard(), enabled: section === 'challenges' });
  const notifQ = useQuery({ queryKey: ['social', 'notifications'], queryFn: () => socialApi.listNotifications(), enabled: section === 'alerts' });
  const profQ = useQuery({ queryKey: ['social', 'profile'], queryFn: () => socialApi.getMyProfile(), enabled: section === 'profile' });

  const postMut = useMutation({
    mutationFn: () => socialApi.postActivity({ activity_type: 'resource_shared', summary: newPost.trim() }),
    onSuccess: () => { setNewPost(''); qc.invalidateQueries({ queryKey: ['social', 'feed'] }); },
  });
  const createCommMut = useMutation({
    mutationFn: () => socialApi.createCommunity({ name: commName.trim(), category: 'general', visibility: 'public' }),
    onSuccess: () => { setCommName(''); qc.invalidateQueries({ queryKey: ['social', 'communities'] }); },
  });
  const saveProfMut = useMutation({
    mutationFn: () => socialApi.upsertProfile({
      username: username.trim() || undefined,
      display_name: displayName.trim() || undefined,
      profile_visibility: 'public',
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['social', 'profile'] }),
  });

  return (
    <Screen testID="social-hub-screen">
      <ScreenHeader title="Community" subtitle="Learners, study groups, shared decks and challenges" />
      <View style={styles.tabs}>
        {SECTIONS.map((s) => {
          const active = section === s.key;
          return (
            <Pressable
              key={s.key}
              accessibilityRole="tab"
              accessibilityState={{ selected: active }}
              onPress={() => setSection(s.key)}
              style={[styles.tab, active && styles.tabActive]}
              testID={`social-tab-${s.key}`}
            >
              <AppText variant="caption" color={active ? colors.onBrand : colors.onSurface}>{s.label}</AppText>
            </Pressable>
          );
        })}
      </View>

      {section === 'feed' && (
        <View style={styles.body}>
          <View style={styles.card}>
            <TextInput
              value={newPost}
              onChangeText={setNewPost}
              placeholder="Share a vocabulary tip or milestone..."
              placeholderTextColor={colors.muted}
              style={styles.input}
              accessibilityLabel="Share a learning update"
            />
            <Button label="Post Update" disabled={!newPost.trim() || postMut.isPending} onPress={() => postMut.mutate()} style={{ marginTop: 10 }} />
          </View>
          {feedQ.isLoading ? <Skeleton height={90} rounded={12} /> : feedQ.isError ? (
            <InlineNotice message="Feed unavailable right now." action={{ label: 'Retry', onPress: () => feedQ.refetch() }} />
          ) : (feedQ.data?.items.length ?? 0) === 0 ? (
            <EmptyState icon="account-group-outline" title="No activity yet" description="Follow learners or share your first update above." />
          ) : (
            feedQ.data!.items.map((item) => (
              <View key={item.id} style={styles.card}>
                <AppText variant="caption" color={colors.muted}>{item.activity_type.replace(/_/g, ' ')}</AppText>
                <AppText variant="body" style={{ marginTop: 4 }}>{item.summary}</AppText>
                <View style={styles.row}>
                  <Pressable onPress={() => socialApi.reactActivity(item.id, 'helpful').then(() => feedQ.refetch())}>
                    <AppText variant="caption" color={colors.brand}>Helpful ({item.reactions_count})</AppText>
                  </Pressable>
                  <AppText variant="caption" color={colors.muted}>{item.comments_count} comments</AppText>
                </View>
              </View>
            ))
          )}
        </View>
      )}

      {section === 'discover' && (
        <View style={styles.body}>
          <TextInput
            value={search}
            onChangeText={setSearch}
            placeholder="Search learners, communities, packs..."
            placeholderTextColor={colors.muted}
            style={styles.input}
          />
          {discQ.isLoading ? <Skeleton height={110} rounded={12} /> : discQ.isError ? (
            <InlineNotice message="Discovery unavailable right now." action={{ label: 'Retry', onPress: () => discQ.refetch() }} />
          ) : (
            <View style={{ gap: 10 }}>
              <AppText variant="bodyStrong">Learners ({discQ.data?.learners.length ?? 0})</AppText>
              {(discQ.data?.learners ?? []).map((l) => (
                <View key={l.user_id} style={styles.card}>
                  <AppText variant="bodyStrong">{l.display_name}</AppText>
                  <AppText variant="caption" color={colors.muted}>@{l.username}{l.is_mentor ? ' · Mentor' : ''}</AppText>
                </View>
              ))}
              <AppText variant="bodyStrong" style={{ marginTop: 8 }}>Communities ({discQ.data?.communities.length ?? 0})</AppText>
              {(discQ.data?.communities ?? []).map((c) => (
                <View key={c.id} style={styles.card}>
                  <AppText variant="bodyStrong">{c.name}</AppText>
                  <AppText variant="caption" color={colors.muted}>{c.description || c.category}</AppText>
                </View>
              ))}
            </View>
          )}
        </View>
      )}

      {section === 'communities' && (
        <View style={styles.body}>
          <View style={styles.card}>
            <TextInput
              value={commName}
              onChangeText={setCommName}
              placeholder="New community name (e.g. GRE Daily)"
              placeholderTextColor={colors.muted}
              style={styles.input}
            />
            <Button label="Create Community" disabled={commName.trim().length < 3 || createCommMut.isPending} onPress={() => createCommMut.mutate()} style={{ marginTop: 10 }} />
          </View>
          {commQ.isLoading ? <Skeleton height={90} rounded={12} /> : commQ.isError ? (
            <InlineNotice message="Communities unavailable right now." action={{ label: 'Retry', onPress: () => commQ.refetch() }} />
          ) : (commQ.data?.communities.length ?? 0) === 0 ? (
            <EmptyState icon="forum-outline" title="No communities yet" description="Create the first study group above." />
          ) : (
            commQ.data!.communities.map((c) => (
              <View key={c.id} style={styles.card}>
                <AppText variant="bodyStrong">{c.name}</AppText>
                <AppText variant="caption" color={colors.muted}>{c.description || `${c.category} · ${c.visibility}`}</AppText>
                <Button label="Join" variant="secondary" onPress={() => socialApi.joinCommunity(c.id).then(() => commQ.refetch())} style={{ marginTop: 10 }} />
              </View>
            ))
          )}
        </View>
      )}

      {section === 'shared' && (
        <View style={styles.body}>
          {sharedQ.isLoading ? <Skeleton height={90} rounded={12} /> : sharedQ.isError ? (
            <InlineNotice message="Shared collections unavailable." action={{ label: 'Retry', onPress: () => sharedQ.refetch() }} />
          ) : (sharedQ.data?.collections.length ?? 0) === 0 ? (
            <EmptyState icon="book-open-variant" title="No shared collections yet" description="Shared vocabulary lists never expose private notes or FSRS history." />
          ) : (
            sharedQ.data!.collections.map((c) => (
              <View key={c.id} style={styles.card}>
                <AppText variant="bodyStrong">{c.title}</AppText>
                <AppText variant="caption" color={colors.muted}>{c.word_items.length} words · {c.visibility}</AppText>
                <Button label="Copy to My Library" variant="secondary" onPress={() => socialApi.copySharedCollection(c.id)} style={{ marginTop: 10 }} />
              </View>
            ))
          )}
        </View>
      )}

      {section === 'challenges' && (
        <View style={styles.body}>
          <Button label="Open Vocabist Games Hub" variant="secondary" onPress={() => router.push('/games' as Href)} />
          {chalQ.isLoading ? <Skeleton height={90} rounded={12} /> : chalQ.isError ? (
            <InlineNotice message="Challenges unavailable." action={{ label: 'Retry', onPress: () => chalQ.refetch() }} />
          ) : (chalQ.data?.challenges.length ?? 0) === 0 ? (
            <EmptyState icon="trophy-outline" title="No active challenges" description="Challenges use Vocabist's 6 games and keep FSRS-6 scheduling independent." />
          ) : (
            chalQ.data!.challenges.map((ch) => (
              <View key={ch.id} style={styles.card}>
                <AppText variant="bodyStrong">{ch.title}</AppText>
                <AppText variant="caption" color={colors.muted}>{ch.game_id.replace(/_/g, ' ')} · {ch.status}</AppText>
                <Button label="Join Challenge" variant="secondary" onPress={() => socialApi.joinChallenge(ch.id)} style={{ marginTop: 10 }} />
              </View>
            ))
          )}
          {(boardQ.data?.leaderboard.length ?? 0) > 0 && (
            <View style={styles.card}>
              <AppText variant="bodyStrong">Leaderboard</AppText>
              {boardQ.data!.leaderboard.map((row, idx) => (
                <View key={row.user_id} style={styles.row}>
                  <AppText variant="caption">{idx + 1}. {row.display_name}</AppText>
                  <AppText variant="caption" color={colors.brand}>{row.score} pts</AppText>
                </View>
              ))}
            </View>
          )}
        </View>
      )}

      {section === 'alerts' && (
        <View style={styles.body}>
          <Button label="Mark All Read" variant="secondary" onPress={() => socialApi.markAllRead().then(() => notifQ.refetch())} />
          {notifQ.isLoading ? <Skeleton height={90} rounded={12} /> : notifQ.isError ? (
            <InlineNotice message="Notifications unavailable." action={{ label: 'Retry', onPress: () => notifQ.refetch() }} />
          ) : (notifQ.data?.notifications.length ?? 0) === 0 ? (
            <EmptyState icon="bell-outline" title="You're all caught up" description="In-app social updates will appear here." />
          ) : (
            notifQ.data!.notifications.map((n) => (
              <View key={n.id} style={styles.card}>
                <AppText variant="bodyStrong">{n.title}{n.is_read ? '' : ' •'}</AppText>
                <AppText variant="caption" color={colors.muted}>{n.body}</AppText>
              </View>
            ))
          )}
        </View>
      )}

      {section === 'profile' && (
        <View style={styles.body}>
          {profQ.isLoading ? <Skeleton height={110} rounded={12} /> : profQ.isError ? (
            <InlineNotice message="Social profile unavailable." action={{ label: 'Retry', onPress: () => profQ.refetch() }} />
          ) : (
            <View style={styles.card}>
              <AppText variant="bodyStrong">
                {profQ.data?.profile ? `@${profQ.data.profile.username} · ${profQ.data.profile.display_name}` : 'Create your public learner profile'}
              </AppText>
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>
                Private notes, review history, email, and FSRS-6 data are never shown publicly.
              </AppText>
              <TextInput value={username} onChangeText={setUsername} placeholder="username (e.g. aarav_vocab)" placeholderTextColor={colors.muted} style={[styles.input, { marginTop: 10 }]} />
              <TextInput value={displayName} onChangeText={setDisplayName} placeholder="Display name" placeholderTextColor={colors.muted} style={[styles.input, { marginTop: 8 }]} />
              <Button label="Save Social Profile" disabled={saveProfMut.isPending} onPress={() => saveProfMut.mutate()} style={{ marginTop: 10 }} />
            </View>
          )}
        </View>
      )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  tabs: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, paddingVertical: 8 },
  tab: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: 999, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary },
  tabActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  body: { gap: 12, marginTop: 10, paddingBottom: 24 },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  input: { borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, paddingHorizontal: 12, paddingVertical: 10, color: t.colors.onSurface, backgroundColor: t.colors.surface },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 10 },
}));
