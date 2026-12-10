// Model health status helpers (pure). The backend sends upper-case statuses (AVAILABLE, DEGRADED, ...); every
// comparison goes through normalise() so a status in any letter case is read the same way.
export type Tone = 'success' | 'neutral' | 'warning' | 'danger';

export const HEALTH_STATUSES = ['AVAILABLE', 'DEGRADED', 'UNAVAILABLE', 'RATE_LIMITED', 'AUTH_ERROR', 'CONFIGURATION_ERROR', 'UNKNOWN'] as const;

const TONES: Record<string, Tone> = {
  AVAILABLE: 'success', HEALTHY: 'success', DEGRADED: 'warning', RATE_LIMITED: 'warning',
  UNAVAILABLE: 'danger', AUTH_ERROR: 'danger', CONFIGURATION_ERROR: 'danger', UNKNOWN: 'neutral', DISABLED: 'neutral', UNCONFIGURED: 'neutral',
};

const LABELS: Record<string, string> = {
  AVAILABLE: 'Available', HEALTHY: 'Available', DEGRADED: 'Degraded', UNAVAILABLE: 'Unavailable', RATE_LIMITED: 'Rate limited',
  AUTH_ERROR: 'Auth error', CONFIGURATION_ERROR: 'Configuration error', UNKNOWN: 'Unknown', DISABLED: 'Disabled', UNCONFIGURED: 'Not configured',
};

export function normaliseStatus(s: string | null | undefined): string {
  return (s ?? 'UNKNOWN').trim().toUpperCase().replace(/[\s-]+/g, '_') || 'UNKNOWN';
}

export function statusTone(s: string | null | undefined): Tone {
  return TONES[normaliseStatus(s)] ?? 'neutral';
}

export function statusText(s: string | null | undefined): string {
  const n = normaliseStatus(s);
  return LABELS[n] ?? n.charAt(0) + n.slice(1).toLowerCase().replace(/_/g, ' ');
}

/** Platform-health badge state for a registered model: a disabled model is never shown as a problem. */
export function modelBadgeState(enabled: boolean, status: string | null | undefined): 'ok' | 'bad' | 'unknown' {
  if (!enabled) return 'unknown';
  const t = statusTone(status);
  return t === 'success' ? 'ok' : t === 'neutral' ? 'unknown' : 'bad';
}

export function intervalLabel(s: number): string {
  return s < 60 ? `${s} s` : `${s / 60} min`;
}
