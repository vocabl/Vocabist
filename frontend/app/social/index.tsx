import React, { useState } from 'react';
import { Pressable, Switch, TextInput, View } from 'react-native';
import { ScrollView } from '@/src/components/Scrollable';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter, type Href } from 'expo-router';
import { makeStyles, useTheme } from '@/src/theme';
import { AppText } from '@/src/components/AppText';
import { Button } from '@/src/components/Button';
import { EmptyState } from '@/src/components/EmptyState';
import { Icon } from '@/src/components/Icon';
import { InlineNotice } from '@/src/components/InlineNotice';
import { Screen, ScreenHeader } from '@/src/components/Screen';
import { Skeleton } from '@/src/components/Skeleton';
import { useToast } from '@/src/components/Toast';
import { ApiError } from '@/src/api/client';
import { useDebouncedValue } from '@/src/hooks/useDebouncedValue';
import { socialApi, type SocialNotification } from '@/src/api/social';

type SectionKey = 'feed' | 'discover' | 'communities' | 'shared' | 'challenges' | 'alerts' | 'profile';

const SECTIONS: { key: SectionKey; label: string; blurb: string }[] = [
  { key: 'feed', label: 'Feed', blurb: 'Public learning milestones and vocabulary tips shared by learners.' },
  { key: 'discover', label: 'Discover', blurb: 'Find learners, mentors, public study groups, decks and challenges.' },
  { key: 'communities', label: 'Communities', blurb: 'Join topic-based study groups and start vocabulary discussions.' },
  { key: 'shared', label: 'Shared', blurb: 'Share word lists with other learners — private notes and reviews stay private.' },
  { key: 'challenges', label: 'Challenges', blurb: 'Play friendly vocabulary challenges without altering your review schedule.' },
  { key: 'alerts', label: 'Alerts', blurb: 'Updates on reactions, replies, follows and group activity.' },
  { key: 'profile', label: 'Profile', blurb: 'Control what appears on your public learner profile.' },
];

const CHALLENGE_GAMES: { id: string; label: string }[] = [
  { id: 'match_cards', label: 'Match Cards' },
  { id: 'memory_cards', label: 'Memory Cards' },
  { id: 'speed_blitz', label: 'Speed Blitz' },
  { id: 'word_builder', label: 'Word Builder' },
  { id: 'crossword', label: 'Crossword' },
  { id: 'gravity_challenge', label: 'Gravity Challenge' },
  { id: 'rapid_fire', label: 'Rapid Fire' },
  { id: 'guess_the_image', label: 'Guess the Image' },
  { id: 'daily_treasure_hunt', label: 'Treasure Hunt' },
];

const USERNAME_RE = /^[a-z0-9_]{3,32}$/;

function friendlyError(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    if (err.network) return "You're offline. Check your connection and try again.";
    if (err.status === 503) return 'Community storage is not enabled on this server yet.';
    if (err.message) return err.message;
  }
  return fallback;
}

export default function SocialHubScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();

  const [section, setSection] = useState<SectionKey>('feed');
  const [feedScope, setFeedScope] = useState<'discovery' | 'following'>('discovery');
  const [search, setSearch] = useState('');
  const [newPost, setNewPost] = useState('');
  const [openCommentsId, setOpenCommentsId] = useState<string | null>(null);
  const [commentDraft, setCommentDraft] = useState('');

  const [commName, setCommName] = useState('');
  const [commDesc, setCommDesc] = useState('');
  const [openDiscCommId, setOpenDiscCommId] = useState<string | null>(null);
  const [discTitle, setDiscTitle] = useState('');
  const [discBody, setDiscBody] = useState('');

  const [colTitle, setColTitle] = useState('');
  const [colWords, setColWords] = useState('');
  const [colVisibility, setColVisibility] = useState<'public' | 'friends'>('public');

  const [chalTitle, setChalTitle] = useState('');
  const [chalGame, setChalGame] = useState('match_cards');

  const [usernameDraft, setUsernameDraft] = useState<string | null>(null);
  const [displayNameDraft, setDisplayNameDraft] = useState<string | null>(null);
  const [bioDraft, setBioDraft] = useState<string | null>(null);
  const [visibilityDraft, setVisibilityDraft] = useState<'public' | 'followers' | 'private' | null>(null);
  const [showStatsDraft, setShowStatsDraft] = useState<boolean | null>(null);
  const [showAchievementsDraft, setShowAchievementsDraft] = useState<boolean | null>(null);
  const [showCollectionsDraft, setShowCollectionsDraft] = useState<boolean | null>(null);
  const [showActivityDraft, setShowActivityDraft] = useState<boolean | null>(null);
  const [showRankingsDraft, setShowRankingsDraft] = useState<boolean | null>(null);

  const feedQ = useQuery({
    queryKey: ['social', 'feed', feedScope],
    queryFn: () => socialApi.getFeed(feedScope),
    enabled: section === 'feed',
  });
  const commentsQ = useQuery({
    queryKey: ['social', 'comments', openCommentsId],
    queryFn: () => socialApi.listComments(openCommentsId!),
    enabled: section === 'feed' && Boolean(openCommentsId),
  });
  const debouncedSearch = useDebouncedValue(search, 300);
  const discQ = useQuery({
    queryKey: ['social', 'discover', debouncedSearch],
    queryFn: ({ signal }) => socialApi.discover(debouncedSearch, signal),
    enabled: section === 'discover',
  });
  const commQ = useQuery({
    queryKey: ['social', 'communities'],
    queryFn: () => socialApi.listCommunities(),
    enabled: section === 'communities',
  });
  const discussionsQ = useQuery({
    queryKey: ['social', 'discussions', openDiscCommId],
    queryFn: () => socialApi.listDiscussions(openDiscCommId!),
    enabled: section === 'communities' && Boolean(openDiscCommId),
  });
  const sharedQ = useQuery({
    queryKey: ['social', 'shared'],
    queryFn: () => socialApi.listSharedCollections(),
    enabled: section === 'shared',
  });
  const chalQ = useQuery({
    queryKey: ['social', 'challenges'],
    queryFn: () => socialApi.listChallenges(),
    enabled: section === 'challenges',
  });
  const boardQ = useQuery({
    queryKey: ['social', 'leaderboard'],
    queryFn: () => socialApi.getLeaderboard(),
    enabled: section === 'challenges',
  });
  const notifQ = useQuery({
    queryKey: ['social', 'notifications'],
    queryFn: () => socialApi.listNotifications(),
    enabled: section === 'alerts',
  });
  const profQ = useQuery({
    queryKey: ['social', 'profile'],
    queryFn: () => socialApi.getMyProfile(),
    enabled: section === 'profile',
  });

  // Derive editor values cleanly from the loaded profile + any unsaved local edits.
  const loadedProfile = profQ.data?.profile ?? null;
  const username = usernameDraft ?? loadedProfile?.username ?? '';
  const displayName = displayNameDraft ?? loadedProfile?.display_name ?? '';
  const bio = bioDraft ?? loadedProfile?.bio ?? '';
  const visibility = visibilityDraft ?? loadedProfile?.profile_visibility ?? 'public';
  const showStats = showStatsDraft ?? loadedProfile?.show_stats ?? true;
  const showAchievements = showAchievementsDraft ?? loadedProfile?.show_achievements ?? true;
  const showCollections = showCollectionsDraft ?? loadedProfile?.show_collections ?? true;
  const showActivity = showActivityDraft ?? loadedProfile?.show_activity ?? true;
  const showRankings = showRankingsDraft ?? loadedProfile?.show_in_rankings ?? false;

  const postMut = useMutation({
    mutationFn: () => socialApi.postActivity({ activity_type: 'resource_shared', summary: newPost.trim() }),
    onSuccess: () => {
      setNewPost('');
      toast.show('Shared to the feed', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'feed'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not post update.'), 'error'),
  });

  const reactMut = useMutation({
    mutationFn: (id: string) => socialApi.reactActivity(id, 'helpful'),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['social', 'feed'] }),
    onError: (e) => toast.show(friendlyError(e, 'Could not save reaction.'), 'error'),
  });

  const commentMut = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => socialApi.addComment(id, text),
    onSuccess: () => {
      setCommentDraft('');
      qc.invalidateQueries({ queryKey: ['social', 'comments', openCommentsId] });
      qc.invalidateQueries({ queryKey: ['social', 'feed'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not post comment.'), 'error'),
  });

  const followMut = useMutation({
    mutationFn: (userId: string) => socialApi.followUser(userId),
    onSuccess: () => {
      toast.show('Following learner', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'discover'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not follow learner.'), 'error'),
  });

  const createCommMut = useMutation({
    mutationFn: () => socialApi.createCommunity({
      name: commName.trim(),
      description: commDesc.trim() || undefined,
      category: 'general',
      visibility: 'public',
    }),
    onSuccess: () => {
      setCommName('');
      setCommDesc('');
      toast.show('Study group created', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'communities'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not create community.'), 'error'),
  });

  const joinCommMut = useMutation({
    mutationFn: (id: string) => socialApi.joinCommunity(id),
    onSuccess: () => {
      toast.show('Joined community', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'communities'] });
      qc.invalidateQueries({ queryKey: ['social', 'discover'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not join community.'), 'error'),
  });

  const createDiscMut = useMutation({
    mutationFn: () => socialApi.createDiscussion(openDiscCommId!, { title: discTitle.trim(), body: discBody.trim() }),
    onSuccess: () => {
      setDiscTitle('');
      setDiscBody('');
      toast.show('Discussion posted', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'discussions', openDiscCommId] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not start discussion.'), 'error'),
  });

  const createColMut = useMutation({
    mutationFn: () => {
      const words = colWords.split(/[\n,]+/).map((w) => w.trim()).filter(Boolean).slice(0, 50);
      return socialApi.createSharedCollection({
        title: colTitle.trim(),
        visibility: colVisibility,
        word_items: words.map((headword) => ({ headword })),
      });
    },
    onSuccess: () => {
      setColTitle('');
      setColWords('');
      toast.show('Shared word list published', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'shared'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not share word list.'), 'error'),
  });

  const copyColMut = useMutation({
    mutationFn: (id: string) => socialApi.copySharedCollection(id),
    onSuccess: (res) => toast.show(`Copied ${res.copied_words} words to your library`, 'success'),
    onError: (e) => toast.show(friendlyError(e, 'Could not copy word list.'), 'error'),
  });

  const createChalMut = useMutation({
    mutationFn: () => socialApi.createChallenge({ title: chalTitle.trim(), game_id: chalGame, challenge_format: 'high_score' }),
    onSuccess: () => {
      setChalTitle('');
      toast.show('Challenge created', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'challenges'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not create challenge.'), 'error'),
  });

  const joinChalMut = useMutation({
    mutationFn: (id: string) => socialApi.joinChallenge(id),
    onSuccess: () => {
      toast.show('Joined challenge', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'challenges'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not join challenge.'), 'error'),
  });

  const markReadMut = useMutation({
    mutationFn: (id: string) => socialApi.markNotificationRead(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['social', 'notifications'] }),
    onError: (e) => toast.show(friendlyError(e, 'Could not update alert.'), 'error'),
  });

  const markAllMut = useMutation({
    mutationFn: () => socialApi.markAllRead(),
    onSuccess: () => {
      toast.show('All alerts marked read', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'notifications'] });
    },
    onError: (e) => toast.show(friendlyError(e, 'Could not mark alerts read.'), 'error'),
  });

  const normalizedUsername = username.trim().toLowerCase();
  const usernameInvalid = normalizedUsername.length > 0 && !USERNAME_RE.test(normalizedUsername);

  const saveProfMut = useMutation({
    mutationFn: () => {
      if (normalizedUsername && !USERNAME_RE.test(normalizedUsername)) {
        throw new Error('Username must be 3–32 lowercase letters, numbers or underscores.');
      }
      return socialApi.upsertProfile({
        username: normalizedUsername || undefined,
        display_name: displayName.trim() || undefined,
        bio: bio.trim() || undefined,
        profile_visibility: visibility,
        show_stats: showStats,
        show_achievements: showAchievements,
        show_collections: showCollections,
        show_activity: showActivity,
        show_in_rankings: showRankings,
      });
    },
    onSuccess: () => {
      setUsernameDraft(null);
      setDisplayNameDraft(null);
      setBioDraft(null);
      setVisibilityDraft(null);
      setShowStatsDraft(null);
      setShowAchievementsDraft(null);
      setShowCollectionsDraft(null);
      setShowActivityDraft(null);
      setShowRankingsDraft(null);
      toast.show('Public profile saved', 'success');
      qc.invalidateQueries({ queryKey: ['social', 'profile'] });
    },
    onError: (e) => toast.show(friendlyError(e, e instanceof Error ? e.message : 'Could not save profile.'), 'error'),
  });

  const activeMeta = SECTIONS.find((s) => s.key === section)!;

  const openNotification = (n: SocialNotification) => {
    if (!n.is_read && !(markReadMut.isPending && markReadMut.variables === n.id)) {
      markReadMut.mutate(n.id);
    }
    if (n.entity_type === 'community' && n.entity_id) {
      setSection('communities');
      setOpenDiscCommId(n.entity_id);
    } else if (n.entity_type === 'activity') {
      setSection('feed');
    } else if (n.entity_type === 'challenge') {
      setSection('challenges');
    }
  };

  const discoverEmpty =
    (discQ.data?.learners.length ?? 0) === 0 &&
    (discQ.data?.mentors.length ?? 0) === 0 &&
    (discQ.data?.communities.length ?? 0) === 0 &&
    (discQ.data?.collections.length ?? 0) === 0 &&
    (discQ.data?.challenges.length ?? 0) === 0;

  const activeRefreshing =
    (section === 'feed' && feedQ.isRefetching) ||
    (section === 'discover' && discQ.isRefetching) ||
    (section === 'communities' && commQ.isRefetching) ||
    (section === 'shared' && sharedQ.isRefetching) ||
    (section === 'challenges' && (chalQ.isRefetching || boardQ.isRefetching)) ||
    (section === 'alerts' && notifQ.isRefetching) ||
    (section === 'profile' && profQ.isRefetching);

  const onRefreshActive = () => {
    if (section === 'feed') void feedQ.refetch();
    else if (section === 'discover') void discQ.refetch();
    else if (section === 'communities') void commQ.refetch();
    else if (section === 'shared') void sharedQ.refetch();
    else if (section === 'challenges') { void chalQ.refetch(); void boardQ.refetch(); }
    else if (section === 'alerts') void notifQ.refetch();
    else if (section === 'profile') void profQ.refetch();
  };

  return (
    <Screen refreshing={activeRefreshing} onRefresh={onRefreshActive} testID="social-hub-screen">
      <ScreenHeader title="Community" subtitle="Learners, study groups, shared decks and challenges" />

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.tabs} style={styles.tabsScroll}>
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
              <AppText variant="caption" weight={active ? 'semibold' : 'regular'} color={active ? colors.onBrand : colors.onSurface}>
                {s.label}
              </AppText>
            </Pressable>
          );
        })}
      </ScrollView>

      <AppText variant="caption" color={colors.muted} style={styles.blurb}>
        {activeMeta.blurb}
      </AppText>

      {section === 'feed' && (
        <View style={styles.body}>
          <View style={styles.scopeRow}>
            {(['discovery', 'following'] as const).map((sc) => (
              <Pressable
                key={sc}
                testID={`social-feed-scope-${sc}`}
                accessibilityRole="button"
                accessibilityState={{ selected: feedScope === sc }}
                onPress={() => setFeedScope(sc)}
                style={[styles.pillChip, feedScope === sc && styles.pillChipActive]}
              >
                <AppText variant="caption" weight="semibold" color={feedScope === sc ? colors.onBrand : colors.onSurface}>
                  {sc === 'discovery' ? 'Discovery' : 'Following'}
                </AppText>
              </Pressable>
            ))}
          </View>

          <View style={styles.card}>
            <TextInput
              value={newPost}
              onChangeText={setNewPost}
              placeholder="Share a vocabulary tip or milestone..."
              placeholderTextColor={colors.muted}
              style={styles.input}
              multiline
              accessibilityLabel="Share a learning update"
            />
            <Button
              label={postMut.isPending ? 'Posting…' : 'Post Update'}
              disabled={!newPost.trim() || postMut.isPending}
              onPress={() => postMut.mutate()}
              style={{ marginTop: 10 }}
            />
          </View>

          {feedQ.isLoading ? (
            <View style={{ gap: 10 }}>
              <Skeleton height={92} rounded={14} />
              <Skeleton height={92} rounded={14} />
            </View>
          ) : feedQ.isError ? (
            <InlineNotice
              message={friendlyError(feedQ.error, 'Feed unavailable right now.')}
              action={{ label: 'Retry', onPress: () => feedQ.refetch() }}
            />
          ) : (feedQ.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              icon="account-group-outline"
              title={feedScope === 'following' ? 'Nothing from people you follow' : 'No community posts yet'}
              description={feedScope === 'following'
                ? 'Follow learners in Discover or switch to Discovery to see public activity.'
                : 'Share a study tip or milestone above to start the conversation.'}
            />
          ) : (
            feedQ.data!.items.map((item) => {
              const isExpanded = openCommentsId === item.id;
              return (
                <View key={item.id} style={styles.card}>
                  <AppText variant="overline" color={colors.muted}>
                    {item.activity_type.replace(/_/g, ' ')}
                  </AppText>
                  <AppText variant="body" style={{ marginTop: 4, lineHeight: 21 }}>{item.summary}</AppText>
                  <View style={styles.row}>
                    <Pressable
                      onPress={() => reactMut.mutate(item.id)}
                      disabled={reactMut.isPending && reactMut.variables === item.id}
                      style={styles.actionInline}
                      accessibilityRole="button"
                      accessibilityState={{ busy: reactMut.isPending && reactMut.variables === item.id }}
                    >
                      <Icon name="thumb-up-outline" size={15} color={colors.brand} />
                      <AppText variant="caption" weight="semibold" color={colors.brand}>
                        {reactMut.isPending && reactMut.variables === item.id ? 'Saving…' : `Helpful (${item.reactions_count})`}
                      </AppText>
                    </Pressable>
                    <Pressable
                      onPress={() => setOpenCommentsId(isExpanded ? null : item.id)}
                      style={styles.actionInline}
                      accessibilityRole="button"
                      testID={`social-comments-toggle-${item.id}`}
                    >
                      <Icon name="comment-outline" size={15} color={colors.muted} />
                      <AppText variant="caption" color={colors.muted}>
                        {item.comments_count} {item.comments_count === 1 ? 'comment' : 'comments'}
                      </AppText>
                    </Pressable>
                  </View>

                  {isExpanded ? (
                    <View style={styles.commentsBox}>
                      {commentsQ.isLoading ? (
                        <Skeleton height={44} rounded={10} />
                      ) : commentsQ.isError ? (
                        <Pressable onPress={() => { void commentsQ.refetch(); }} accessibilityRole="button">
                          <AppText variant="caption" color={colors.error}>
                            {`${friendlyError(commentsQ.error, 'Could not load comments.')} Tap to retry.`}
                          </AppText>
                        </Pressable>
                      ) : (commentsQ.data?.comments.length ?? 0) === 0 ? (
                        <AppText variant="caption" color={colors.muted}>No comments yet. Say something helpful!</AppText>
                      ) : (
                        commentsQ.data!.comments.map((cm) => (
                          <View key={cm.id} style={styles.commentRow}>
                            <AppText variant="caption" weight="semibold" color={colors.onSurface}>
                              {cm.author_display_name || (cm.author_username ? `@${cm.author_username}` : 'Learner')}
                            </AppText>
                            <AppText variant="caption" color={colors.onSurfaceTertiary}>{cm.body}</AppText>
                          </View>
                        ))
                      )}
                      <View style={styles.composerInline}>
                        <TextInput
                          value={commentDraft}
                          onChangeText={setCommentDraft}
                          placeholder="Add a comment..."
                          placeholderTextColor={colors.muted}
                          style={[styles.input, { flex: 1 }]}
                        />
                        <Button
                          label="Send"
                          size="md"
                          loading={commentMut.isPending}
                          disabled={!commentDraft.trim() || commentMut.isPending}
                          onPress={() => commentMut.mutate({ id: item.id, text: commentDraft.trim() })}
                        />
                      </View>
                    </View>
                  ) : null}
                </View>
              );
            })
          )}
        </View>
      )}

      {section === 'discover' && (
        <View style={styles.body}>
          <TextInput
            value={search}
            onChangeText={setSearch}
            placeholder="Search learners, mentors, groups, decks..."
            placeholderTextColor={colors.muted}
            style={styles.input}
            accessibilityLabel="Search community"
          />
          {discQ.isLoading ? (
            <Skeleton height={110} rounded={14} />
          ) : discQ.isError ? (
            <InlineNotice
              message={friendlyError(discQ.error, 'Discovery unavailable right now.')}
              action={{ label: 'Retry', onPress: () => discQ.refetch() }}
            />
          ) : discoverEmpty ? (
            <EmptyState
              icon="compass-outline"
              title="No public items found yet"
              description={search.trim()
                ? 'Try another search term, or create a group in Communities.'
                : 'No learners or study groups have opted in yet. Set up your public profile to get started.'}
            />
          ) : (
            <View style={{ gap: 10 }}>
              {(discQ.data?.mentors.length ?? 0) > 0 && (
                <>
                  <AppText variant="bodyStrong">Mentors ({discQ.data!.mentors.length})</AppText>
                  {discQ.data!.mentors.map((l) => {
                    const rowBusy = followMut.isPending && followMut.variables === l.user_id;
                    return (
                      <View key={l.user_id} style={[styles.card, styles.cardRow]}>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">{l.display_name}</AppText>
                          <AppText variant="caption" color={colors.muted}>@{l.username} · Mentor</AppText>
                        </View>
                        <Button label="Follow" size="md" variant="secondary" loading={rowBusy} disabled={rowBusy} onPress={() => followMut.mutate(l.user_id)} />
                      </View>
                    );
                  })}
                </>
              )}
              {(discQ.data?.learners.length ?? 0) > 0 && (
                <>
                  <AppText variant="bodyStrong">Learners ({discQ.data!.learners.length})</AppText>
                  {discQ.data!.learners.map((l) => {
                    const rowBusy = followMut.isPending && followMut.variables === l.user_id;
                    return (
                      <View key={l.user_id} style={[styles.card, styles.cardRow]}>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">{l.display_name}</AppText>
                          <AppText variant="caption" color={colors.muted}>
                            @{l.username}{l.is_mentor ? ' · Mentor' : ''}
                          </AppText>
                        </View>
                        <Button label="Follow" size="md" variant="secondary" loading={rowBusy} disabled={rowBusy} onPress={() => followMut.mutate(l.user_id)} />
                      </View>
                    );
                  })}
                </>
              )}
              {(discQ.data?.communities.length ?? 0) > 0 && (
                <>
                  <AppText variant="bodyStrong" style={{ marginTop: 4 }}>Communities ({discQ.data!.communities.length})</AppText>
                  {discQ.data!.communities.map((c) => {
                    const rowBusy = joinCommMut.isPending && joinCommMut.variables === c.id;
                    return (
                      <View key={c.id} style={[styles.card, styles.cardRow]}>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">{c.name}</AppText>
                          <AppText variant="caption" color={colors.muted}>{c.description || c.category}</AppText>
                        </View>
                        <Button label="Join" size="md" variant="secondary" loading={rowBusy} disabled={rowBusy} onPress={() => joinCommMut.mutate(c.id)} />
                      </View>
                    );
                  })}
                </>
              )}
              {(discQ.data?.collections.length ?? 0) > 0 && (
                <>
                  <AppText variant="bodyStrong" style={{ marginTop: 4 }}>Shared lists ({discQ.data!.collections.length})</AppText>
                  {discQ.data!.collections.map((c) => {
                    const rowBusy = copyColMut.isPending && copyColMut.variables === c.id;
                    return (
                      <View key={c.id} style={[styles.card, styles.cardRow]}>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">{c.title}</AppText>
                          <AppText variant="caption" color={colors.muted}>{c.word_items.length} words</AppText>
                        </View>
                        <Button label="Copy" size="md" variant="secondary" loading={rowBusy} disabled={rowBusy} onPress={() => copyColMut.mutate(c.id)} />
                      </View>
                    );
                  })}
                </>
              )}
              {(discQ.data?.challenges.length ?? 0) > 0 && (
                <>
                  <AppText variant="bodyStrong" style={{ marginTop: 4 }}>Challenges ({discQ.data!.challenges.length})</AppText>
                  {discQ.data!.challenges.map((ch) => {
                    const rowBusy = joinChalMut.isPending && joinChalMut.variables === ch.id;
                    return (
                      <View key={ch.id} style={[styles.card, styles.cardRow]}>
                        <View style={{ flex: 1 }}>
                          <AppText variant="bodyStrong">{ch.title}</AppText>
                          <AppText variant="caption" color={colors.muted}>{ch.game_id.replace(/_/g, ' ')}</AppText>
                        </View>
                        <Button label="Join" size="md" variant="secondary" loading={rowBusy} disabled={rowBusy} onPress={() => joinChalMut.mutate(ch.id)} />
                      </View>
                    );
                  })}
                </>
              )}
            </View>
          )}
        </View>
      )}

      {section === 'communities' && (
        <View style={styles.body}>
          <View style={styles.card}>
            <AppText variant="overline" color={colors.muted}>Start a study group</AppText>
            <TextInput
              value={commName}
              onChangeText={setCommName}
              placeholder="Community name (e.g. GRE Daily)"
              placeholderTextColor={colors.muted}
              style={[styles.input, { marginTop: 8 }]}
            />
            <TextInput
              value={commDesc}
              onChangeText={setCommDesc}
              placeholder="Short description (optional)"
              placeholderTextColor={colors.muted}
              style={[styles.input, { marginTop: 8 }]}
            />
            <Button
              label={createCommMut.isPending ? 'Creating…' : 'Create Community'}
              disabled={commName.trim().length < 3 || createCommMut.isPending}
              onPress={() => createCommMut.mutate()}
              style={{ marginTop: 10 }}
            />
          </View>
          {commQ.isLoading ? (
            <Skeleton height={90} rounded={14} />
          ) : commQ.isError ? (
            <InlineNotice
              message={friendlyError(commQ.error, 'Communities unavailable right now.')}
              action={{ label: 'Retry', onPress: () => commQ.refetch() }}
            />
          ) : (commQ.data?.communities.length ?? 0) === 0 ? (
            <EmptyState icon="forum-outline" title="No communities yet" description="Create the first study group above." />
          ) : (
            commQ.data!.communities.map((c) => {
              const discOpen = openDiscCommId === c.id;
              return (
                <View key={c.id} style={styles.card}>
                  <AppText variant="bodyStrong">{c.name}</AppText>
                  <AppText variant="caption" color={colors.muted}>
                    {c.description || `${c.category} · ${c.visibility}`}
                    {typeof c.member_count === 'number' ? ` · ${c.member_count} members` : ''}
                  </AppText>
                  <View style={styles.row}>
                    <Button
                      label={c.is_member ? 'Joined' : 'Join'}
                      size="md"
                      variant={c.is_member ? 'secondary' : 'primary'}
                      loading={joinCommMut.isPending && joinCommMut.variables === c.id}
                      disabled={Boolean(c.is_member) || (joinCommMut.isPending && joinCommMut.variables === c.id)}
                      onPress={() => joinCommMut.mutate(c.id)}
                    />
                    <Pressable
                      onPress={() => setOpenDiscCommId(discOpen ? null : c.id)}
                      style={styles.actionInline}
                      accessibilityRole="button"
                    >
                      <Icon name="forum-outline" size={16} color={colors.brand} />
                      <AppText variant="caption" weight="semibold" color={colors.brand}>
                        {discOpen ? 'Hide discussions' : 'Discussions'}
                      </AppText>
                    </Pressable>
                  </View>
                  {discOpen ? (
                    <View style={styles.commentsBox}>
                      {discussionsQ.isLoading ? (
                        <Skeleton height={48} rounded={10} />
                      ) : discussionsQ.isError ? (
                        <View style={{ gap: 4 }}>
                          <AppText variant="caption" color={colors.error}>
                            {friendlyError(discussionsQ.error, 'Could not load discussions.')}
                          </AppText>
                          <Pressable onPress={() => { void discussionsQ.refetch(); }} accessibilityRole="button">
                            <AppText variant="caption" weight="semibold" color={colors.brand}>Tap to retry</AppText>
                          </Pressable>
                        </View>
                      ) : (discussionsQ.data?.discussions.length ?? 0) === 0 ? (
                        <AppText variant="caption" color={colors.muted}>No discussions yet. Start one below!</AppText>
                      ) : (
                        discussionsQ.data!.discussions.map((d) => (
                          <View key={d.id} style={styles.commentRow}>
                            <AppText variant="caption" weight="semibold">{d.title}</AppText>
                            <AppText variant="caption" color={colors.onSurfaceTertiary}>{d.body}</AppText>
                          </View>
                        ))
                      )}
                      <TextInput
                        value={discTitle}
                        onChangeText={setDiscTitle}
                        placeholder="Topic title..."
                        placeholderTextColor={colors.muted}
                        style={styles.input}
                      />
                      <TextInput
                        value={discBody}
                        onChangeText={setDiscBody}
                        placeholder="Ask a question or share a prompt..."
                        placeholderTextColor={colors.muted}
                        style={styles.input}
                        multiline
                      />
                      <Button
                        label={createDiscMut.isPending ? 'Posting…' : 'Post Discussion'}
                        size="md"
                        disabled={discTitle.trim().length < 2 || !discBody.trim() || createDiscMut.isPending}
                        onPress={() => createDiscMut.mutate()}
                      />
                    </View>
                  ) : null}
                </View>
              );
            })
          )}
        </View>
      )}

      {section === 'shared' && (
        <View style={styles.body}>
          <View style={styles.card}>
            <AppText variant="overline" color={colors.muted}>Share a word list</AppText>
            <TextInput
              value={colTitle}
              onChangeText={setColTitle}
              placeholder="List title (e.g. Academic Connectors)"
              placeholderTextColor={colors.muted}
              style={[styles.input, { marginTop: 8 }]}
            />
            <TextInput
              value={colWords}
              onChangeText={setColWords}
              placeholder="Words separated by commas (e.g. coherent, albeit, foster)"
              placeholderTextColor={colors.muted}
              style={[styles.input, { marginTop: 8 }]}
              multiline
            />
            <View style={[styles.scopeRow, { marginTop: 8 }]}>
              {(['public', 'friends'] as const).map((v) => (
                <Pressable
                  key={v}
                  onPress={() => setColVisibility(v)}
                  style={[styles.pillChip, colVisibility === v && styles.pillChipActive]}
                >
                  <AppText variant="caption" color={colVisibility === v ? colors.onBrand : colors.onSurface}>
                    {v === 'public' ? 'Public' : 'Connections only'}
                  </AppText>
                </Pressable>
              ))}
            </View>
            <Button
              label={createColMut.isPending ? 'Sharing…' : 'Publish List'}
              disabled={colTitle.trim().length < 2 || !colWords.trim() || createColMut.isPending}
              onPress={() => createColMut.mutate()}
              style={{ marginTop: 10 }}
            />
          </View>
          {sharedQ.isLoading ? (
            <Skeleton height={90} rounded={14} />
          ) : sharedQ.isError ? (
            <InlineNotice
              message={friendlyError(sharedQ.error, 'Shared collections unavailable.')}
              action={{ label: 'Retry', onPress: () => sharedQ.refetch() }}
            />
          ) : (sharedQ.data?.collections.length ?? 0) === 0 ? (
            <EmptyState
              icon="book-open-variant"
              title="No shared collections yet"
              description="Publish a list above. Private notes and review history are never shared."
            />
          ) : (
            sharedQ.data!.collections.map((c) => (
              <View key={c.id} style={styles.card}>
                <AppText variant="bodyStrong">{c.title}</AppText>
                <AppText variant="caption" color={colors.muted}>
                  {c.word_items.length} words · {c.visibility}
                </AppText>
                <Button
                  label="Copy to My Library"
                  variant="secondary"
                  loading={copyColMut.isPending && copyColMut.variables === c.id}
                  disabled={copyColMut.isPending && copyColMut.variables === c.id}
                  onPress={() => copyColMut.mutate(c.id)}
                  style={{ marginTop: 10 }}
                />
              </View>
            ))
          )}
        </View>
      )}

      {section === 'challenges' && (
        <View style={styles.body}>
          <Button label="Open Vocabist Games Hub" variant="secondary" onPress={() => router.push('/games' as Href)} />
          <View style={styles.card}>
            <AppText variant="overline" color={colors.muted}>Create a challenge</AppText>
            <TextInput
              value={chalTitle}
              onChangeText={setChalTitle}
              placeholder="Challenge title (e.g. Weekend Match)"
              placeholderTextColor={colors.muted}
              style={[styles.input, { marginTop: 8 }]}
            />
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 6, paddingTop: 8 }}>
              {CHALLENGE_GAMES.map((g) => (
                <Pressable
                  key={g.id}
                  onPress={() => setChalGame(g.id)}
                  style={[styles.pillChip, chalGame === g.id && styles.pillChipActive]}
                >
                  <AppText variant="caption" color={chalGame === g.id ? colors.onBrand : colors.onSurface}>
                    {g.label}
                  </AppText>
                </Pressable>
              ))}
            </ScrollView>
            <Button
              label={createChalMut.isPending ? 'Creating…' : 'Create Challenge'}
              disabled={chalTitle.trim().length < 3 || createChalMut.isPending}
              onPress={() => createChalMut.mutate()}
              style={{ marginTop: 10 }}
            />
          </View>
          {chalQ.isLoading ? (
            <Skeleton height={90} rounded={14} />
          ) : chalQ.isError ? (
            <InlineNotice
              message={friendlyError(chalQ.error, 'Challenges unavailable.')}
              action={{ label: 'Retry', onPress: () => chalQ.refetch() }}
            />
          ) : (chalQ.data?.challenges.length ?? 0) === 0 ? (
            <EmptyState
              icon="trophy-outline"
              title="No active challenges"
              description={`Challenges support all ${CHALLENGE_GAMES.length} Vocabist games and keep your review schedule independent.`}
            />
          ) : (
            chalQ.data!.challenges.map((ch) => (
              <View key={ch.id} style={styles.card}>
                <AppText variant="bodyStrong">{ch.title}</AppText>
                <AppText variant="caption" color={colors.muted}>
                  {ch.game_id.replace(/_/g, ' ')} · {ch.status}
                </AppText>
                <Button
                  label="Join Challenge"
                  variant="secondary"
                  loading={joinChalMut.isPending && joinChalMut.variables === ch.id}
                  disabled={joinChalMut.isPending && joinChalMut.variables === ch.id}
                  onPress={() => joinChalMut.mutate(ch.id)}
                  style={{ marginTop: 10 }}
                />
              </View>
            ))
          )}
          {boardQ.isLoading ? (
            <Skeleton height={80} rounded={14} />
          ) : boardQ.isError ? (
            <InlineNotice
              message={friendlyError(boardQ.error, 'Leaderboard unavailable right now.')}
              action={{ label: 'Retry', onPress: () => { void boardQ.refetch(); } }}
            />
          ) : (boardQ.data?.leaderboard.length ?? 0) > 0 ? (
            <View style={styles.card}>
              <AppText variant="bodyStrong">Leaderboard</AppText>
              {boardQ.data!.leaderboard.map((row, idx) => (
                <View key={row.user_id} style={styles.row}>
                  <AppText variant="caption">{idx + 1}. {row.display_name}</AppText>
                  <AppText variant="caption" color={colors.brand}>{row.score} pts</AppText>
                </View>
              ))}
            </View>
          ) : (
            <AppText variant="caption" color={colors.muted}>
              No leaderboard entries yet. Join a challenge to appear here.
            </AppText>
          )}
        </View>
      )}

      {section === 'alerts' && (
        <View style={styles.body}>
          <Button
            label="Mark All Read"
            variant="secondary"
            loading={markAllMut.isPending}
            disabled={markAllMut.isPending || (notifQ.data?.unread ?? 0) === 0}
            onPress={() => markAllMut.mutate()}
          />
          {notifQ.isLoading ? (
            <Skeleton height={90} rounded={14} />
          ) : notifQ.isError ? (
            <InlineNotice
              message={friendlyError(notifQ.error, 'Notifications unavailable.')}
              action={{ label: 'Retry', onPress: () => notifQ.refetch() }}
            />
          ) : (notifQ.data?.notifications.length ?? 0) === 0 ? (
            <EmptyState
              icon="bell-outline"
              title="You're all caught up"
              description="In-app community alerts will appear here when people reply, react or invite you."
            />
          ) : (
            notifQ.data!.notifications.map((n) => (
              <Pressable
                key={n.id}
                onPress={() => openNotification(n)}
                style={[styles.card, !n.is_read && styles.unreadCard]}
                accessibilityRole="button"
              >
                <View style={styles.cardRow}>
                  <AppText variant="bodyStrong" style={{ flex: 1 }}>
                    {n.title}
                  </AppText>
                  {!n.is_read ? <View style={styles.unreadDot} /> : null}
                </View>
                <AppText variant="caption" color={colors.muted} style={{ marginTop: 2 }}>{n.body}</AppText>
              </Pressable>
            ))
          )}
        </View>
      )}

      {section === 'profile' && (
        <View style={styles.body}>
          {profQ.isLoading ? (
            <Skeleton height={140} rounded={14} />
          ) : profQ.isError ? (
            <InlineNotice
              message={friendlyError(profQ.error, 'Social profile unavailable.')}
              action={{ label: 'Retry', onPress: () => profQ.refetch() }}
            />
          ) : (
            <View style={styles.card}>
              <AppText variant="bodyStrong">
                {profQ.data?.profile
                  ? `@${profQ.data.profile.username} · ${profQ.data.profile.display_name}`
                  : 'Create your public learner profile'}
              </AppText>
              <AppText variant="caption" color={colors.muted} style={{ marginTop: 4 }}>
                Private notes, review history, email, and FSRS-6 data are never shown publicly.
              </AppText>
              <TextInput
                value={username}
                onChangeText={setUsernameDraft}
                autoCapitalize="none"
                placeholder="username (e.g. aarav_vocab)"
                placeholderTextColor={colors.muted}
                style={[styles.input, { marginTop: 12 }]}
              />
              {usernameInvalid ? (
                <AppText variant="caption" color={colors.error} style={{ marginTop: 4 }}>
                  Use 3–32 lowercase letters, numbers or underscores.
                </AppText>
              ) : null}
              <TextInput
                value={displayName}
                onChangeText={setDisplayNameDraft}
                placeholder="Display name"
                placeholderTextColor={colors.muted}
                style={[styles.input, { marginTop: 8 }]}
              />
              <TextInput
                value={bio}
                onChangeText={setBioDraft}
                placeholder="Short bio (optional)"
                placeholderTextColor={colors.muted}
                style={[styles.input, { marginTop: 8 }]}
                multiline
              />

              <AppText variant="label" style={{ marginTop: 12 }}>Profile visibility</AppText>
              <View style={[styles.scopeRow, { marginTop: 6 }]}>
                {(['public', 'followers', 'private'] as const).map((v) => (
                  <Pressable
                    key={v}
                    onPress={() => setVisibilityDraft(v)}
                    style={[styles.pillChip, visibility === v && styles.pillChipActive]}
                  >
                    <AppText variant="caption" color={visibility === v ? colors.onBrand : colors.onSurface}>
                      {v[0].toUpperCase() + v.slice(1)}
                    </AppText>
                  </Pressable>
                ))}
              </View>

              <View style={styles.privacyGroup}>
                {[
                  { label: 'Show public stats', val: showStats, set: setShowStatsDraft },
                  { label: 'Show earned badges', val: showAchievements, set: setShowAchievementsDraft },
                  { label: 'Show shared lists', val: showCollections, set: setShowCollectionsDraft },
                  { label: 'Show feed activity', val: showActivity, set: setShowActivityDraft },
                  { label: 'Appear in leaderboards', val: showRankings, set: setShowRankingsDraft },
                ].map((opt) => (
                  <View key={opt.label} style={styles.switchRow}>
                    <AppText variant="caption" color={colors.onSurface} style={{ flex: 1 }}>{opt.label}</AppText>
                    <Switch
                      value={opt.val}
                      onValueChange={opt.set}
                      trackColor={{ true: colors.brand, false: colors.borderStrong }}
                    />
                  </View>
                ))}
              </View>

              <Button
                label={saveProfMut.isPending ? 'Saving…' : 'Save Social Profile'}
                disabled={saveProfMut.isPending || usernameInvalid}
                onPress={() => saveProfMut.mutate()}
                style={{ marginTop: 12 }}
              />
            </View>
          )}
        </View>
      )}
    </Screen>
  );
}

const useStyles = makeStyles((t) => ({
  tabsScroll: { flexGrow: 0, marginHorizontal: -t.layout.screenPadding },
  tabs: { flexDirection: 'row', gap: 8, paddingHorizontal: t.layout.screenPadding, paddingVertical: 8 },
  tab: { paddingHorizontal: 14, paddingVertical: 8, borderRadius: 999, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surfaceSecondary },
  tabActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  blurb: { marginTop: 4 },
  body: { gap: 12, marginTop: 12, paddingBottom: 28 },
  scopeRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  pillChip: { paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999, borderWidth: 1, borderColor: t.colors.border, backgroundColor: t.colors.surface },
  pillChipActive: { backgroundColor: t.colors.brand, borderColor: t.colors.brand },
  card: { backgroundColor: t.colors.surfaceSecondary, borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.lg, padding: t.spacing.lg },
  cardRow: { flexDirection: 'row', alignItems: 'center', gap: t.spacing.md },
  unreadCard: { borderColor: t.colors.brand },
  unreadDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: t.colors.accent },
  input: { borderWidth: 1, borderColor: t.colors.border, borderRadius: t.radius.md, paddingHorizontal: 12, paddingVertical: 10, color: t.colors.onSurface, backgroundColor: t.colors.surface },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginTop: 10 },
  actionInline: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 4 },
  commentsBox: { marginTop: 12, paddingTop: 12, borderTopWidth: 1, borderTopColor: t.colors.divider, gap: 8 },
  commentRow: { backgroundColor: t.colors.surface, borderRadius: t.radius.md, padding: 10, gap: 2 },
  composerInline: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  privacyGroup: { marginTop: 12, borderTopWidth: 1, borderTopColor: t.colors.divider, paddingTop: 8, gap: 4 },
  switchRow: { flexDirection: 'row', alignItems: 'center', paddingVertical: 4 },
}));
