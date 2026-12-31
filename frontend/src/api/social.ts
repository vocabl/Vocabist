import { api } from './client';

export type SocialProfile = {
  user_id: string;
  username: string;
  display_name: string;
  bio?: string;
  profile_visibility: 'public' | 'followers' | 'private';
  allow_requests?: boolean;
  allow_messages?: boolean;
  show_stats?: boolean;
  show_achievements?: boolean;
  show_collections?: boolean;
  show_activity?: boolean;
  show_in_rankings?: boolean;
  is_mentor: boolean;
  mentor_bio?: string;
  interests?: string[];
  languages?: string[];
  exam_interests?: string[];
  learning_level?: string | null;
  limited_view?: boolean;
  stats?: { followers: number; following: number; communities: number };
  achievements?: { badge_key: string; label: string; awarded_at: string }[];
  communities?: { id: string; slug: string; name: string; role?: string }[];
};

export type SocialActivity = {
  id: string;
  actor_id: string;
  activity_type: string;
  visibility: string;
  summary: string;
  reactions_count: number;
  comments_count: number;
  created_at: string;
};

export type ActivityComment = {
  id: string;
  activity_id: string;
  author_id: string;
  author_username?: string | null;
  author_display_name?: string;
  body: string;
  created_at: string;
};

export type Community = {
  id: string;
  slug: string;
  name: string;
  description: string;
  category: string;
  language: string;
  learning_level?: string;
  visibility: 'public' | 'private';
  join_policy: 'open' | 'approval';
  member_count?: number;
  is_member?: boolean;
};

export type CommunityDiscussion = {
  id: string;
  community_id: string;
  author_id: string;
  title: string;
  body: string;
  replies_count?: number;
  created_at: string;
};

export type SharedCollection = {
  id: string;
  owner_id: string;
  title: string;
  description: string;
  visibility: string;
  word_items: { headword: string; word_id?: string | null; note?: string }[];
};

export type SocialChallenge = {
  id: string;
  title: string;
  game_id: string;
  challenge_format: string;
  status: string;
  ends_at: string;
};

export type SocialNotification = {
  id: string;
  category: string;
  title: string;
  body: string;
  entity_type?: string | null;
  entity_id?: string | null;
  is_read: boolean;
  created_at: string;
};

// Note: api() in src/api/client.ts already calls JSON.stringify(body).
// Never double-stringify payloads here or FastAPI rejects them with HTTP 422.
export const socialApi = {
  getMyProfile: () => api<{ profile: SocialProfile | null }>('/social/profiles/me'),
  upsertProfile: (body: Record<string, unknown>) =>
    api<{ profile: SocialProfile }>('/social/profile', { method: 'PUT', body }),
  followUser: (targetId: string) =>
    api<{ following: boolean }>(`/social/follow/${encodeURIComponent(targetId)}`, { method: 'POST' }),
  unfollowUser: (targetId: string) =>
    api<{ following: boolean }>(`/social/follow/${encodeURIComponent(targetId)}`, { method: 'DELETE' }),
  getFeed: (scope = 'discovery') =>
    api<{ scope: string; items: SocialActivity[] }>(`/social/feed?scope=${encodeURIComponent(scope)}`),
  postActivity: (body: { activity_type: string; summary: string; visibility?: string }) =>
    api<{ activity: SocialActivity }>('/social/feed', { method: 'POST', body }),
  reactActivity: (id: string, reaction = 'helpful') =>
    api(`/social/feed/${encodeURIComponent(id)}/react`, { method: 'POST', body: { reaction } }),
  listComments: (activityId: string) =>
    api<{ comments: ActivityComment[] }>(`/social/feed/${encodeURIComponent(activityId)}/comments`),
  addComment: (activityId: string, text: string) =>
    api<{ comment: ActivityComment }>(`/social/feed/${encodeURIComponent(activityId)}/comments`, {
      method: 'POST',
      body: { body: text },
    }),
  discover: (q = '', signal?: AbortSignal) =>
    api<{
      learners: SocialProfile[];
      mentors: SocialProfile[];
      communities: Community[];
      collections: SharedCollection[];
      challenges: SocialChallenge[];
    }>(`/social/discover?q=${encodeURIComponent(q)}`, { signal }),
  listCommunities: () => api<{ communities: Community[] }>('/social/communities'),
  createCommunity: (body: Record<string, unknown>) =>
    api<{ community: Community }>('/social/communities', { method: 'POST', body }),
  joinCommunity: (id: string) =>
    api(`/social/communities/${encodeURIComponent(id)}/join`, { method: 'POST' }),
  listDiscussions: (communityId: string) =>
    api<{ discussions: CommunityDiscussion[] }>(`/social/communities/${encodeURIComponent(communityId)}/discussions`),
  createDiscussion: (communityId: string, body: { title: string; body: string }) =>
    api<{ discussion: CommunityDiscussion }>(`/social/communities/${encodeURIComponent(communityId)}/discussions`, {
      method: 'POST',
      body,
    }),
  listSharedCollections: () => api<{ collections: SharedCollection[] }>('/social/collections'),
  createSharedCollection: (body: { title: string; description?: string; visibility?: string; word_items: { headword: string }[] }) =>
    api<{ collection: SharedCollection }>('/social/collections', { method: 'POST', body }),
  copySharedCollection: (id: string) =>
    api<{ copied_words: number }>(`/social/collections/${encodeURIComponent(id)}/copy`, { method: 'POST' }),
  listChallenges: () => api<{ challenges: SocialChallenge[] }>('/social/challenges'),
  createChallenge: (body: { title: string; game_id: string; challenge_format?: string }) =>
    api<{ challenge: SocialChallenge }>('/social/challenges', { method: 'POST', body }),
  joinChallenge: (id: string) =>
    api(`/social/challenges/${encodeURIComponent(id)}/join`, { method: 'POST' }),
  getLeaderboard: () =>
    api<{ leaderboard: { user_id: string; username: string | null; display_name: string; score: number }[] }>('/social/leaderboards'),
  listNotifications: () => api<{ notifications: SocialNotification[]; unread: number }>('/social/notifications'),
  markNotificationRead: (id: string) =>
    api(`/social/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' }),
  markAllRead: () => api('/social/notifications/read-all', { method: 'POST' }),
  createReport: (body: { target_type: string; target_id: string; reason: string; context?: string }) =>
    api('/social/reports', { method: 'POST', body }),
};
