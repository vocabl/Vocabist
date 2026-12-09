import { useQuery } from '@tanstack/react-query';
import { api } from '@/src/api/client';
import { avatarKind } from '@/src/utils/avatar';

export const avatarKey = (version: string) => ['avatar', version] as const;

/**
 * The image to draw for a user's `picture`: our own uploaded photo (fetched once per version
 * from GET /profile/avatar, which serves only the signed-in owner's photo), an external picture
 * (Google), or null for initials. Every Avatar on screen shares the cached copy.
 */
export function useAvatarSource(picture: string | null | undefined): string | null {
  const kind = avatarKind(picture);
  const q = useQuery({
    queryKey: avatarKey(kind === 'own' ? (picture as string) : 'none'),
    enabled: kind === 'own',
    staleTime: Infinity,                     // a new photo has a new version (a new key)
    gcTime: 24 * 60 * 60 * 1000,
    retry: 1,
    queryFn: () => api<{ image: string }>('/profile/avatar').then((r) => r.image),
  });
  if (kind === 'url') return picture as string;
  return kind === 'own' ? q.data ?? null : null;
}
