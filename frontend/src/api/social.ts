import { api } from './client';

export type SocialProfile = {
  user_id: string;
  username: string;
  display_name: string;
  bio?: string;
  profile_visibility: 'public' | 'followers' | 'private';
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
  is_read: boolean;
  created_at: string;
};

export const socialApi = {
  getMyProfile: () => api<{ profile: SocialProfile | null }>('/social/profiles/me'),
  upsertProfile: (body: Record<string, unknown>) =>
    api<{ profile: SocialProfile }>('/social/profile', { method: 'PUT', body: JSON.stringify(body) }),
  getFeed: (scope = 'discovery') =>
    api<{ scope: string; items: SocialActivity[] }>(`/social/feed?scope=${encodeURIComponent(scope)}`),
  postActivity: (body: { activity_type: string; summary: string; visibility?: string }) =>
    api<{ activity: SocialActivity }>('/social/feed', { method: 'POST', body: JSON.stringify(body) }),
  reactActivity: (id: string, reaction = 'like') =>
    api(`/social/feed/${encodeURIComponent(id)}/react`, { method: 'POST', body: JSON.stringify({ reaction }) }),
  discover: (q = '') =>
    api<{
      learners: SocialProfile[];
      mentors: SocialProfile[];
      communities: Community[];
      collections: SharedCollection[];
      challenges: SocialChallenge[];
    }>(`/social/discover?q=${encodeURIComponent(q)}`),
  listCommunities: () => api<{ communities: Community[] }>('/social/communities'),
  createCommunity: (body: Record<string, unknown>) =>
    api<{ community: Community }>('/social/communities', { method: 'POST', body: JSON.stringify(body) }),
  joinCommunity: (id: string) =>
    api(`/social/communities/${encodeURIComponent(id)}/join`, { method: 'POST' }),
  listSharedCollections: () => api<{ collections: SharedCollection[] }>('/social/collections'),
  copySharedCollection: (id: string) =>
    api<{ copied_words: number }>(`/social/collections/${encodeURIComponent(id)}/copy`, { method: 'POST' }),
  listChallenges: () => api<{ challenges: SocialChallenge[] }>('/social/challenges'),
  joinChallenge: (id: string) =>
    api(`/social/challenges/${encodeURIComponent(id)}/join`, { method: 'POST' }),
  getLeaderboard: () =>
    api<{ leaderboard: { user_id: string; username: string | null; display_name: string; score: number }[] }>('/social/leaderboards'),
  listNotifications: () => api<{ notifications: SocialNotification[]; unread: number }>('/social/notifications'),
  markAllRead: () => api('/social/notifications/read-all', { method: 'POST' }),
  createReport: (body: { target_type: string; target_id: string; reason: string; context?: string }) =>
    api('/social/reports', { method: 'POST', body: JSON.stringify(body) }),
};
