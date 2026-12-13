/**
 * Display and editing helpers for the admin AI screens (pure; unit-tested with plain Node).
 *
 * The server is the authority: PUT /admin/ai/routing validates every chain and PUT /admin/ai/budgets every
 * limit, and answers 400 with the reason. The checks here only give the admin the same answer before the
 * request is sent, and never allow something the server would refuse to look permitted.
 */

export const MAX_CHAIN_LENGTH = 6;
export const MAX_DAILY_TOKENS = 10_000_000_000;

export type ChainModel = {
  key: string;
  display_name: string;
  capabilities: string[];
  lifecycle?: string;
  routable?: boolean;
  retired?: string | null;
  routing_blockers?: string[];
};

export function moveInChain(chain: string[], index: number, delta: number): string[] {
  const to = index + delta;
  if (index < 0 || index >= chain.length || to < 0 || to >= chain.length) return chain.slice();
  const out = chain.slice();
  const [item] = out.splice(index, 1);
  out.splice(to, 0, item as string);
  return out;
}

export function removeFromChain(chain: string[], index: number): string[] {
  return chain.filter((_, i) => i !== index);
}

export function addToChain(chain: string[], key: string): string[] {
  if (chain.includes(key) || chain.length >= MAX_CHAIN_LENGTH) return chain.slice();
  return [...chain, key];
}

export function sameChain(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((k, i) => k === b[i]);
}

/** Models that could be appended to this task's chain: capable, not retired, not blocked, not already in it. */
export function eligibleModels(requiredCapability: string, models: ChainModel[], chain: string[]): ChainModel[] {
  return models.filter((m) => m.capabilities.includes(requiredCapability) && !m.retired && m.routable !== false
    && !(m.routing_blockers && m.routing_blockers.length) && !chain.includes(m.key));
}

/** The reasons the server would give for refusing this chain ([] = acceptable). */
export function chainProblems(task: string, requiredCapability: string, chain: string[], models: ChainModel[]): string[] {
  const problems: string[] = [];
  if (chain.length === 0) return ['The chain is empty. Use "Use default routing" to remove an override.'];
  if (chain.length > MAX_CHAIN_LENGTH) problems.push(`At most ${MAX_CHAIN_LENGTH} models per chain.`);
  if (new Set(chain).size !== chain.length) problems.push('A model appears more than once.');
  const byKey = new Map(models.map((m) => [m.key, m] as const));
  for (const k of chain) {
    const m = byKey.get(k);
    if (!m) problems.push(`${k} is not a registered model.`);
    else if (m.retired) problems.push(`${m.display_name} is retired by its provider.`);
    else if (m.routing_blockers && m.routing_blockers.length) problems.push(`${m.display_name} cannot be routed: ${m.routing_blockers.join('; ')}`);
    else if (!m.capabilities.includes(requiredCapability)) problems.push(`${m.display_name} lacks the "${requiredCapability}" capability this task needs.`);
  }
  if (task === 'semantic_embedding' && chain.length > 1) {
    problems.push('Embedding routes take exactly one model: vectors from different models are not comparable.');
  }
  return problems;
}

export type TokenParse = { ok: true; value: number } | { ok: false; error: string };

/** A daily token limit typed by an admin: whole tokens, 0 = no limit. */
export function parseDailyTokens(text: string): TokenParse {
  const t = (text ?? '').trim().replace(/[,_ ]/g, '');
  if (t === '') return { ok: false, error: 'Enter a number of tokens, or 0 for no limit.' };
  if (!/^\d+$/.test(t)) return { ok: false, error: 'Use digits only.' };
  const n = Number(t);
  if (!Number.isSafeInteger(n) || n > MAX_DAILY_TOKENS) return { ok: false, error: `The limit cannot exceed ${MAX_DAILY_TOKENS.toLocaleString('en-GB')} tokens.` };
  return { ok: true, value: n };
}

export function lifecycleLabel(l?: string | null): string {
  switch (l) {
    case 'active': return 'Active';
    case 'inactive': return 'Inactive';
    case 'experimental': return 'Experimental';
    case 'retired': return 'Retired';
    default: return 'Unknown';
  }
}

export function lifecycleTone(l?: string | null): 'neutral' | 'brand' | 'warn' {
  return l === 'active' ? 'brand' : l === 'experimental' ? 'warn' : 'neutral';
}

export function msText(n?: number | null): string {
  return typeof n === 'number' && Number.isFinite(n) ? `${Math.round(n).toLocaleString('en-GB')} ms` : '—';
}

export function metricName(metric: string): string {
  const s = metric.replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export type Headline = { metric: string; value: number | null; scale: string; basis: string } | null | undefined;

/** "88.6 Vocabulary generation score (30 samples, stage2), 10 Dec 2026" or an honest "Not measured". */
export function benchmarkLine(h: Headline, isoDate?: string | null): string {
  if (!h || h.value === null || h.value === undefined) return 'Not measured';
  const d = isoDate ? new Date(isoDate) : null;
  const when = d && !Number.isNaN(d.getTime())
    ? `, ${d.getUTCDate()} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getUTCMonth()]} ${d.getUTCFullYear()}`
    : '';
  return `${h.value} ${metricName(h.metric)} (${h.basis})${when}`;
}

export type Reliability = { http_calls?: number; http_ok?: number; valid_output?: number; valid_output_of?: number } | null | undefined;

export function reliabilityText(r: Reliability): string {
  if (!r) return '—';
  const parts: string[] = [];
  if (r.http_calls && r.http_calls > 0) parts.push(`${((100 * (r.http_ok ?? 0)) / r.http_calls).toFixed(1)}% of ${r.http_calls} calls answered`);
  if (typeof r.valid_output === 'number' && r.valid_output_of) parts.push(`${r.valid_output} of ${r.valid_output_of} valid outputs`);
  return parts.length ? parts.join('; ') : '—';
}

export function policyText(p: { retries: number | null; fallback: boolean; output_validation: string; backoff_max_s: number } | null | undefined): string {
  if (!p) return '—';
  return `${p.fallback ? 'Falls back' : 'No fallback'}; ${p.retries ?? 'default'} retries, backoff capped at ${p.backoff_max_s} s; output check: ${p.output_validation.replace(/_/g, ' ')}`;
}

// ---- AI model health monitor (GET/PUT/POST /admin/ai/monitor...) ---------------------------------------------
export const MONITOR_INTERVALS = [30, 60, 300] as const;

export type MonitorTone = 'ok' | 'warn' | 'bad' | 'neutral';

const MONITOR_TONES: Record<string, MonitorTone> = {
  AVAILABLE: 'ok', DEGRADED: 'warn', RATE_LIMITED: 'warn', UNAVAILABLE: 'bad', AUTH_ERROR: 'bad', CONFIGURATION_ERROR: 'bad', UNKNOWN: 'neutral',
};

const MONITOR_LABELS: Record<string, string> = {
  AVAILABLE: 'Available', DEGRADED: 'Degraded', UNAVAILABLE: 'Unavailable', RATE_LIMITED: 'Rate limited',
  AUTH_ERROR: 'Auth error', CONFIGURATION_ERROR: 'Configuration error', UNKNOWN: 'Unknown',
};

/** The backend sends upper-case statuses; any letter case or separator is read the same way. */
export function normaliseHealth(status?: string | null): string {
  return (status ?? 'UNKNOWN').trim().toUpperCase().replace(/[\s-]+/g, '_') || 'UNKNOWN';
}

export function healthTone(status?: string | null): MonitorTone {
  return MONITOR_TONES[normaliseHealth(status)] ?? 'neutral';
}

export function healthLabel(status?: string | null): string {
  const n = normaliseHealth(status);
  return MONITOR_LABELS[n] ?? n.charAt(0) + n.slice(1).toLowerCase().replace(/_/g, ' ');
}

export function intervalText(seconds: number): string {
  return seconds < 60 ? `${seconds} s` : `${seconds / 60} min`;
}

/** The next interval in the 30 / 60 / 300 cycle. */
export function nextInterval(current: number): number {
  const i = MONITOR_INTERVALS.indexOf(current as (typeof MONITOR_INTERVALS)[number]);
  if (i < 0) return 60;
  return MONITOR_INTERVALS[(i + 1) % MONITOR_INTERVALS.length] as number;
}

export function isProblem(status?: string | null): boolean {
  return healthTone(status) === 'bad';
}

// ---- AI Budgets (GET/PUT /admin/ai/budgets; H-1 ledger) -------------------------------------------------------
export type BudgetRow = {
  task: string; daily_limit: number | null; used_today: number; remaining: number | null; exhausted: boolean;
  source: string | null; reserved_now?: number; open_reservations?: number; version?: number; editable?: boolean;
};

export function tokensText(n?: number | null): string {
  return typeof n === 'number' && Number.isFinite(n) ? Math.round(n).toLocaleString('en-GB') : '—';
}

export function budgetSourceLabel(source?: string | null): string {
  switch (source) {
    case 'admin': return 'Set by an admin';
    case 'environment': return 'Server environment';
    case 'default': return 'Built-in default';
    case 'admin_disabled': return 'Admin: no limit';
    default: return 'No limit';
  }
}

/** used + reserved as a share of the limit, 0-100 (null without a limit). */
export function budgetUsePercent(b: BudgetRow): number | null {
  if (!b.daily_limit || b.daily_limit <= 0) return null;
  return Math.min(100, Math.round((100 * ((b.used_today ?? 0) + (b.reserved_now ?? 0))) / b.daily_limit));
}

/** "Resets in 5 h 12 min (00:00 UTC)" from the server's resets_at. */
export function resetText(resetsAtIso?: string | null, now: Date = new Date()): string {
  const t = resetsAtIso ? new Date(resetsAtIso).getTime() : NaN;
  if (Number.isNaN(t)) return 'Resets at 00:00 UTC';
  const mins = Math.max(0, Math.round((t - now.getTime()) / 60000));
  const h = Math.floor(mins / 60);
  return `Resets in ${h > 0 ? `${h} h ` : ''}${mins % 60} min (00:00 UTC)`;
}

/** What the admin is about to do, or the reason it is refused before anything is sent. */
export function budgetChangeCheck(b: BudgetRow, text: string): { ok: true; value: number; summary: string; warning?: string } | { ok: false; error: string } {
  if (b.editable === false) return { ok: false, error: 'This budget is set by the server, not in the admin.' };
  const p = parseDailyTokens(text);
  if (!p.ok) return p;
  if (p.value === (b.daily_limit ?? 0)) return { ok: false, error: 'That is already the limit.' };
  const from = b.daily_limit === null ? 'no limit' : `${tokensText(b.daily_limit)} tokens`;
  const to = p.value === 0 ? 'no limit' : `${tokensText(p.value)} tokens`;
  const inUse = (b.used_today ?? 0) + (b.reserved_now ?? 0);
  const warning = p.value > 0 && p.value <= inUse
    ? `Today ${tokensText(inUse)} tokens are already used or reserved, so new ${b.task.replace(/_/g, ' ')} calls are refused until 00:00 UTC.`
    : undefined;
  return { ok: true, value: p.value, summary: `${from} → ${to}. It applies at once on every server instance.`, warning };
}

/** A save error as the admin should read it (the server's 409 and 503 bodies carry {detail: {code, message}}). */
export function stateErrorText(status: number, message: string, detail?: unknown): string {
  const code = (detail && typeof detail === 'object' && 'code' in detail) ? String((detail as { code: unknown }).code) : '';
  if (status === 409 || code === 'ai_state_conflict') {
    return 'Someone changed this meanwhile. The screen has been reloaded with the current value: check it and save again.';
  }
  if (status === 503 || code === 'ai_state_unavailable') {
    return 'AI settings and budgets are unavailable right now (the database cannot be reached), so nothing was saved and AI features are paused. Try again shortly.';
  }
  if (status === 0) return 'No connection to the server. Nothing was saved.';
  if (status === 401 || status === 403) return 'Your admin session is not valid any more. Sign in again.';
  return message || 'The change could not be saved.';
}

// ---- Model diagnostics (GET /admin/ai/models: model.diagnosis) ----------------------------------------------
export type Diagnosis = {
  enabled: boolean; configured: boolean; available: string; healthy: boolean | null; monitor_status?: string | null;
  retired: boolean; retired_reason?: string | null; last_error_code?: string | null; last_http_status?: number | null;
  last_error?: string; reason: string; recommendation?: string | null; failure_count?: number;
};

const AVAILABILITY_LABELS: Record<string, string> = {
  available: 'Available', unavailable: 'Unavailable', request_rejected: 'Request rejected', rate_limited: 'Rate limited',
  output_rejected: 'Answers, output rejected', credentials_rejected: 'Credentials rejected', unknown: 'Not checked yet',
};

export function availabilityLabel(a?: string | null): string {
  return AVAILABILITY_LABELS[a ?? 'unknown'] ?? 'Unknown';
}

/** Five separate facts, in the order an admin reads them. */
export function diagnosisFacts(d?: Diagnosis | null): { label: string; value: string; tone: MonitorTone }[] {
  if (!d) return [];
  const avTone: MonitorTone = d.available === 'available' ? 'ok'
    : ['rate_limited', 'output_rejected', 'request_rejected'].includes(d.available) ? 'warn'
    : d.available === 'unknown' ? 'neutral' : 'bad';
  return [
    { label: 'Admin switch', value: d.enabled ? 'Enabled' : 'Disabled', tone: d.enabled ? 'ok' : 'neutral' },
    { label: 'Provider key', value: d.configured ? 'Configured' : 'Not configured', tone: d.configured ? 'ok' : 'bad' },
    { label: 'Provider answer', value: availabilityLabel(d.available) + (d.last_http_status ? ` (HTTP ${d.last_http_status})` : ''), tone: avTone },
    { label: 'Health monitor', value: d.healthy === null || d.healthy === undefined ? 'Not monitored' : d.healthy ? 'Healthy' : healthLabel(d.monitor_status), tone: d.healthy === null || d.healthy === undefined ? 'neutral' : d.healthy ? 'ok' : 'bad' },
    { label: 'Lifecycle', value: d.retired ? 'Retired' : 'Current', tone: d.retired ? 'bad' : 'ok' },
  ];
}

/** Active list first; retired models go to a separate, collapsed history section. */
export function splitRetired<T extends { retired?: string | null; lifecycle?: string }>(models: T[]): { active: T[]; retired: T[] } {
  const isRetired = (m: T) => !!m.retired || m.lifecycle === 'retired';
  return { active: models.filter((m) => !isRetired(m)), retired: models.filter(isRetired) };
}

/** The Auto-Pinger switch as the admin sees it (policy: who decides; enabled: the effective state). */
export function schedulerText(s: { policy?: string; enabled?: boolean; active?: boolean; leader?: { holder?: string | null; is_this_instance?: boolean } | null } | undefined): string {
  if (!s) return '—';
  if (s.policy === 'off') return 'Off (forbidden by the server setting)';
  if (!s.enabled) return 'Off';
  if (s.active) return 'On, running on this instance';
  if (s.leader?.holder) return 'On, running on another instance';
  return 'On, starting';
}
