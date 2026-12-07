import { useQuery } from '@tanstack/react-query';
import { api } from '@/src/api/client';
import { isUnavailable, type Capabilities, type CapabilityKey } from '@/src/utils/capabilities';

/** Provider-backed features the server can offer right now (GET /capabilities). While loading
 * or if the request fails, every feature is treated as possibly available, so the app falls
 * back to the feature's own error handling instead of hiding it. */
export function useCapabilities() {
  const q = useQuery({
    queryKey: ['capabilities'],
    queryFn: () => api<{ capabilities: Capabilities }>('/capabilities'),
    staleTime: 10 * 60 * 1000,
    retry: false,
  });
  const caps = q.data?.capabilities;
  return { caps, unavailable: (k: CapabilityKey) => isUnavailable(caps, k) };
}
